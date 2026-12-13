"""CLI machine versionnée pour SonalPi/Electron et autres hôtes locaux, sans Qt."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import os
from pathlib import Path
import shutil
import signal
import sys
import threading

from . import __version__
from .api_io import ApiControl, ApiOutput
from .api_protocol import (API_VERSION, MAX_CONTROL_BYTES, MAX_EVENT_BYTES, MAX_REQUEST_BYTES,
                           OPTIONAL_FIELDS, PHASES, REQUIRED_FIELDS, ApiError, load_request)
from .backend import UnifiedBackend
from .exports import DEFAULT_FORMAT, FORMATS, validate_output
from .job import Job
from .process import Cancelled, ProcessError
from .schema import SCHEMA_VERSION
from .runtime import default_engine_build, project_root
from .storage import sha256_file, write_json

UNITS = {"loading": "activity", "vad": "activity", "encoding": "segments",
         "decoding": "segments", "diarization": "seconds"}


class ApiParser(argparse.ArgumentParser):
    def error(self, message):
        raise ApiError("invalid_request", message)


def capabilities() -> dict:
    defaults = None
    engine_build = default_engine_build()
    if engine_build is not None:
        root = project_root()
        defaults = {"project_root": str(root), "engine_build": str(engine_build),
                    "models_dir": str(root / "models"),
                    "ffmpeg": str(root / "bin" / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"))}
    return {"runtime_defaults": defaults, "application_version": __version__, "experimental": True,
            "protocol_versions": [API_VERSION], "result_schema_versions": [SCHEMA_VERSION],
            "commands": ["capabilities", "run"], "runtimes": ["unified"],
            "features": ["live_progress", "cancel", "resume", "result_json"],
            "request_fields": {"required": list(REQUIRED_FIELDS), "optional": list(OPTIONAL_FIELDS)},
            "phases": list(PHASES), "progress_units": UNITS,
            "control": {"transport": "stdin-ndjson", "commands": ["cancel"], "eof": "cancel"},
            "formats": [{"id": item.id, "label": item.label, "suffixes": list(item.suffixes)} for item in FORMATS],
            "defaults": {"threads": 4, "format": DEFAULT_FORMAT},
            "limits": {"request_bytes": MAX_REQUEST_BYTES, "event_bytes": MAX_EVENT_BYTES,
                       "control_bytes": MAX_CONTROL_BYTES, "queued_events": 64},
            "exit_codes": {"success": 0, "processing_error": 1, "protocol_error": 2,
                           "transport_error": 3, "cancelled": 130}}


def _message(error: BaseException) -> str:
    data = str(error).encode("utf-8", errors="backslashreplace")
    return data[:1800].decode("utf-8", errors="ignore")


def _descriptor(path: Path, check) -> dict:
    if path.is_symlink() or not path.is_file():
        raise ApiError("io_error", f"Résultat publié absent ou invalide : {path}", 1)
    digest = sha256_file(path, check=check)
    return {"path": str(path), "sha256": digest, "bytes": path.stat().st_size}


def main(argv: list[str] | None = None, *, stdin_fd: int | None = None, output=None) -> int:
    cancel = threading.Event()
    try:
        writer = ApiOutput(cancel, output)
    except (ApiError, OSError):
        return 3  # Aucun canal stdout utilisable pour transmettre un événement.
    control = None
    request = None
    last_phase = None
    handlers = {}
    kind, fields, code = "error", {"error": {"code": "internal_error", "message": "API interrompue"}}, 1

    def fault():
        return writer.failure or (control.failure if control is not None else None)

    def check():
        if fault() is not None:
            raise fault()
        if cancel.is_set():
            raise Cancelled("Traitement annulé")

    def job_event(value):
        nonlocal last_phase
        check()
        phase, status = value.get("phase"), value.get("status")
        if phase == "job":
            return  # Un seul terminal public, émis par cette API après l'arrêt des enfants.
        if phase not in PHASES or status not in ("started", "completed", "reused", "progress"):
            raise ApiError("internal_error", "Événement interne incompatible avec l’API", 1)
        last_phase = phase
        if status == "progress":
            stage = value["stage"]
            writer.emit("progress", phase=phase, stage=stage, completed=value["completed"],
                        total=value["total"], unit=UNITS[stage])
        else:
            step = PHASES.index(phase) + 1
            extra = {"seconds": value["seconds"]} if "seconds" in value else {}
            writer.emit("phase", phase=phase, status=status, step=step, steps=len(PHASES),
                        completed_steps=step if status in ("completed", "reused") else step - 1, **extra)

    try:
        args_list = list(sys.argv[1:] if argv is None else argv)
        parser = ApiParser(prog="transcrimoi api", add_help=False)
        parser.add_argument("--protocol-version", type=int)
        parser.add_argument("--help", action="store_true")
        commands = parser.add_subparsers(dest="command", parser_class=ApiParser)
        commands.add_parser("capabilities", add_help=False)
        run = commands.add_parser("run", add_help=False)
        run.add_argument("--request", type=Path, required=True)
        args = parser.parse_args(args_list)
        if args.help and args.command is None:
            kind, fields, code = "capabilities", {"capabilities": capabilities()}, 0
        else:
            if args.protocol_version != API_VERSION:
                raise ApiError("unsupported_protocol", "--protocol-version 1 est requis ; versions acceptées : [1]")
            if args.command == "capabilities":
                kind, fields, code = "capabilities", {"capabilities": capabilities()}, 0
            elif args.command != "run":
                raise ApiError("invalid_request", "Commande capabilities ou run requise")
            else:
                request = load_request(args.request)
                writer.run_id = request.run_id
                writer.emit("started", application_version=__version__, runtime="unified")
                try:
                    control = ApiControl(request.run_id, cancel, sys.stdin.fileno() if stdin_fd is None else stdin_fd)
                    control.start()
                except (AttributeError, OSError, ValueError) as error:
                    raise ApiError("control_unavailable", f"Pipe stdin inaccessible : {error}", 3) from error
                if threading.current_thread() is threading.main_thread():
                    def stop(signum, frame):
                        control.request_cancel("signal")
                    for signum in (signal.SIGINT, signal.SIGTERM):
                        handlers[signum] = signal.signal(signum, stop)
                check()
                if not request.source.is_file():
                    raise ApiError("invalid_request", "Le média source est absent ou n’est pas un fichier")
                try:
                    validate_output(request.source, request.output, request.format)
                except ValueError as error:
                    raise ApiError("invalid_request", str(error)) from error
                if request.output.exists():
                    raise ApiError("output_exists", "Le document de sortie existe déjà ; choisir un nouveau nom", 1)
                bundled = request.project_root / "bin" / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
                ffmpeg = request.ffmpeg or (bundled if bundled.is_file() else shutil.which("ffmpeg"))
                if ffmpeg is None or not Path(ffmpeg).is_file():
                    raise ApiError("io_error", "FFmpeg est introuvable", 1)
                request.work_dir.mkdir(parents=True, exist_ok=True)
                runs = request.work_dir / "api-runs"
                if runs.is_symlink():
                    raise ApiError("invalid_request", "api-runs ne doit pas être un lien symbolique")
                runs.mkdir(exist_ok=True)
                directory = runs / request.run_id
                try:
                    directory.mkdir(exist_ok=False)
                except FileExistsError as error:
                    raise ApiError("invalid_request", "run_id déjà utilisé dans ce dossier de travail") from error
                record = {key: str(value) if isinstance(value, Path) else value for key, value in asdict(request).items()
                          if value is not None}
                write_json(directory / "request.json", {"protocol_version": API_VERSION, **record})
                job_event({"phase": "backend_verification", "status": "started"})
                try:
                    backend = UnifiedBackend.verified(request.project_root, request.engine_build,
                                                      models_dir=request.models_dir, check=check)
                except (OSError, ValueError, RuntimeError) as error:
                    if isinstance(error, Cancelled):
                        raise
                    raise ApiError("backend_unavailable", _message(error), 1) from error
                job_event({"phase": "backend_verification", "status": "completed"})
                result = Job(backend, threads=request.threads, event=job_event, cancel=cancel,
                             ffmpeg=Path(ffmpeg)).run(request.source, request.output, request.work_dir,
                                                     output_format=request.format)
                check()
                # Copie immuable par invocation : result.json du travail peut être
                # régénéré par une autre invocation après libération du verrou Job.
                snapshot = directory / "result.json"
                write_json(snapshot, result)
                result_info = {"schema_version": SCHEMA_VERSION, **_descriptor(snapshot, check)}
                output_info = {"format": request.format, **_descriptor(request.output, check)}
                check()
                kind, fields, code = "completed", {
                    "job_id": result["job_id"], "result": result_info, "output": output_info,
                    "summary": {"duration": result["duration"], "segments": len(result["cues"]),
                                "words": len(result["words"]), "speakers_observed": result["speakers_observed"],
                                "unknown_words": result["unknown_words"], "omitted_token_count": result["omitted_token_count"]}}, 0
    except (Cancelled, KeyboardInterrupt):
        kind, fields, code = "cancelled", {}, 130
    except Exception as error:
        if isinstance(error, ApiError):
            failure = error
        elif isinstance(error, FileExistsError):
            failure = ApiError("output_exists", _message(error), 1)
        elif isinstance(error, OSError):
            failure = ApiError("io_error", _message(error), 1)
        elif isinstance(error, (ValueError, ProcessError, RuntimeError)):
            failure = ApiError("processing_failed", _message(error), 1)
        else:
            failure = ApiError("internal_error", _message(error), 1)
        kind, fields, code = "error", {"error": {"code": failure.code, "message": _message(failure), "phase": last_phase}}, failure.exit_code
        if failure.code == "unsupported_protocol":
            fields["error"]["supported_protocol_versions"] = [API_VERSION]
    finally:
        if control is not None:
            try:
                control.finish()
            except ApiError as error:
                control.failure = error
        for signum, handler in handlers.items():
            signal.signal(signum, handler)

    if fault() is not None:
        error = fault()
        kind, fields, code = "error", {"error": {"code": error.code, "message": _message(error), "phase": last_phase}}, error.exit_code
    elif code == 0 and cancel.is_set():
        kind, fields, code = "cancelled", {}, 130
    if kind == "cancelled":
        fields = {"reason": control.reason if control is not None and control.reason else "signal"}
        if request is not None:
            fields.update(work_dir=str(request.work_dir), output_path=str(request.output), output_exists=request.output.exists())
    if kind == "error":
        try:
            sys.stderr.write(fields["error"]["message"] + "\n")
            sys.stderr.flush()
        except (AttributeError, OSError, UnicodeError):
            pass
    try:
        writer.emit(kind, **fields)
    except ApiError:
        code = 3 if writer.failure is not None else 1
    if not writer.finish():
        code = 3
    return code
