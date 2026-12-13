"""Le client d'exemple Node pilote un vrai processus API avec inférence simulée."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
import wave

from tests.paths import ROOT
from transcrimoi.storage import write_json


@unittest.skipUnless(shutil.which("node") and shutil.which("ffmpeg"), "Node 18+ et FFmpeg requis")
class NodeApiClientTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="node api été ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source.wav"
        with wave.open(str(self.source), "wb") as audio:
            audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            audio.writeframes(b"\0\0" * 16000)
        self.request_path = self.root / "request.json"
        self.request = {"protocol_version": 1, "run_id": uuid.uuid4().hex, "source": str(self.source),
                        "output": str(self.root / "out.srt"), "work_dir": str(self.root / "work"),
                        "project_root": str(self.root), "engine_build": str(self.root / "fake-build.json"),
                        "ffmpeg": str(Path(shutil.which("ffmpeg")).resolve())}

    def run_client(self, mode, action):
        write_json(self.root / "fake-engine-scenario.json", {"mode": mode})
        write_json(self.request_path, self.request)
        result = subprocess.run([shutil.which("node"), str(ROOT / "tests/tools/node_api_probe.mjs"), sys.executable,
                                 json.dumps([str(ROOT / "tests/tools/fake_api.py"), str(self.root)]),
                                 str(self.request_path), action], cwd=ROOT, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        return json.loads(result.stdout)

    def test_node_receives_live_progress_and_validates_result(self):
        result = self.run_client("progress_gate", "release")
        self.assertTrue(result["ok"], result)
        self.assertEqual({e["phase"] for e in result["progress"]}, {"asr", "diarization"})
        self.assertEqual(result["result_schema"], 1)
        self.assertEqual(result["segments"], 2)
        self.assertLess(result["events"].index("progress"), result["events"].index("completed"))

    def test_node_cancel_and_disconnect_are_portable_control_operations(self):
        for action, reason in (("cancel", "requested"), ("disconnect", "parent_closed")):
            with self.subTest(action=action):
                self.request.update(run_id=uuid.uuid4().hex, work_dir=str(self.root / action))
                result = self.run_client("wait_cancel", action)
                self.assertFalse(result["ok"])
                self.assertEqual(result["code"], "cancelled")
                self.assertEqual(result["reason"], reason)
                self.assertEqual(result["exit_code"], 130)

    def test_node_does_not_import_a_result_whose_checksum_changed(self):
        result = self.run_client("normal", "tamper")
        self.assertFalse(result["ok"])
        self.assertIn("Empreinte", result["message"])
