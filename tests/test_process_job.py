import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from transcrimoi.exports import FORMATS, render_export
from transcrimoi.job import Job, work_lock
from transcrimoi.schema import Cue
from transcrimoi.process import Cancelled, ProcessError, _retry_file_operation, run_process, stop_tree
from transcrimoi.progress import PREFIX
from transcrimoi.srt import parse_srt


def sharing_error(code=32):
    error = PermissionError("Fichier utilisé par un autre processus")
    error.winerror = code
    return error


class FileOperationRetryTests(unittest.TestCase):
    def test_only_windows_sharing_and_lock_errors_are_retried(self):
        for code in (32, 33):
            with self.subTest(winerror=code):
                operation = Mock(side_effect=[sharing_error(code), None])
                with patch("transcrimoi.process.time.sleep") as sleep:
                    _retry_file_operation(operation)
                self.assertEqual(operation.call_count, 2)
                sleep.assert_called_once_with(0.1)

    def test_other_errors_are_not_retried(self):
        error = PermissionError("Accès refusé")
        error.winerror = 5
        operation = Mock(side_effect=error)
        with patch("transcrimoi.process.time.sleep") as sleep:
            with self.assertRaises(PermissionError) as caught:
                _retry_file_operation(operation)
        self.assertIs(caught.exception, error)
        operation.assert_called_once_with()
        sleep.assert_not_called()

    def test_persistent_lock_has_a_bounded_wait(self):
        error = sharing_error()
        operation = Mock(side_effect=error)
        with patch("transcrimoi.process.time.sleep") as sleep:
            with self.assertRaises(PermissionError) as caught:
                _retry_file_operation(operation)
        self.assertIs(caught.exception, error)
        self.assertEqual(operation.call_count, 21)
        self.assertEqual(sleep.call_count, 20)

    def test_cancellation_interrupts_the_retry_wait(self):
        cancel = threading.Event()
        def locked():
            cancel.set()
            raise sharing_error()
        operation = Mock(side_effect=locked)
        with self.assertRaises(Cancelled):
            _retry_file_operation(operation, cancel)
        operation.assert_called_once_with()


class ProcessTests(unittest.TestCase):
    def test_windows_taskkill_is_bounded_and_can_fall_back_to_direct_kill(self):
        for error in (None, OSError("taskkill indisponible"), subprocess.TimeoutExpired("taskkill", 3)):
            with self.subTest(error=error):
                process = Mock(pid=123)
                process.poll.return_value = None
                with patch("transcrimoi.process.os", SimpleNamespace(name="nt")), \
                        patch("transcrimoi.process.subprocess.CREATE_NO_WINDOW", 0, create=True), \
                        patch("transcrimoi.process.subprocess.run", side_effect=error) as run:
                    stop_tree(process)
                self.assertEqual(run.call_args.kwargs["timeout"], 3)
                process.kill.assert_called_once_with()
                process.wait.assert_called_once_with()

    def test_transient_lock_on_existing_partial_allows_a_fresh_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, err = Path(tmp) / "out", Path(tmp) / "err"
            partial = out.with_name("out.part")
            partial.write_text("sortie incomplète à ne pas réutiliser")
            open_file = Path.open
            attempts = 0
            def temporarily_locked(path, *args, **kwargs):
                nonlocal attempts
                if path == partial and args == ("wb",):
                    attempts += 1
                    if attempts == 1:
                        raise sharing_error()
                return open_file(path, *args, **kwargs)
            with patch("transcrimoi.process.Path.open", new=temporarily_locked), \
                    patch("transcrimoi.process.time.sleep"):
                run_process([sys.executable, "-c", "print('nouveau')"], out, err)
            self.assertEqual(attempts, 2)
            self.assertEqual(out.read_text().strip(), "nouveau")
            self.assertFalse(partial.exists())

    def test_transient_output_lock_does_not_discard_successful_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, err = Path(tmp) / "out", Path(tmp) / "err"
            replace = os.replace
            attempts = 0
            def temporarily_locked(source, destination):
                nonlocal attempts
                attempts += 1
                if attempts == 1:
                    raise sharing_error()
                return replace(source, destination)
            with patch("transcrimoi.process.os.replace", side_effect=temporarily_locked), \
                    patch("transcrimoi.process.time.sleep"):
                run_process([sys.executable, "-c", "print('validé')"], out, err)
            self.assertEqual(attempts, 2)
            self.assertEqual(out.read_text().strip(), "validé")
            self.assertFalse(out.with_name("out.part").exists())

    def test_locked_cleanup_preserves_engine_error_and_existing_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, err = Path(tmp) / "out", Path(tmp) / "err"
            out.write_text("ancien résultat valide")
            with patch("transcrimoi.process.Path.unlink", side_effect=sharing_error()), \
                    patch("transcrimoi.process.time.sleep"):
                with self.assertRaisesRegex(ProcessError, "diagnostic moteur"):
                    run_process([sys.executable, "-c",
                                 "import sys; print('partiel'); sys.stderr.write('diagnostic moteur'); sys.exit(2)"],
                                out, err)
            self.assertEqual(out.read_text(), "ancien résultat valide")
            self.assertTrue(out.with_name("out.part").exists())

    def test_locked_cleanup_preserves_cancellation(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, err = Path(tmp) / "out", Path(tmp) / "err"
            cancel = threading.Event()
            cancel.set()
            with patch("transcrimoi.process.Path.unlink", side_effect=sharing_error()), \
                    patch("transcrimoi.process.time.sleep"):
                with self.assertRaises(Cancelled):
                    run_process([sys.executable, "-c", "print('unused')"], out, err, cancel)
            self.assertFalse(out.exists())

    def test_persistent_publish_lock_never_replaces_existing_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, err = Path(tmp) / "out", Path(tmp) / "err"
            out.write_text("ancien résultat valide")
            error = sharing_error()
            with patch("transcrimoi.process.os.replace", side_effect=error), \
                    patch("transcrimoi.process.time.sleep"):
                with self.assertRaises(PermissionError) as caught:
                    run_process([sys.executable, "-c", "print('nouveau')"], out, err)
            self.assertIs(caught.exception, error)
            self.assertEqual(out.read_text(), "ancien résultat valide")
            self.assertFalse(out.with_name("out.part").exists())

    def test_unicode_output_and_path_with_spaces(self):
        with tempfile.TemporaryDirectory(prefix="essai été ") as tmp:
            out, err = Path(tmp) / "sortie.json", Path(tmp) / "erreur.log"
            run_process([sys.executable, "-c", "print('été')"], out, err)
            self.assertEqual(out.read_text().strip(), "été")

    def test_live_progress_and_final_drain_preserve_native_outputs(self):
        with tempfile.TemporaryDirectory(prefix="progression été ") as tmp:
            out, err, ack = (Path(tmp) / name for name in ("out", "err", "ack"))
            first = PREFIX + b'{"stage":"encoding","completed":1,"total":2}\n'
            last = PREFIX + b'{"stage":"decoding","completed":2,"total":2}'
            noise = b"native diagnostic\n" + b"x" * 100000 + b"\n"
            code = ("import sys,time; from pathlib import Path; "
                    f"sys.stderr.buffer.write({first[:15]!r}); sys.stderr.flush(); time.sleep(.15); "
                    f"sys.stderr.buffer.write({first[15:]!r}); sys.stderr.flush(); "
                    "deadline=time.monotonic()+5\n"
                    f"while not Path({str(ack)!r}).exists():\n"
                    " if time.monotonic()>deadline: raise SystemExit(3)\n"
                    " time.sleep(.01)\n"
                    f"sys.stderr.buffer.write(b'native diagnostic\\n'+b'x'*100000+b'\\n'+{last!r}); sys.stderr.flush()\n"
                    "print('{\"text\":\"été\"}')")
            events = []
            def report(event):
                events.append(event)
                self.assertFalse(out.exists())  # JSON publié seulement à la fin.
                ack.touch()
            run_process([sys.executable, "-c", code], out, err, progress=report)
            self.assertEqual([e["stage"] for e in events], ["encoding", "decoding"])
            self.assertEqual(err.read_bytes(), first + noise + last)
            self.assertEqual(json.loads(out.read_text()), {"text": "été"})

    def test_progress_can_cancel_a_running_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, err = Path(tmp) / "out", Path(tmp) / "err"
            cancel = threading.Event()
            line = PREFIX + b'{"stage":"encoding","completed":1,"total":2}\n'
            code = (f"import sys,time; sys.stderr.buffer.write({line!r}); "
                    "sys.stderr.flush(); time.sleep(60)")
            events = []
            def report(event):
                events.append(event)
                cancel.set()
            start = time.monotonic()
            with self.assertRaises(Cancelled):
                run_process([sys.executable, "-c", code], out, err, cancel, progress=report)
            self.assertLess(time.monotonic() - start, 5)
            self.assertEqual(len(events), 1)
            self.assertFalse(out.exists())
            self.assertFalse(out.with_name("out.part").exists())
            self.assertEqual(err.read_bytes(), line)

    def test_progress_is_drained_on_failure_without_publishing_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, err = Path(tmp) / "out", Path(tmp) / "err"
            line = PREFIX + b'{"stage":"loading","completed":0,"total":1}\n'
            code = f"import sys; sys.stderr.buffer.write({line!r}); sys.exit(2)"
            events = []
            with self.assertRaises(ProcessError):
                run_process([sys.executable, "-c", code], out, err, progress=events.append)
            self.assertEqual(events[0]["stage"], "loading")
            self.assertFalse(out.exists())

    def test_failure_does_not_publish_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, err = Path(tmp) / "out", Path(tmp) / "err"
            out.write_text("validé")
            with self.assertRaises(ProcessError):
                run_process([sys.executable, "-c", "import sys; print('partiel'); sys.exit(2)"], out, err)
            self.assertEqual(out.read_text(), "validé")
            self.assertFalse(Path(str(out) + ".part").exists())

    def test_cancellation_during_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            cancel = threading.Event()
            timer = threading.Timer(.2, cancel.set)
            timer.start()
            start = time.monotonic()
            try:
                with self.assertRaises(Cancelled):
                    run_process([sys.executable, "-c", "import time; time.sleep(60)"],
                                Path(tmp) / "out", Path(tmp) / "err", cancel)
            finally:
                timer.cancel()
            self.assertLess(time.monotonic() - start, 5)
            self.assertFalse((Path(tmp) / "out").exists())

    @unittest.skipUnless(os.name == "posix", "Test du groupe POSIX")
    def test_cancellation_kills_child_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            pidfile = Path(tmp) / "child.pid"
            code = ("import subprocess,sys,time; from pathlib import Path; "
                    "p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']); "
                    f"Path({str(pidfile)!r}).write_text(str(p.pid)); time.sleep(60)")
            cancel = threading.Event()
            def trigger():
                for _ in range(100):
                    if pidfile.exists():
                        break
                    time.sleep(.02)
                cancel.set()
            thread = threading.Thread(target=trigger)
            thread.start()
            try:
                with self.assertRaises(Cancelled):
                    run_process([sys.executable, "-c", code], Path(tmp) / "out", Path(tmp) / "err", cancel)
                pid = int(pidfile.read_text())
                # Le signal a été envoyé, mais l'ordonnanceur peut ne pas encore
                # avoir fait passer l'orphelin à l'état mort lors de cette lecture.
                deadline = time.monotonic() + 2
                while True:
                    try:
                        if Path("/proc").is_dir():
                            if Path(f"/proc/{pid}/stat").read_text().split()[2] == "Z":
                                break  # mort, en attente de récolte
                        else:
                            os.kill(pid, 0)  # macOS : /proc n'existe pas
                    except (FileNotFoundError, ProcessLookupError):
                        break
                    if time.monotonic() >= deadline:
                        self.fail(f"Le processus enfant {pid} a survécu à l'annulation")
                    time.sleep(.01)
            finally:
                thread.join(timeout=3)


class FakeBackend:
    """Double de test explicite, jamais utilisé par la CLI ou les mesures réelles."""
    provenance = {"test_only": True}
    fail_diarization = False

    def asr_command(self, audio, threads):
        result = {"text": "Bonjour. Oui.", "words": [
            {"w": "Bonjour.", "start": 0, "end": .4}, {"w": "Oui.", "start": .6, "end": .8}]}
        return [sys.executable, "-c", f"print({json.dumps(result)!r})"]

    def diarization_command(self, audio):
        if self.fail_diarization:
            return [sys.executable, "-c", "raise SystemExit(2)"]
        result = {"segments": [{"speaker": 1, "start": 0, "end": .5},
                               {"speaker": 0, "start": .55, "end": 1}]}
        return [sys.executable, "-c", f"print({json.dumps(result)!r})"]


@unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg nécessaire pour le test de pipeline")
class JobTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="transcrimoi été ")
        self.root = Path(self.temp.name)
        self.source = self.root / "source.wav"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        "anullsrc=r=16000:cl=mono", "-t", "1", str(self.source)], check=True)
        self.work = self.root / "travail"
        self.output = self.root / "résultat.srt"
        self.backend = FakeBackend()
        self.events = []
        self.job = Job(self.backend, event=self.events.append)

    def tearDown(self):
        self.temp.cleanup()

    def test_complete_pipeline_and_reuse(self):
        result = self.job.run(self.source, self.output, self.work)
        self.assertEqual(result["unknown_words"], 0)
        cues = parse_srt(self.output.read_text())
        self.assertEqual([c.speaker for c in cues], [1, 0])
        self.events.clear()
        self.job.run(self.source, self.root / "autre.srt", self.work)
        self.assertEqual([e["phase"] for e in self.events if e["status"] == "reused"],
                         ["audio", "asr", "diarization"])

    def test_progress_is_relayed_without_changing_results_or_reuse(self):
        baseline = self.job.run(self.source, self.output, self.work)
        baseline_output = self.output.read_bytes()
        asr = (self.work / "asr.json").read_bytes()
        diar = (self.work / "diarization.json").read_bytes()
        def command(output, stage):
            # Le stade de l’autre moteur et les lignes malformées sont ignorés.
            lines = [PREFIX + b'{broken}\n']
            for name in ("loading", stage, "diarization" if stage == "decoding" else "decoding"):
                lines.append(PREFIX + json.dumps({"stage": name, "completed": 1, "total": 1}).encode() + b"\n")
            return [sys.executable, "-c", "import sys; "
                    f"sys.stderr.buffer.write({b''.join(lines)!r}); sys.stdout.buffer.write({output!r})"]
        work = self.root / "progress-work"
        output = self.root / "progress.srt"
        self.events.clear()
        with patch.object(self.backend, "asr_command", return_value=command(asr, "decoding")), \
                patch.object(self.backend, "diarization_command", return_value=command(diar, "diarization")):
            result = self.job.run(self.source, output, work)
        self.assertEqual(result, baseline)
        self.assertEqual(output.read_bytes(), baseline_output)
        measures = [e for e in self.events if e["status"] == "progress"]
        self.assertEqual([(e["phase"], e["stage"]) for e in measures],
                         [("asr", "loading"), ("asr", "decoding"),
                          ("diarization", "loading"), ("diarization", "diarization")])
        self.events.clear()
        self.job.run(self.source, self.root / "resumed.srt", work)
        self.assertFalse(any(e["status"] == "progress" for e in self.events))
        self.assertEqual([e["phase"] for e in self.events if e["status"] == "reused"],
                         ["audio", "asr", "diarization"])

    def test_exact_unknown_markers_are_traced_without_modifying_native_output(self):
        raw = {"text": "Oui.", "words": [{"w": "<unk>", "start": .1, "end": .2, "conf": .5},
                                          {"w": "Oui.", "start": .6, "end": .8}]}
        command = [sys.executable, "-c", f"print({json.dumps(raw)!r})"]
        with patch.object(self.backend, "asr_command", return_value=command):
            result = self.job.run(self.source, self.output, self.work)
        original = (self.work / "asr.json").read_bytes()
        self.assertEqual(json.loads(original), raw)
        self.assertEqual(result["native_word_count"], 2)
        self.assertEqual(result["omitted_token_count"], 1)
        self.assertEqual(result["omitted_tokens"], [{"start": .1, "end": .2, "text": "<unk>",
                          "confidence": .5, "reason": "native_unknown_token"}])
        cues = parse_srt(self.output.read_text())
        self.assertEqual([(cue.text, cue.speaker) for cue in cues], [("Oui.", 0)])
        self.assertEqual(len(result["words"]), 1)
        self.assertEqual(result["unknown_words"], 0)
        self.assertEqual(self.events[-1]["omitted_token_count"], 1)
        self.events.clear()
        resumed = self.job.run(self.source, self.root / "second.srt", self.work)
        self.assertEqual(resumed["omitted_tokens"], result["omitted_tokens"])
        self.assertEqual((self.work / "asr.json").read_bytes(), original)
        self.assertEqual([e["phase"] for e in self.events if e["status"] == "reused"],
                         ["audio", "asr", "diarization"])

    def test_only_unknown_markers_produce_empty_srt_with_audit(self):
        raw = {"text": "", "words": [{"w": "<unk>", "start": .1, "end": .2}]}
        with patch.object(self.backend, "asr_command", return_value=[sys.executable, "-c", f"print({json.dumps(raw)!r})"]):
            result = self.job.run(self.source, self.output, self.work)
        self.assertEqual(result["cues"], [])
        self.assertEqual(result["omitted_token_count"], 1)
        self.assertEqual(self.output.read_bytes(), b"")
        self.assertEqual(json.loads((self.work / "result.json").read_text())["omitted_tokens"][0]["start"], .1)

    def test_filter_policy_is_part_of_checkpoint_identity(self):
        self.job.run(self.source, self.output, self.work)
        with patch("transcrimoi.job.OMITTED_ASR_TOKENS", frozenset()), self.assertRaises(ValueError):
            self.job.run(self.source, self.root / "other.srt", self.work)

    def test_every_format_reuses_native_phases_and_preserves_neutral_result(self):
        initial = self.job.run(self.source, self.output, self.work)
        with patch.object(self.backend, "asr_command", side_effect=AssertionError("ASR relancé")), \
                patch.object(self.backend, "diarization_command", side_effect=AssertionError("Diarisation relancée")):
            for item in FORMATS:
                with self.subTest(format=item.id):
                    self.events.clear()
                    output = self.root / (item.id + item.suffix)
                    result = self.job.run(self.source, output, self.work, output_format=item.id)
                    self.assertEqual(result, initial)
                    self.assertEqual(output.read_text(encoding="utf-8"),
                                     render_export([Cue(**cue) for cue in result["cues"]], item.id))
                    self.assertEqual([e["phase"] for e in self.events if e["status"] == "reused"],
                                     ["audio", "asr", "diarization"])
                    self.assertEqual(self.events[-1]["output_format"], item.id)
                    self.assertEqual(json.loads((self.work / "state.json").read_text())["output_format"], item.id)

    def test_wrong_export_extension_is_rejected_before_processing(self):
        with self.assertRaises(ValueError):
            self.job.run(self.source, self.output, self.work, output_format="txt")
        self.assertFalse(self.work.exists())
        self.assertFalse(self.output.exists())

    def test_failure_and_resume_completed_phases(self):
        self.backend.fail_diarization = True
        with self.assertRaises(ProcessError):
            self.job.run(self.source, self.output, self.work)
        self.assertFalse(self.output.exists())
        state = json.loads((self.work / "state.json").read_text())
        self.assertEqual(state["status"], "failed")
        self.assertEqual(set(state["completed"]), {"audio", "asr"})
        self.events.clear()
        self.backend.fail_diarization = False
        self.job.run(self.source, self.output, self.work)
        self.assertEqual([e["phase"] for e in self.events if e["status"] == "reused"], ["audio", "asr"])

    def test_cancelled_job_keeps_validated_audio(self):
        cancel = threading.Event()
        def event(value):
            if value["phase"] == "audio" and value["status"] == "completed":
                cancel.set()
        job = Job(self.backend, cancel=cancel, event=event)
        with self.assertRaises(Cancelled):
            job.run(self.source, self.output, self.work)
        state = json.loads((self.work / "state.json").read_text())
        self.assertEqual(state["status"], "cancelled")
        self.assertEqual(set(state["completed"]), {"audio"})
        self.assertFalse(self.output.exists())

    def test_different_source_or_parameters_are_not_reused(self):
        self.job.run(self.source, self.output, self.work)
        with self.assertRaises(ValueError):
            Job(self.backend, threads=2).run(self.source, self.root / "new.srt", self.work)

    def test_corrupt_cache_is_recomputed(self):
        self.job.run(self.source, self.output, self.work)
        (self.work / "asr.json").write_text("tronqué")
        self.events.clear()
        self.job.run(self.source, self.root / "new.srt", self.work)
        reused = [e["phase"] for e in self.events if e["status"] == "reused"]
        self.assertEqual(reused, ["audio", "diarization"])
        self.assertEqual(len(parse_srt((self.root / "new.srt").read_text())), 2)

    def test_existing_export_is_protected(self):
        self.output.write_text("corrigé")
        with self.assertRaises(FileExistsError):
            self.job.run(self.source, self.output, self.work)
        self.assertEqual(self.output.read_text(), "corrigé")
        self.assertFalse(self.work.exists())

    def test_exclusive_work_lock(self):
        with work_lock(self.work / ".lock"):
            with self.assertRaises(RuntimeError):
                self.job.run(self.source, self.output, self.work)
