#!/usr/bin/env python3
"""Client d'essai du moteur expérimental, pas le contrôleur du produit.

Compare aux deux CLI verrouillés sur un WAV de travail. Tous les résultats,
transcriptions et journaux restent dans un nouveau dossier local de tests/runs.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from transcrimoi.assignment import (Segmentation, assign_words, filter_export_words,
                                   resolve_contextual_speakers, segment_words)
from transcrimoi.backend import Backend
from transcrimoi.engine_protocol import ARTIFACTS, EngineEventReader, EngineSession
from transcrimoi.exports import FORMATS, render_export
from transcrimoi.job import wav_duration
from transcrimoi.process import run_process, stop_tree
from transcrimoi.schema import parse_asr, parse_diarization
from transcrimoi.storage import fingerprint, read_json, sha256_file, write_json


def measured_command(command: list[str], rss: Path) -> list[str]:
    if sys.platform == "linux" and Path("/usr/bin/time").is_file():
        return ["/usr/bin/time", "-f", "%M", "-o", str(rss), *command]
    return command


def peak_rss(path: Path) -> int | None:
    if not path.is_file():
        return None
    # GNU time can put an exit-status diagnostic before the numeric last line.
    return int(path.read_text().splitlines()[-1])


def current_rss(process: subprocess.Popen, measured: bool) -> int | None:
    """Échantillon Linux au résultat disponible, pas une mesure du pic."""
    if sys.platform != "linux":
        return None
    try:
        pid = process.pid
        if measured:
            children = Path(f"/proc/{pid}/task/{pid}/children").read_text().split()
            if len(children) != 1:
                return None
            pid = int(children[0])
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1])
    except (OSError, ValueError):
        return None
    return None


def make_request(backend: Backend, source: Path, directory: Path, *, threads: int = 4,
                 phases: tuple[str, ...] = ("asr", "diarization")) -> dict:
    models = {}
    if "asr" in phases:
        models.update(asr=str(backend.asr_model.resolve()), vad=str(backend.vad_model.resolve()))
    if "diarization" in phases:
        models["diarization"] = str(backend.diar_model.resolve())
    return {"protocol_version": 1, "run_id": uuid.uuid4().hex,
            "job_id": fingerprint({"backend": backend.provenance, "audio": sha256_file(source), "threads": threads}),
            "audio_path": str(source.resolve()), "work_dir": str(directory.resolve()),
            "phases": list(phases), "models": models, "threads_asr": threads, "ack_timeout_seconds": 30}


def run_native_request(engine: Path, request: dict, directory: Path, *, timeout: float = 300,
                       acknowledge: bool = True) -> dict:
    """Supervision de test avec validation réelle avant ACK, sorties sur disque."""
    request_path = directory / "request.json"
    write_json(request_path, request)
    session = EngineSession(request["run_id"], tuple(request["phases"]))
    checkpoints, events, checkpoint_rss = {}, [], {}
    rss = directory / "rss-kib.txt"
    command = measured_command([str(engine.resolve()), "run", "--request", str(request_path.resolve())], rss)
    started = time.monotonic()
    process = None
    with (directory / "stdout.log").open("wb") as out, (directory / "stderr.log").open("wb") as err, \
            (directory / "stderr.log").open("rb") as log:
        try:
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=out, stderr=err,
                                       start_new_session=os.name == "posix",
                                       creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            def receive(line):
                value = session.receive(line)
                events.append(value)
                if value["event"] != "result_ready":
                    return
                phase = value["phase"]
                checkpoint_rss[phase] = current_rss(process, command[0] == "/usr/bin/time")
                if not acknowledge:
                    return
                path = directory / ARTIFACTS[phase]
                if path.stat().st_size != value["bytes"]:
                    raise ValueError("Taille du résultat différente de l’annonce native")
                duration = wav_duration(Path(request["audio_path"]))
                (parse_asr if phase == "asr" else parse_diarization)(read_json(path), duration)
                checkpoints[phase] = {"sha256": sha256_file(path), "bytes": path.stat().st_size}
                write_json(directory / "probe-checkpoints.json", {
                    "test_only": True, "run_id": request["run_id"], "job_id": request["job_id"],
                    "completed": checkpoints,
                })
                process.stdin.write(session.acknowledge_result(phase))
                process.stdin.flush()
            reader = EngineEventReader(receive)
            while True:
                if time.monotonic() - started > timeout:
                    raise TimeoutError("Délai du client d’essai dépassé")
                # A bounded read per turn: the engine writes logs, not pipes.
                data = log.read(65536)
                if data:
                    reader.feed(data)
                    continue
                if process.poll() is not None:
                    # poll can race with the preceding read; drain once exited.
                    while data := log.read(65536):
                        reader.feed(data)
                    reader.finish()
                    break
                time.sleep(0.02)
            observation = {"returncode": process.returncode, "terminal": session.terminal,
                           "events": events, "checkpoints": checkpoints, "rss_at_result_kib": checkpoint_rss,
                           "seconds": round(time.monotonic() - started, 3), "peak_rss_kib": peak_rss(rss)}
            write_json(directory / "probe-session.json", observation)
            return observation
        finally:
            if process is not None:
                if process.poll() is None:
                    stop_tree(process)
                process.stdin.close()


def downstream(directory: Path, duration: float) -> dict[str, str]:
    words = parse_asr(read_json(directory / "asr.json"), duration)
    turns = parse_diarization(read_json(directory / "diarization.json"), duration)
    filtered, _ = filter_export_words(words)
    assigned = resolve_contextual_speakers(assign_words(filtered, turns))
    cues = segment_words(assigned, duration, Segmentation())
    return {item.id: render_export(cues, item.id) for item in FORMATS}


def probe(engine: Path, source: Path, directory: Path, *, threads: int = 4) -> dict:
    backend = Backend.verified(ROOT)
    duration = wav_duration(source)
    directory.mkdir(parents=True, exist_ok=False)
    legacy, unified = directory / "legacy", directory / "unified"
    legacy.mkdir()
    unified.mkdir()
    timings = {}
    for phase, command in (("asr", backend.asr_command(source.resolve(), threads)),
                           ("diarization", backend.diarization_command(source.resolve()))):
        started = time.monotonic()
        rss = legacy / f"{phase}-rss-kib.txt"
        run_process(measured_command(command, rss), legacy / ARTIFACTS[phase], legacy / f"{phase}.log")
        timings[phase] = {"seconds": round(time.monotonic() - started, 3), "peak_rss_kib": peak_rss(rss)}
    observation = run_native_request(engine, make_request(backend, source, unified, threads=threads), unified)
    if observation["returncode"] != 0 or not observation["events"] or observation["events"][-1]["event"] != "completed":
        raise RuntimeError(f"Échec du moteur expérimental ; voir {unified / 'stderr.log'}")
    native_equal = {phase: read_json(legacy / filename) == read_json(unified / filename)
                    for phase, filename in ARTIFACTS.items()}
    expected, actual = downstream(legacy, duration), downstream(unified, duration)
    export_equal = {item.id: expected[item.id] == actual[item.id] for item in FORMATS}
    report = {"test_only": True, "source_sha256": sha256_file(source), "duration": duration,
              "engine_sha256": sha256_file(engine), "lock_sha256": sha256_file(ROOT / "backend.lock.json"),
              "legacy_binaries": backend.provenance["build"]["binaries"],
              "legacy_measurements": timings, "unified_measurements": {
                  key: observation[key] for key in ("seconds", "peak_rss_kib", "rss_at_result_kib")},
              "native_json_equal": native_equal, "exports_equal": export_equal,
              "checkpoints": observation["checkpoints"],
              "limits": "Une passe, anciens CLI avant moteur commun ; cache disque et ordonnanceur non contrôlés. Pas un benchmark statistique."}
    write_json(directory / "report.json", report)
    if not all(native_equal.values()) or not all(export_equal.values()):
        raise ValueError(f"Différence de résultats ; voir {directory / 'report.json'}")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--source", required=True, type=Path, help="WAV PCM 16 bits mono 16 kHz")
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()
    report = probe(args.engine.resolve(), args.source.resolve(), args.output_dir.resolve(), threads=args.threads)
    print(f"JSON natifs identiques : {report['native_json_equal']}")
    print(f"Neuf exports identiques : {all(report['exports_equal'].values())}")
    print(f"Rapport local : {args.output_dir / 'report.json'}")


if __name__ == "__main__":
    main()
