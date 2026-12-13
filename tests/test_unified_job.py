"""Pipeline réel (FFmpeg/processus/disque), inférence explicitement simulée."""
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import wave

from tests.tools.fake_unified_backend import fake_unified_backend
from transcrimoi.exports import FORMATS, render_export
from transcrimoi.job import Job, work_lock
from transcrimoi.process import Cancelled, ProcessError
from transcrimoi.schema import Cue
from transcrimoi.storage import read_json, sha256_file, write_json


@unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg requis pour le vrai pipeline")
class UnifiedJobTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="job unifié été ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "audio.wav"
        with wave.open(str(self.source), "wb") as audio:
            audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            audio.writeframes(b"\0\0" * 16000)
        self.work, self.output = self.root / "work", self.root / "out.srt"
        self.backend = fake_unified_backend(self.root)
        self.events = []
        self.job = Job(self.backend, event=self.events.append)

    def scenario(self, mode):
        write_json(self.backend.scenario, {"mode": mode})

    def launches(self):
        path = self.backend.scenario.with_suffix(".launches")
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def state(self):
        return read_json(self.work / "state.json")

    def assert_dead(self):
        if os.name == "posix" and Path("/proc").is_dir():
            for run in self.launches():
                path = Path(f"/proc/{run['pid']}/stat")
                if path.exists():
                    self.assertEqual(path.read_text().split()[2], "Z", "Worker survivant")

    def test_one_worker_two_durable_checkpoints_and_live_progress(self):
        result = self.job.run(self.source, self.output, self.work)
        self.assertEqual([run["phases"] for run in self.launches()], [["asr", "diarization"]])
        state = self.state()
        self.assertEqual(state["status"], "completed")
        self.assertEqual(state["completed"]["asr"]["engine_run_id"], state["completed"]["diarization"]["engine_run_id"])
        self.assertTrue((self.work / state["completed"]["asr"]["engine_log"]).is_file())
        self.assertEqual([e["phase"] for e in self.events if e["status"] == "completed"],
                         ["audio", "asr", "diarization", "assignment", "export"])
        self.assertEqual({e["phase"] for e in self.events if e["status"] == "progress"}, {"asr", "diarization"})
        self.assertEqual(len(result["cues"]), 2)
        self.assert_dead()

    def test_failure_after_asr_resumes_only_diarization_in_a_fresh_run(self):
        self.scenario("fail_diar")
        with self.assertRaisesRegex(ProcessError, "panne diarisation"):
            self.job.run(self.source, self.output, self.work)
        state = self.state()
        self.assertEqual(set(state["completed"]), {"audio", "asr"})
        self.assertEqual(state["status"], "failed")
        original = (self.work / "asr.json").read_bytes()
        self.assertFalse(self.output.exists())
        self.scenario("normal")
        self.events.clear()
        self.job.run(self.source, self.output, self.work)
        runs = self.launches()
        self.assertEqual([run["phases"] for run in runs], [["asr", "diarization"], ["diarization"]])
        self.assertNotEqual(runs[0]["run_id"], runs[1]["run_id"])
        self.assertEqual((self.work / "asr.json").read_bytes(), original)
        self.assertEqual([e["phase"] for e in self.events if e["status"] == "reused"], ["audio", "asr"])
        self.assert_dead()

    def test_reexports_all_formats_without_any_new_worker(self):
        initial = self.job.run(self.source, self.output, self.work)
        for item in FORMATS:
            with self.subTest(format=item.id):
                self.events.clear()
                output = self.root / (item.id + item.suffix)
                result = self.job.run(self.source, output, self.work, output_format=item.id)
                self.assertEqual(initial, result)
                self.assertEqual(output.read_text(encoding="utf-8"), render_export([Cue(**c) for c in result["cues"]], item.id))
                self.assertEqual([e["phase"] for e in self.events if e["status"] == "reused"], ["audio", "asr", "diarization"])
        self.assertEqual(len(self.launches()), 1)

    def test_corrupt_asr_recomputes_only_asr_and_keeps_event_order(self):
        self.job.run(self.source, self.output, self.work)
        diar_hash = sha256_file(self.work / "diarization.json")
        (self.work / "asr.json").write_text("corrupt")
        self.events.clear()
        self.job.run(self.source, self.root / "new.srt", self.work)
        self.assertEqual(self.launches()[-1]["phases"], ["asr"])
        self.assertEqual(sha256_file(self.work / "diarization.json"), diar_hash)
        timeline = [(e["phase"], e["status"]) for e in self.events]
        self.assertLess(timeline.index(("asr", "completed")), timeline.index(("diarization", "reused")))

    def test_cancel_during_inference_preserves_only_audio_and_no_late_progress(self):
        self.scenario("wait_cancel")
        cancel = threading.Event()
        def event(value):
            self.events.append(value)
            if value["status"] == "progress":
                cancel.set()
        start = time.monotonic()
        with self.assertRaises(Cancelled):
            Job(self.backend, cancel=cancel, event=event).run(self.source, self.output, self.work)
        self.assertLess(time.monotonic() - start, 5)
        self.assertEqual(self.state()["status"], "cancelled")
        self.assertEqual(set(self.state()["completed"]), {"audio"})
        self.assertFalse(self.output.exists())
        self.assertEqual(len([e for e in self.events if e["status"] == "progress"]), 1)
        self.assert_dead()

    def test_cancel_after_asr_checkpoint_keeps_asr_even_without_ack(self):
        cancel = threading.Event()
        def event(value):
            if value["phase"] == "asr" and value["status"] == "completed":
                cancel.set()
        with self.assertRaises(Cancelled):
            Job(self.backend, cancel=cancel, event=event).run(self.source, self.output, self.work)
        self.assertEqual(set(self.state()["completed"]), {"audio", "asr"})
        self.assertFalse((self.work / "diarization.json").exists())
        self.job.run(self.source, self.output, self.work)
        self.assertEqual(self.launches()[-1]["phases"], ["diarization"])
        self.assert_dead()

    def test_unresponsive_worker_is_force_stopped_after_cancel(self):
        self.scenario("ignore_cancel")
        cancel = threading.Event()
        def event(value):
            if value["status"] == "progress":
                cancel.set()
        start = time.monotonic()
        with self.assertRaises(Cancelled):
            Job(self.backend, cancel=cancel, event=event).run(self.source, self.output, self.work)
        self.assertLess(time.monotonic() - start, 6)
        self.assertEqual(set(self.state()["completed"]), {"audio"})
        self.assert_dead()

    def test_invalid_result_size_or_protocol_is_not_checkpointed(self):
        for mode in ("invalid_asr", "wrong_size", "bad_event", "truncated_event"):
            with self.subTest(mode=mode):
                self.scenario(mode)
                self.work = self.root / mode
                with self.assertRaises((ValueError, ProcessError)):
                    self.job.run(self.source, self.output, self.work)
                self.assertEqual(set(self.state()["completed"]), {"audio"})
                self.assertFalse(self.output.exists())
                self.assert_dead()

    @unittest.skipUnless(os.name == "posix", "Liens symboliques testés sur POSIX")
    def test_symlink_result_is_not_imported(self):
        self.scenario("symlink_result")
        with self.assertRaisesRegex(ValueError, "Résultat natif"):
            self.job.run(self.source, self.output, self.work)
        self.assertEqual(set(self.state()["completed"]), {"audio"})
        self.assertFalse((self.work / "asr.json").exists())

    def test_no_terminal_or_nonzero_exit_never_publishes_export(self):
        for mode in ("no_terminal", "nonzero_after_completed", "exit_after_result"):
            with self.subTest(mode=mode):
                self.scenario(mode)
                self.work = self.root / mode
                with self.assertRaises(ProcessError):
                    self.job.run(self.source, self.output, self.work)
                self.assertFalse(self.output.exists())
                self.assertIn("asr", self.state()["completed"])
                self.assert_dead()

    def test_terminal_event_without_process_exit_is_bounded_and_not_exported(self):
        self.scenario("terminal_hang")
        start = time.monotonic()
        with self.assertRaisesRegex(ProcessError, "ne s’arrête pas"):
            self.job.run(self.source, self.output, self.work)
        self.assertLess(time.monotonic() - start, 6)
        self.assertFalse(self.output.exists())
        self.assertEqual(self.state()["status"], "failed")
        self.assert_dead()

    @unittest.skipUnless(os.name == "posix", "Liens symboliques testés sur POSIX")
    def test_run_directory_cannot_redirect_results_outside_work(self):
        external = self.root / "external-runs"
        external.mkdir()
        self.work.mkdir()
        (self.work / "engine-runs").symlink_to(external, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "lien symbolique"):
            self.job.run(self.source, self.output, self.work)
        self.assertFalse(self.launches())
        self.assertFalse(list(external.iterdir()))

    def test_status_write_failure_does_not_mask_invalid_native_result(self):
        self.scenario("invalid_asr")
        original = write_json
        def fail_status(path, value):
            if value.get("status") == "failed":
                raise PermissionError("état verrouillé")
            return original(path, value)
        with patch("transcrimoi.job.write_json", side_effect=fail_status):
            with self.assertRaisesRegex(ValueError, "hors média") as caught:
                self.job.run(self.source, self.output, self.work)
        self.assertTrue(any("État d’échec non enregistré" in note for note in caught.exception.__notes__))
        self.assertFalse(self.output.exists())
        self.assert_dead()

    def test_large_ordinary_log_does_not_hide_control_events(self):
        self.scenario("large_log")
        self.job.run(self.source, self.output, self.work)
        self.assertEqual(self.state()["status"], "completed")

    def test_checkpoint_write_failure_does_not_send_ack_or_mark_phase_completed(self):
        original = write_json
        def fail_checkpoint(path, value):
            if value.get("status") == "running" and "asr" in value.get("completed", {}):
                raise PermissionError("checkpoint indisponible")
            return original(path, value)
        with patch("transcrimoi.job.write_json", side_effect=fail_checkpoint):
            with self.assertRaisesRegex(PermissionError, "checkpoint indisponible"):
                self.job.run(self.source, self.output, self.work)
        self.assertEqual(set(self.state()["completed"]), {"audio"})
        self.assertFalse((self.work / "diarization.json").exists())
        self.assertFalse(self.output.exists())
        self.assert_dead()

    def test_transient_windows_lock_on_result_promotion_is_retried(self):
        replace = os.replace
        attempts = 0
        def temporarily_locked(source, destination):
            nonlocal attempts
            if Path(source).name == "asr.json" and "engine-runs" in Path(source).parts:
                attempts += 1
                if attempts == 1:
                    error = PermissionError("fichier temporairement verrouillé")
                    error.winerror = 32
                    raise error
            return replace(source, destination)
        with patch("transcrimoi.job.os.replace", side_effect=temporarily_locked):
            self.job.run(self.source, self.output, self.work)
        self.assertEqual(attempts, 2)
        self.assertEqual(self.state()["status"], "completed")

    def test_changed_provenance_output_protection_and_work_lock(self):
        self.job.run(self.source, self.output, self.work)
        with self.assertRaises(FileExistsError):
            self.job.run(self.source, self.output, self.work)
        with self.assertRaises(ValueError):
            Job(self.backend, threads=2).run(self.source, self.root / "new.srt", self.work)
        with work_lock(self.work / ".lock"), self.assertRaises(RuntimeError):
            self.job.run(self.source, self.root / "locked.srt", self.work)
        self.assertEqual(len(self.launches()), 1)
