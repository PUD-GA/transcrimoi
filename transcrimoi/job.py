"""Pipeline de développement utilisable sans interface, avec checkpoints validés."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict
import os
from pathlib import Path
import shutil
import threading
import time
from typing import Callable
import uuid
import wave

from . import __version__
from .assignment import (
    OMITTED_ASR_TOKENS, Segmentation, assign_words, filter_export_words,
    resolve_contextual_speakers, segment_words,
)
from .backend import Backend, UnifiedBackend
from .engine_process import run_engine
from .engine_protocol import ARTIFACTS
from .exports import DEFAULT_FORMAT, export_document, validate_output
from .process import Cancelled, _retry_file_operation, run_process
from .schema import SCHEMA_VERSION, parse_asr, parse_diarization
from .storage import fingerprint, read_json, sha256_file, write_json


@contextmanager
def work_lock(path: Path):
    """Verrou libéré aussi après un crash, sans fichier sentinelle périmé."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        if os.name == "posix":
            import fcntl
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise RuntimeError(f"Dossier de travail déjà utilisé : {path.parent}") from error
        else:
            import msvcrt
            if path.stat().st_size == 0:
                stream.write(b"\0")
                stream.flush()
            stream.seek(0)
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                raise RuntimeError(
                    f"Verrouillage du dossier de travail impossible : {path.parent}. "
                    "Dossier déjà utilisé ou verrouillage non pris en charge ; utiliser un disque local."
                ) from error
        try:
            yield
        finally:
            if os.name == "posix":
                fcntl.flock(stream, fcntl.LOCK_UN)
            else:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as audio:
        if (audio.getnchannels(), audio.getframerate(), audio.getsampwidth()) != (1, 16000, 2):
            raise ValueError("Audio de travail attendu : WAV PCM 16 bits mono 16 kHz")
        if audio.getnframes() == 0:
            raise ValueError("Média vide")
        return audio.getnframes() / audio.getframerate()


class Job:
    def __init__(self, backend: Backend | UnifiedBackend, *, threads: int = 4,
                 segmentation: Segmentation = Segmentation(),
                 event: Callable[[dict], None] | None = None,
                 cancel: threading.Event | None = None,
                 ffmpeg: Path | None = None):
        if threads < 1:
            raise ValueError("Le nombre de threads doit être positif")
        if isinstance(backend, UnifiedBackend) and (type(threads) is not int or threads > 1024):
            raise ValueError("Threads ASR du moteur unifié attendus entre 1 et 1024")
        self.backend = backend
        self.threads = threads
        self.segmentation = segmentation
        self.event = event or (lambda value: None)
        self.cancel = cancel or threading.Event()
        self.ffmpeg = ffmpeg

    def emit(self, phase: str, status: str, **fields) -> None:
        self.event({"schema_version": SCHEMA_VERSION, "phase": phase, "status": status, **fields})

    def check_cancel(self) -> None:
        if self.cancel.is_set():
            raise Cancelled("Traitement annulé")

    def _sha256(self, path: Path) -> str:
        return sha256_file(path, check=self.check_cancel)

    def _unified_phases(self, audio: Path, duration: float, work: Path, state: dict,
                        job_id: str, checkpoint: Callable) -> tuple[list, list]:
        validators = {"asr": lambda path: parse_asr(read_json(path), duration),
                      "diarization": lambda path: parse_diarization(read_json(path), duration)}
        results, missing, announced = {}, [], set()
        for name, filename in ARTIFACTS.items():
            self.check_cancel()
            path = work / filename
            cached = state["completed"].get(name)
            if (cached and not path.is_symlink() and path.is_file()
                    and _retry_file_operation(lambda: self._sha256(path), self.cancel) == cached["sha256"]):
                results[name] = _retry_file_operation(lambda: validators[name](path), self.cancel)
            else:
                state["completed"].pop(name, None)
                missing.append(name)

        def reused_before(phase: str | None = None) -> None:
            for name in ARTIFACTS:
                if name == phase:
                    break
                if name not in missing and name not in announced:
                    self.check_cancel()
                    self.emit(name, "reused")
                    announced.add(name)

        if missing:
            run_id = uuid.uuid4().hex
            runs = work / "engine-runs"
            if runs.is_symlink():
                raise ValueError("Le dossier des exécutions natives ne doit pas être un lien symbolique")
            runs.mkdir(exist_ok=True)
            directory = runs / run_id
            directory.mkdir(exist_ok=False)
            request_path = directory / "request.json"
            write_json(request_path, self.backend.request(audio, directory, run_id=run_id,
                       job_id=job_id, phases=tuple(missing), threads=self.threads))
            started = {}

            def receive(value: dict) -> None:
                self.check_cancel()
                name = value["phase"]
                if value["event"] == "phase_started":
                    reused_before(name)
                    started[name] = time.monotonic()
                    self.emit(name, "started")
                elif value["event"] == "progress":
                    self.emit(name, "progress", **{key: value[key] for key in ("stage", "completed", "total")})
                elif value["event"] == "result_ready":
                    path = directory / ARTIFACTS[name]
                    if path.is_symlink() or not path.is_file() or path.stat().st_size != value["bytes"]:
                        raise ValueError(f"Résultat natif absent ou taille invalide : {path}")
                    _retry_file_operation(lambda: validators[name](path), self.cancel)
                    self.check_cancel()
                    target = work / ARTIFACTS[name]
                    _retry_file_operation(lambda: os.replace(path, target), self.cancel)
                    # Relire le fichier promu, puis sauvegarder le checkpoint avant l'ACK.
                    results[name] = checkpoint(name, target, validators[name], started[name],
                        engine_run_id=run_id, engine_log=(directory / "stderr.log").relative_to(work).as_posix())

            run_engine(self.backend.engine_command(request_path), directory, run_id=run_id,
                       phases=tuple(missing), cancel=self.cancel, event=receive)
        reused_before()
        self.check_cancel()
        return results["asr"], results["diarization"]

    def run(self, source: Path, output: Path, work: Path, *, overwrite: bool = False,
            output_format: str = DEFAULT_FORMAT) -> dict:
        source, output, work = source.resolve(), output.resolve(), work.resolve()
        if not source.is_file():
            raise FileNotFoundError(f"Média absent : {source}")
        validate_output(source, output, output_format)
        if output.exists() and not overwrite:
            raise FileExistsError(f"Document existant, non écrasé : {output}")
        # La source ne doit pas être l'un de nos artefacts de travail.
        if source.is_relative_to(work):
            raise ValueError("Choisir un dossier de travail ne contenant pas la source")
        ffmpeg = str(self.ffmpeg.resolve()) if self.ffmpeg is not None else shutil.which("ffmpeg")
        if ffmpeg is None or not Path(ffmpeg).is_file():
            raise FileNotFoundError("FFmpeg introuvable")
        work.mkdir(parents=True, exist_ok=True)
        with work_lock(work / ".lock"):
            self.check_cancel()
            self.emit("verification", "started")
            provenance = {
                "schema_version": SCHEMA_VERSION, "application": __version__,
                "source": str(source), "source_sha256": self._sha256(source),
                "backend": self.backend.provenance, "ffmpeg_sha256": self._sha256(Path(ffmpeg)),
                "threads_asr": self.threads, "segmentation": asdict(self.segmentation),
                "audio_filter": "aresample=async=1:first_pts=0",
                "omitted_asr_tokens": sorted(OMITTED_ASR_TOKENS),
            }
            job_id = fingerprint(provenance)
            state_path = work / "state.json"
            if state_path.exists():
                state = read_json(state_path)
                if state.get("job_id") != job_id:
                    raise ValueError("Dossier de travail d'une autre source/version/configuration ; choisir un nouveau dossier")
            else:
                state = {"schema_version": SCHEMA_VERSION, "job_id": job_id,
                         "provenance": provenance, "completed": {}}
            state["status"] = "running"
            state.pop("error", None)
            write_json(state_path, state)

            def checkpoint(name: str, path: Path, validate: Callable, start: float, **metadata):
                self.check_cancel()
                result = _retry_file_operation(lambda: validate(path), self.cancel)
                digest = _retry_file_operation(lambda: self._sha256(path), self.cancel)
                self.check_cancel()
                entry = {"file": path.name, "sha256": digest,
                         "seconds": round(time.monotonic() - start, 3), **metadata}
                previous = state["completed"].get(name)
                state["completed"][name] = entry
                try:
                    _retry_file_operation(lambda: write_json(state_path, state), self.cancel)
                except BaseException:
                    if previous is None:
                        state["completed"].pop(name, None)
                    else:
                        state["completed"][name] = previous
                    raise
                self.emit(name, "completed", seconds=entry["seconds"])
                return result

            def phase(name: str, path: Path, produce: Callable, validate: Callable):
                self.check_cancel()
                cached = state["completed"].get(name)
                if cached and path.exists() and self._sha256(path) == cached["sha256"]:
                    result = validate(path)
                    self.emit(name, "reused")
                    return result
                self.emit(name, "started")
                start = time.monotonic()
                produce(path)
                return checkpoint(name, path, validate, start)

            try:
                def convert(path: Path) -> None:
                    partial = path.with_name("audio.part.wav")
                    try:
                        run_process([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(source),
                                     "-map", "0:a:0", "-vn", "-af", provenance["audio_filter"],
                                     "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "-f", "wav", str(partial)],
                                    work / "ffmpeg.stdout", work / "ffmpeg.log", self.cancel)
                        wav_duration(partial)
                        os.replace(partial, path)
                    finally:
                        partial.unlink(missing_ok=True)

                def report_progress(name: str, value: dict) -> None:
                    self.check_cancel()
                    allowed = ("loading", "vad", "encoding", "decoding") if name == "asr" else ("loading", "diarization")
                    if value["stage"] in allowed:
                        self.emit(name, "progress", **value)

                audio = work / "audio.wav"
                duration = phase("audio", audio, convert, wav_duration)
                if isinstance(self.backend, UnifiedBackend):
                    words, turns = self._unified_phases(audio, duration, work, state, job_id, checkpoint)
                else:
                    words = phase("asr", work / "asr.json",
                                  lambda path: run_process(self.backend.asr_command(audio, self.threads), path,
                                                           work / "asr.log", self.cancel,
                                                           progress=lambda value: report_progress("asr", value)),
                                  lambda path: parse_asr(read_json(path), duration))
                    turns = phase("diarization", work / "diarization.json",
                                  lambda path: run_process(self.backend.diarization_command(audio), path,
                                                           work / "diarization.log", self.cancel,
                                                           progress=lambda value: report_progress("diarization", value)),
                                  lambda path: parse_diarization(read_json(path), duration))
                self.check_cancel()
                self.emit("assignment", "started")
                export_words, omitted = filter_export_words(words)
                assigned = assign_words(export_words, turns, nearest_gap=self.segmentation.nearest_gap)
                assigned = resolve_contextual_speakers(assigned)
                cues = segment_words(assigned, duration, self.segmentation)
                unknown = sum(item.speaker is None for item in assigned)
                result = {
                    "schema_version": SCHEMA_VERSION, "job_id": job_id, "duration": duration,
                    "words": [asdict(item) for item in assigned], "turns": [asdict(t) for t in turns],
                    "cues": [asdict(c) for c in cues], "unknown_words": unknown,
                    "native_word_count": len(words), "omitted_token_count": len(omitted),
                    "omitted_tokens": [{**asdict(word), "reason": "native_unknown_token"} for word in omitted],
                    "speakers_observed": sorted({t.speaker for t in turns}),
                }
                write_json(work / "result.json", result)
                state["completed"]["assignment"] = {
                    "file": "result.json", "sha256": self._sha256(work / "result.json")}
                write_json(state_path, state)
                self.emit("assignment", "completed", unknown_words=unknown, omitted_token_count=len(omitted))
                self.check_cancel()
                if self._sha256(source) != provenance["source_sha256"]:
                    raise ValueError("Le média source a changé pendant le traitement")
                self.emit("export", "started")
                export_document(output, cues, output_format, overwrite=overwrite)
                state.update(status="completed", output=str(output), output_format=output_format,
                             output_sha256=self._sha256(output))
                write_json(state_path, state)
                self.emit("export", "completed", path=str(output), cues=len(cues), unknown_words=unknown,
                          omitted_token_count=len(omitted), output_format=output_format)
                return result
            except BaseException as error:
                state.update(status="cancelled" if isinstance(error, (Cancelled, KeyboardInterrupt)) else "failed",
                             error=str(error))
                try:
                    write_json(state_path, state)
                except Exception as state_error:
                    error.add_note(f"État d’échec non enregistré : {state_error}")
                try:
                    self.emit("job", state["status"], message=str(error))
                except Exception as event_error:
                    error.add_note(f"Notification d’échec non émise : {event_error}")
                raise
