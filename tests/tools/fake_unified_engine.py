#!/usr/bin/env python3
"""Double d'inférence EXPLICITE réservé aux tests du contrôleur, sans modèle natif."""
import argparse
import hashlib
import json
from pathlib import Path
import signal
import sys
import time


class FakeCancelled(Exception):
    pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", required=True, type=Path)
    parser.add_argument("--scenario", required=True, type=Path)
    args = parser.parse_args()
    request = json.loads(args.request.read_text(encoding="utf-8"))
    settings = json.loads(args.scenario.read_text(encoding="utf-8"))
    mode = settings.get("mode", "normal")
    directory = Path(request["work_dir"])
    with args.scenario.with_suffix(".launches").open("a", encoding="utf-8") as launches:
        import os
        launches.write(json.dumps({"phases": request["phases"], "run_id": request["run_id"], "pid": os.getpid()}) + "\n")
    if mode == "ignore_cancel" and hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    seq = 0
    phase = None

    def emit(kind, **fields):
        nonlocal seq
        seq += 1
        value = {"protocol_version": 1, "run_id": request["run_id"], "seq": seq, "event": kind, **fields}
        sys.stderr.write("TRANSCRIMOI_ENGINE " + json.dumps(value) + "\n")
        sys.stderr.flush()
        return seq

    def acknowledge(number):
        command = json.loads(sys.stdin.buffer.readline(4097))
        if command["command"] == "cancel":
            raise FakeCancelled()
        assert command == {"protocol_version": 1, "run_id": request["run_id"],
                           "command": "ack_result", "phase": phase, "result_seq": number}
        if settings.get("verify_checkpoint", True):
            work = directory.parents[1]
            state = json.loads((work / "state.json").read_text(encoding="utf-8"))
            target = work / (phase + ".json")
            assert state["completed"][phase]["sha256"] == hashlib.sha256(target.read_bytes()).hexdigest()
            assert state["completed"][phase]["engine_run_id"] == request["run_id"]

    try:
        if mode == "bad_event":
            sys.stderr.write("TRANSCRIMOI_ENGINE {broken}\n")
            sys.stderr.flush()
            time.sleep(60)
        if mode == "truncated_event":
            sys.stderr.write("TRANSCRIMOI_ENGINE {\"protocol_version\":")
            sys.stderr.flush()
            return 0
        if mode == "large_log":
            sys.stderr.write("native test log " + "x" * 200000 + "\n")
            sys.stderr.flush()
        for phase in request["phases"]:
            emit("phase_started", phase=phase)
            if mode == "fail_diar" and phase == "diarization":
                sys.stderr.write("diagnostic du faux moteur : panne diarisation\n")
                emit("error", phase=phase, code="inference")
                return 1
            stage = "decoding" if phase == "asr" else "diarization"
            emit("progress", phase=phase, stage=stage, completed=0, total=1)
            if mode == "progress_gate":
                deadline = time.monotonic() + 10
                while not args.scenario.with_suffix(".continue").exists():
                    if time.monotonic() > deadline:
                        raise RuntimeError("Le client de test n’a pas reçu la progression")
                    time.sleep(0.01)
            if mode == "api_flood":
                for count in range(100000):
                    emit("progress", phase=phase, stage=stage, completed=count, total=100000)
            if mode == "ignore_cancel":
                time.sleep(60)
            if mode == "wait_cancel" or (mode == "wait_cancel_diar" and phase == "diarization"):
                command = json.loads(sys.stdin.buffer.readline(4097))
                assert command["command"] == "cancel"
                raise FakeCancelled()
            if phase == "asr":
                value = {"text": "Bonjour. Oui.", "words": [
                    {"w": "Bonjour.", "start": 0, "end": .4}, {"w": "Oui.", "start": .6, "end": .8}]}
                if mode == "invalid_asr":
                    value["words"][0]["end"] = 999
            else:
                value = {"segments": [{"speaker": 1, "start": 0, "end": .5},
                                      {"speaker": 0, "start": .55, "end": 1}]}
            output = directory / (phase + ".json")
            if mode == "symlink_result":
                external = args.scenario.with_suffix(".external")
                external.write_text(json.dumps(value), encoding="utf-8")
                output.symlink_to(external)
            else:
                output.write_text(json.dumps(value), encoding="utf-8")
            emit("progress", phase=phase, stage=stage, completed=1, total=1)
            number = emit("result_ready", phase=phase, artifact=output.name,
                          bytes=output.stat().st_size + (1 if mode == "wrong_size" else 0))
            if mode == "exit_after_result":
                return 7
            acknowledge(number)
        if mode == "no_terminal":
            return 0
        emit("completed")
        if mode == "nonzero_after_completed":
            return 7
        if mode == "terminal_hang":
            time.sleep(60)
        return 0
    except FakeCancelled:
        emit("error", phase=phase, code="cancelled")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
