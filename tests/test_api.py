"""API dans de vrais processus ; l'inférence du backend est explicitement simulée."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
import wave

from tests.paths import ROOT
from tests.tools.api_client import run_api
from transcrimoi.storage import read_json, sha256_file, write_json


@unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg requis pour la chaîne API réelle")
class ApiProcessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="API SonalPi été ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.scenario = self.root / "fake-engine-scenario.json"
        self.source = self.root / "source.wav"
        with wave.open(str(self.source), "wb") as audio:
            audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            audio.writeframes(b"\0\0" * 16000)
        self.request = {"protocol_version": 1, "run_id": uuid.uuid4().hex, "source": str(self.source),
                        "output": str(self.root / "out.srt"), "work_dir": str(self.root / "work"),
                        "project_root": str(self.root), "engine_build": str(self.root / "fake-build.json"),
                        "ffmpeg": str(Path(shutil.which("ffmpeg")).resolve())}
        self.prefix = [sys.executable, str(ROOT / "tests/tools/fake_api.py"), str(self.root)]

    def scenario_mode(self, mode):
        write_json(self.scenario, {"mode": mode})

    def path(self):
        path = self.root / f"request-{self.request['run_id']}.json"
        write_json(path, self.request)
        return path

    def invoke(self, *, mode="normal", callback=None):
        self.scenario_mode(mode)
        result = run_api(self.prefix, self.path(), on_event=callback)
        events = result["events"]
        self.assertTrue(events)
        self.assertEqual([e["seq"] for e in events], list(range(1, len(events) + 1)))
        self.assertTrue(all(e["protocol_version"] == 1 for e in events))
        self.assertEqual(events[-1]["event"], {0: "completed", 130: "cancelled"}.get(result["code"], "error"))
        return result

    def cancel(self, process, *, run_id=None):
        process.stdin.write(json.dumps({"protocol_version": 1, "run_id": run_id or self.request["run_id"],
                                        "command": "cancel"}).encode() + b"\n")
        process.stdin.flush()

    def assert_no_worker(self):
        path = self.scenario.with_suffix(".launches")
        if os.name == "posix" and Path("/proc").is_dir() and path.is_file():
            for run in map(json.loads, path.read_text().splitlines()):
                stat = Path(f"/proc/{run['pid']}/stat")
                if stat.exists():
                    self.assertEqual(stat.read_text().split()[2], "Z", "Worker survivant après fermeture API")

    def test_progress_arrives_before_result_and_descriptors_are_verifiable(self):
        live = []
        def receive(value, process):
            if value["event"] == "progress":
                live.append(value)
                if value["phase"] == "asr" and not self.scenario.with_suffix(".continue").exists():
                    self.assertFalse(Path(self.request["output"]).exists())
                    self.scenario.with_suffix(".continue").touch()
        report = self.invoke(mode="progress_gate", callback=receive)
        self.assertEqual(report["code"], 0, report["stderr"])
        self.assertEqual({e["phase"] for e in live}, {"asr", "diarization"})
        self.assertTrue(all("text" not in e and "words" not in e for e in live))
        self.assertEqual({e["unit"] for e in live}, {"segments", "seconds"})
        done = report["events"][-1]
        for name in ("result", "output"):
            descriptor = done[name]
            path = Path(descriptor["path"])
            self.assertEqual(descriptor["sha256"], sha256_file(path))
            self.assertEqual(descriptor["bytes"], path.stat().st_size)
        result = read_json(Path(done["result"]["path"]))
        self.assertEqual(result["schema_version"], done["result"]["schema_version"])
        self.assertEqual(result["job_id"], done["job_id"])
        self.assertEqual(done["summary"]["segments"], 2)
        self.assertTrue(all(e["run_id"] == self.request["run_id"] for e in report["events"]))
        self.assert_no_worker()

    def test_cancel_diarization_then_resume_without_repeating_asr(self):
        def receive(value, process):
            if value["event"] == "progress" and value["phase"] == "diarization":
                self.cancel(process)
        report = self.invoke(mode="wait_cancel_diar", callback=receive)
        self.assertEqual(report["code"], 130, report["stderr"])
        self.assertEqual(report["events"][-1]["reason"], "requested")
        self.assertEqual(set(read_json(Path(self.request["work_dir"]) / "state.json")["completed"]), {"audio", "asr"})
        self.request["run_id"] = uuid.uuid4().hex
        resumed = self.invoke()
        self.assertEqual(resumed["code"], 0, resumed["stderr"])
        self.assertFalse(any(e["event"] == "progress" and e["phase"] == "asr" for e in resumed["events"]))
        phases = [json.loads(line)["phases"] for line in self.scenario.with_suffix(".launches").read_text().splitlines()]
        self.assertEqual(phases, [["asr", "diarization"], ["diarization"]])
        self.assert_no_worker()

    def test_parent_stdin_closure_stops_the_worker(self):
        def receive(value, process):
            if value["event"] == "progress" and not process.stdin.closed:
                process.stdin.close()
        report = self.invoke(mode="wait_cancel", callback=receive)
        self.assertEqual(report["code"], 130, report["stderr"])
        self.assertEqual(report["events"][-1]["reason"], "parent_closed")
        self.assertFalse(Path(self.request["output"]).exists())
        self.assert_no_worker()

    def test_foreign_control_reports_protocol_error_and_stops_worker(self):
        def receive(value, process):
            if value["event"] == "progress":
                self.cancel(process, run_id="b" * 32)
        report = self.invoke(mode="wait_cancel", callback=receive)
        self.assertEqual(report["code"], 2, report["stderr"])
        self.assertEqual(report["events"][-1]["error"]["code"], "invalid_control")
        self.assertFalse(Path(self.request["output"]).exists())
        self.assert_no_worker()

    def test_result_snapshot_survives_reexport_and_no_native_worker_is_restarted(self):
        first = self.invoke()
        self.assertEqual(first["code"], 0, first["stderr"])
        original = first["events"][-1]["result"]
        snapshot = Path(original["path"]).read_bytes()
        self.request.update(run_id=uuid.uuid4().hex, output=str(self.root / "out.vtt"), format="vtt")
        second = self.invoke()
        self.assertEqual(second["code"], 0, second["stderr"])
        self.assertNotEqual(second["events"][-1]["result"]["path"], original["path"])
        self.assertEqual(Path(original["path"]).read_bytes(), snapshot)
        self.assertFalse(any(e["event"] == "progress" for e in second["events"]))
        self.assertEqual(len(self.scenario.with_suffix(".launches").read_text().splitlines()), 1)

    def test_bad_request_backend_failure_and_existing_output_never_fall_back(self):
        self.request["threads"] = True
        invalid = self.invoke()
        self.assertEqual(invalid["code"], 2)
        self.assertIsNone(invalid["events"][-1]["run_id"])
        del self.request["threads"]
        bad_backend = self.invoke(mode="backend_failure")
        self.assertEqual(bad_backend["code"], 1)
        self.assertEqual(bad_backend["events"][-1]["error"]["code"], "backend_unavailable")
        self.request["run_id"] = uuid.uuid4().hex
        Path(self.request["output"]).write_text("corrigé", encoding="utf-8")
        existing = self.invoke()
        self.assertEqual(existing["code"], 1)
        self.assertEqual(existing["events"][-1]["error"]["code"], "output_exists")
        self.assertEqual(Path(self.request["output"]).read_text(encoding="utf-8"), "corrigé")
        self.assertFalse(self.scenario.with_suffix(".launches").exists())

    @unittest.skipUnless(os.name == "posix" and Path("/proc").is_dir(), "Observation des processus Linux")
    def test_abrupt_host_death_does_not_leave_controller_or_worker_running(self):
        self.scenario_mode("wait_cancel")
        parent = subprocess.run([sys.executable, str(ROOT / "tests/tools/api_orphan_probe.py"), str(self.root), str(self.path())],
                                cwd=ROOT, timeout=10)
        self.assertEqual(parent.returncode, 0)
        pid = read_json(self.root / "controller-pid.json")["pid"]
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            stat = Path(f"/proc/{pid}/stat")
            if not stat.exists() or stat.read_text().split()[2] == "Z":
                break
            time.sleep(0.02)
        else:
            os.kill(pid, 9)
            self.fail("Contrôleur API survivant après disparition de son hôte")
        self.assert_no_worker()
        self.assertFalse(Path(self.request["output"]).exists())

    def test_slow_or_disconnected_stdout_does_not_leave_a_worker(self):
        for close_stdout in (False, True):
            with self.subTest(close_stdout=close_stdout):
                self.request.update(run_id=uuid.uuid4().hex, work_dir=str(self.root / f"work-{close_stdout}"))
                self.scenario_mode("api_flood")
                with tempfile.TemporaryFile() as err:
                    process = subprocess.Popen([*self.prefix, "api", "--protocol-version", "1", "run", "--request", str(self.path())],
                                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, cwd=ROOT)
                    try:
                        if close_stdout:
                            process.stdout.close()
                        self.assertEqual(process.wait(timeout=10), 3)
                    finally:
                        if process.poll() is None:
                            process.stdin.close()
                            process.kill()
                            process.wait(timeout=3)
                        if not process.stdin.closed:
                            process.stdin.close()
                        if not process.stdout.closed:
                            process.stdout.close()
                self.assertFalse(Path(self.request["output"]).exists())
                self.assert_no_worker()
