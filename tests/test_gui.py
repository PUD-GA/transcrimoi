"""Tests de fenêtre avec vrais threads/processus et FFmpeg, inférence simulée."""
from html import unescape
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import wave

from tests.tools.fake_unified_backend import fake_unified_backend
from transcrimoi.exports import FORMATS, render_export
from transcrimoi.schema import Cue
from transcrimoi.progress import PREFIX

HAS_QT = importlib.util.find_spec("PySide6") is not None
if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QCoreApplication, QEvent, QMimeData, QUrl, Qt
    from PySide6.QtGui import QCloseEvent, QHelpEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton, QStyle, QToolTip
    from transcrimoi.gui import MainWindow, suggested_output, validate_paths


class FakeBackend:
    """Pas un modèle : sortie stable pour tester uniquement l'intégration UI."""
    provenance = {"test_only": "gui"}
    mode = "normal"

    def asr_command(self, audio, threads):
        if self.mode == "slow":
            return [sys.executable, "-c", "import time; time.sleep(60)"]
        if self.mode == "failure":
            return [sys.executable, "-c", "import sys; sys.stderr.write('échec simulé'); sys.exit(2)"]
        words = [] if self.mode in ("silence", "all_unknown") else [{"w": "Bonjour.", "start": 0, "end": .4}]
        text = "Bonjour." if words else ""
        if self.mode in ("unknown", "all_unknown"):
            words.append({"w": "<unk>", "start": .6, "end": .8})
        result = {"text": text, "words": words}
        return [sys.executable, "-c", self.progress_script("asr") + f"print({json.dumps(result)!r})"]

    def diarization_command(self, audio):
        return [sys.executable, "-c", self.progress_script("diarization") +
                'print(\'{"speakers":8,"segments":[{"speaker":0,"start":0,"end":1}]}\')']

    def progress_script(self, phase):
        if self.mode != "progress":
            return ""
        measures = ([("loading", 0, 1), ("vad", 0, 1), ("encoding", 1, 2),
                     ("decoding", 0, 2), ("decoding", 2, 2)] if phase == "asr" else
                    [("loading", 0, 1), ("diarization", .5, 1), ("diarization", 1, 1)])
        lines = b"".join(PREFIX + json.dumps({"stage": stage, "completed": done, "total": total}).encode() + b"\n"
                         for stage, done, total in measures)
        return f"import sys; sys.stderr.buffer.write({lines!r}); sys.stderr.flush(); "


@unittest.skipUnless(HAS_QT and shutil.which("ffmpeg"), "Installer .[gui] et FFmpeg")
class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setApplicationName("transcrimoi-tests")
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="interface été ")
        self.root = Path(self.temp.name)
        self.source = self.root / "entretien été.wav"
        with wave.open(str(self.source), "wb") as audio:
            audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            audio.writeframes(b"\0\0" * 16000)
        self.backend = FakeBackend()
        self.loader = patch("transcrimoi.gui.Backend.verified", return_value=self.backend)
        self.loader.start()
        self.window = MainWindow(self.root, self.root / "work")
        self.window.show()
        self.outcomes = []
        self.window.transcription_finished.connect(self.outcomes.append)
        self.window.set_source(self.source)

    def tearDown(self):
        QToolTip.hideText()
        if self.window.worker is not None:
            self.window.cancel()
            self.wait_for(lambda: self.window.worker is None)
        self.window.close()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        self.loader.stop()
        self.temp.cleanup()

    def test_window_uses_the_packaged_application_icon(self):
        self.assertFalse(self.window.windowIcon().pixmap(32, 32).isNull())

    def wait_for(self, condition, timeout=30):
        deadline = time.monotonic() + timeout
        while not condition() and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertTrue(condition(), self.window.status.text())

    def start_and_wait(self):
        count = len(self.outcomes)
        QTest.mouseClick(self.window.start_button, Qt.MouseButton.LeftButton)
        self.wait_for(lambda: len(self.outcomes) > count)
        return self.outcomes[-1]

    def test_explicit_unified_backend_drives_real_worker_progress_and_exports(self):
        backend = fake_unified_backend(self.root)
        self.window.engine_build = self.root / "experimental-build.json"
        self.window.models_dir = self.root / "shared-models"
        with patch("transcrimoi.gui.UnifiedBackend.verified", return_value=backend) as unified, \
                patch("transcrimoi.gui.Backend.verified", side_effect=AssertionError("Repli interdit")), \
                patch.object(self.window, "on_event", wraps=self.window.on_event) as updates:
            outcome = self.start_and_wait()
        self.assertEqual(outcome["status"], "completed")
        self.assertEqual(outcome["cues"], 2)
        unified.assert_called_once_with(self.root.resolve(), self.window.engine_build, models_dir=self.window.models_dir)
        values = [call.args[0] for call in updates.call_args_list]
        self.assertEqual({e["phase"] for e in values if e["status"] == "progress"}, {"asr", "diarization"})
        self.assertTrue(self.window.result_button.isEnabled())
        runs = [json.loads(line) for line in backend.scenario.with_suffix(".launches").read_text().splitlines()]
        self.assertEqual([run["phases"] for run in runs], [["asr", "diarization"]])

    def test_unified_failure_then_window_resume_reuses_asr(self):
        backend = fake_unified_backend(self.root, "fail_diar")
        self.window.engine_build = self.root / "experimental-build.json"
        with patch("transcrimoi.gui.UnifiedBackend.verified", return_value=backend):
            first = self.start_and_wait()
            self.assertEqual(first["status"], "failed")
            state = json.loads((Path(first["work"]) / "state.json").read_text())
            self.assertEqual(set(state["completed"]), {"audio", "asr"})
            backend.scenario.write_text('{"mode":"normal"}', encoding="utf-8")
            second = self.start_and_wait()
        self.assertEqual(second["status"], "completed")
        self.assertEqual(first["work"], second["work"])
        runs = [json.loads(line) for line in backend.scenario.with_suffix(".launches").read_text().splitlines()]
        self.assertEqual([run["phases"] for run in runs], [["asr", "diarization"], ["diarization"]])

    def test_unified_worker_can_be_cancelled_from_window(self):
        backend = fake_unified_backend(self.root, "wait_cancel")
        self.window.engine_build = self.root / "experimental-build.json"
        with patch("transcrimoi.gui.UnifiedBackend.verified", return_value=backend):
            QTest.mouseClick(self.window.start_button, Qt.MouseButton.LeftButton)
            self.wait_for(lambda: self.window._active_phase == "asr" and self.window.phase_progress.isVisible())
            self.window.cancel()
            self.wait_for(lambda: bool(self.outcomes))
        self.assertEqual(self.outcomes[-1]["status"], "cancelled")
        self.assertFalse(self.window.result_button.isEnabled())
        state = json.loads((Path(self.outcomes[-1]["work"]) / "state.json").read_text())
        self.assertEqual(set(state["completed"]), {"audio"})

    def test_initial_state_and_suggestion(self):
        self.assertEqual(self.window.windowTitle(), "Transcrimoi")
        self.assertIn("Conception TIPS-IA", self.window.subtitle.text())
        self.assertNotIn("Fluid Speech", self.window.subtitle.text())
        self.assertIn("github.com/PUD-GA/transcrimoi", self.window.repository_link.text())
        self.assertEqual(Path(self.window.output_edit.text()), self.source.with_suffix(".srt"))
        self.assertTrue(self.window.start_button.isEnabled())
        self.assertFalse(self.window.cancel_button.isEnabled())
        self.assertFalse(self.window.result_button.isEnabled())
        self.assertEqual(self.window.progress.maximum(), 7)
        self.assertEqual(self.window.progress.value(), 0)
        self.assertEqual(self.window.progress.text(), "0 / 7 étapes terminées")
        self.assertFalse(self.window.phase_progress.isVisible())

    def test_progress_follows_completed_and_reused_phases_without_regressing(self):
        events = [
            ({"phase": "backend_verification", "status": "started"}, 0),
            ({"phase": "verification", "status": "started"}, 1),
            ({"phase": "verification", "status": "started"}, 1),
            ({"phase": "audio", "status": "started"}, 2),
            ({"phase": "audio", "status": "completed"}, 3),
            ({"phase": "asr", "status": "started"}, 3),
            ({"phase": "asr", "status": "reused"}, 4),
            ({"phase": "audio", "status": "completed"}, 4),
            ({"phase": "diarization", "status": "reused"}, 5),
            ({"phase": "assignment", "status": "started"}, 5),
            ({"phase": "assignment", "status": "completed"}, 6),
            ({"phase": "export", "status": "started"}, 6),
            ({"phase": "export", "status": "completed"}, 7),
            ({"phase": "job", "status": "completed"}, 7),
        ]
        for event, expected in events:
            with self.subTest(event=event):
                self.window.on_event(event)
                self.assertEqual(self.window.progress.value(), expected)
                self.assertEqual(self.window.progress.maximum(), 7)

    def test_progress_is_preserved_when_stopping_and_reset_when_starting(self):
        self.window.on_event({"phase": "asr", "status": "started"})
        self.window._set_busy(False)
        self.assertEqual(self.window.progress.value(), 3)
        self.window._set_busy(True)
        self.assertEqual(self.window.progress.value(), 0)
        self.assertEqual(self.window.progress.maximum(), 7)

    def test_detailed_progress_distinguishes_encoding_and_decoding(self):
        self.window.on_event({"phase": "asr", "status": "started"})
        def measure(stage, done, total):
            self.window.on_event({"phase": "asr", "status": "progress", "stage": stage,
                                  "completed": done, "total": total})
        measure("loading", 0, 1)
        self.assertIn("Chargement", self.window.phase_detail.text())
        self.assertEqual(self.window.phase_progress.maximum(), 0)
        measure("vad", 0, 1)
        self.assertIn("Détection", self.window.phase_detail.text())
        measure("encoding", 16, 120)
        self.assertIn("16 / 120", self.window.phase_detail.text())
        self.assertIn("0 transcrits", self.window.phase_detail.text())
        self.assertEqual(self.window.phase_progress.value(), 0)
        measure("decoding", 16, 120)
        fraction = self.window.phase_progress.value()
        self.assertEqual(fraction, 133)
        measure("encoding", 17, 120)
        self.assertIn("16 transcrits", self.window.phase_detail.text())
        self.assertEqual(self.window.phase_progress.value(), fraction)
        self.assertEqual(self.window.progress.value(), 3)
        self.window.on_event({"phase": "asr", "status": "completed"})
        self.assertFalse(self.window.phase_detail.isVisible())
        self.assertFalse(self.window.phase_progress.isVisible())
        self.assertEqual(self.window.progress.value(), 4)

    def test_diarization_progress_uses_analyzed_audio_time_and_ignores_stale_events(self):
        self.window.on_event({"phase": "diarization", "status": "started"})
        self.window.on_event({"phase": "diarization", "status": "progress", "stage": "diarization",
                              "completed": 750, "total": 2100})
        self.assertEqual(self.window.phase_detail.text(), "Audio analysé : 12:30 / 35:00")
        self.assertEqual(self.window.phase_progress.value(), 357)
        self.assertEqual(self.window.progress.value(), 4)
        self.window.on_event({"phase": "asr", "status": "progress", "stage": "decoding",
                              "completed": 1, "total": 1})
        self.assertEqual(self.window.phase_progress.value(), 357)
        self.window.on_event({"phase": "assignment", "status": "started"})
        self.assertFalse(self.window.phase_progress.isVisible())
        self.window.on_event({"phase": "diarization", "status": "progress", "stage": "diarization",
                              "completed": 1000, "total": 2100})
        self.assertFalse(self.window.phase_progress.isVisible())

    def test_empty_audio_progress_and_new_job_reset(self):
        self.window.on_event({"phase": "asr", "status": "started"})
        self.window.on_event({"phase": "asr", "status": "progress", "stage": "decoding",
                              "completed": 0, "total": 0})
        self.assertIn("Aucun segment", self.window.phase_detail.text())
        self.assertEqual(self.window.phase_progress.value(), 1000)
        self.window._set_busy(True)
        self.assertFalse(self.window.phase_progress.isVisible())
        self.assertEqual(self.window.phase_progress.value(), 0)
        self.assertEqual(self.window._segments_decoded, 0)

    def test_native_progress_reaches_widgets_through_worker_signals(self):
        self.backend.mode = "progress"
        snapshots = []
        original = self.window.on_event
        def record(event):
            original(event)
            if event.get("status") == "progress":
                snapshots.append((event["phase"], event["stage"], self.window.progress.value(),
                                  self.window.phase_progress.value(), self.window.phase_detail.text(),
                                  self.window.phase_progress.isVisible()))
        self.window.on_event = record
        result = self.start_and_wait()
        self.assertEqual(result["status"], "completed")
        self.assertEqual(len(snapshots), 8)
        self.assertTrue(all(s[-1] for s in snapshots))
        encoded = next(s for s in snapshots if s[1] == "encoding")
        self.assertEqual(encoded[2:4], (3, 0))
        self.assertIn("1 / 2", encoded[4])
        decoded = [s for s in snapshots if s[1] == "decoding"][-1]
        self.assertEqual(decoded[2:4], (3, 1000))
        self.assertIn("2 / 2 segments transcrits", decoded[4])
        diar = [s for s in snapshots if s[1] == "diarization"][-1]
        self.assertEqual(diar[2:4], (4, 1000))
        self.assertFalse(self.window.phase_progress.isVisible())
        self.assertEqual(self.window.progress.value(), 7)

    def test_success_unicode_path_and_open_result(self):
        result = self.start_and_wait()
        self.assertEqual(result["status"], "completed")
        output = Path(result["output"])
        self.assertIn("Speaker 0: Bonjour.", output.read_text(encoding="utf-8"))
        self.assertTrue(self.window.result_button.isEnabled())
        self.assertTrue(self.window.logs_button.isEnabled())
        self.assertTrue(self.window.start_button.isEnabled())
        self.assertFalse(self.window.cancel_button.isEnabled())
        self.assertIn("SonalPi2", self.window.status.text())
        self.assertEqual(self.window.progress.value(), 7)
        self.assertEqual(self.window.progress.text(), "7 / 7 étapes terminées")
        with patch("transcrimoi.gui.QDesktopServices.openUrl", return_value=True) as opener:
            self.window.open_result()
            self.assertEqual(Path(opener.call_args.args[0].toLocalFile()), output.parent)

    def test_custom_destination_survives_source_losing_focus(self):
        output = self.root / "destination choisie" / "mon résultat.srt"
        self.window.output_edit.setText(str(output))
        self.window.source_edit.setFocus()
        self.app.processEvents()
        result = self.start_and_wait()
        self.assertEqual(result["status"], "completed")
        # macOS résout /var en /private/var ; Windows développe les noms courts 8.3.
        self.assertEqual(Path(result["output"]), output.resolve())
        self.assertTrue(output.is_file())
        self.assertFalse(self.source.with_suffix(".srt").exists())

    def test_custom_destination_through_directory_alias(self):
        actual = self.root / "destination réelle"
        actual.mkdir()
        alias = self.root / "alias"
        try:
            alias.symlink_to(actual.resolve(), target_is_directory=True)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f"Création de lien symbolique indisponible : {error}")
        output = alias / "résultat choisi.srt"
        self.window.output_edit.setText(str(output))
        self.window.source_edit.setFocus()
        self.app.processEvents()
        result = self.start_and_wait()
        self.assertEqual(result["status"], "completed")
        self.assertEqual(Path(result["output"]), output.resolve())
        self.assertTrue(Path(result["output"]).samefile(output))
        self.assertTrue((actual / output.name).is_file())
        self.assertFalse(self.source.with_suffix(".srt").exists())

    def select_format(self, format_id):
        index = self.window.format_combo.findData(format_id)
        self.assertGreaterEqual(index, 0)
        self.window.format_combo.setCurrentIndex(index)

    def test_format_selection_adjusts_extension_and_preserves_custom_directory(self):
        self.assertEqual(self.window.format_combo.count(), 9)
        self.assertEqual(self.window.output_format, "sonal-srt")
        self.window.output_edit.setText(str(self.root / "choisi" / "mon résultat.srt"))
        self.select_format("vtt")
        self.assertEqual(Path(self.window.output_edit.text()), self.root / "choisi" / "mon résultat.vtt")
        self.select_format("nvivo")
        self.assertEqual(Path(self.window.output_edit.text()), self.root / "choisi" / "mon résultat.txt")
        self.window.output_edit.setText(str(self.root / "table.tsv"))
        self.select_format("elan")
        self.assertEqual(Path(self.window.output_edit.text()), self.root / "table.tsv")

    def test_format_previews_match_real_exports_and_follow_selection(self):
        cues = [Cue(0.0, 2.5, "Bonjour, comment allez-vous ?", 0),
                Cue(3.0, 5.0, "Très bien, merci !", 1)]
        for item in FORMATS:
            with self.subTest(format=item.id):
                self.select_format(item.id)
                tooltip = self.window.format_combo.currentData(Qt.ItemDataRole.ToolTipRole)
                self.assertIn(item.label, unescape(tooltip))
                preview = unescape(tooltip.split("<pre", 1)[1].split(">", 1)[1].split("</pre>", 1)[0])
                self.assertEqual(preview.replace(" ⇥ ", "\t"), render_export(cues, item.id).rstrip())
                self.assertEqual(self.window.format_combo.toolTip(), tooltip)
                if "\t" in render_export(cues, item.id):
                    self.assertIn("représente une tabulation", tooltip)
                    self.assertIn("pas un fichier de projet", tooltip)

    def test_format_preview_delay_is_short_and_local_to_format_controls(self):
        combo = self.window.format_combo
        for control in (combo, combo.view(), combo.view().viewport()):
            with self.subTest(control=type(control).__name__):
                self.assertEqual(control.style().styleHint(QStyle.StyleHint.SH_ToolTip_WakeUpDelay), 150)
        self.assertIsNot(combo.style(), self.window.source_button.style())
        self.assertNotIn("Exemple", [button.text() for button in self.window.findChildren(QPushButton)])

    def test_hovering_selected_format_previews_without_changing_destination(self):
        self.select_format("elan")
        combo = self.window.format_combo
        before = (self.window.output_format, self.window.output_edit.text())
        position = combo.rect().center()
        event = QHelpEvent(QEvent.Type.ToolTip, position, combo.mapToGlobal(position))
        QCoreApplication.sendEvent(combo, event)
        self.assertEqual(QToolTip.text(), combo.toolTip())
        self.assertEqual((self.window.output_format, self.window.output_edit.text()), before)
        self.assertIsNone(self.window.worker)

    def test_hovering_format_in_popup_previews_without_selecting(self):
        combo = self.window.format_combo
        combo.showPopup()
        self.app.processEvents()
        view = combo.view()
        index = combo.model().index(combo.findData("vtt"), combo.modelColumn())
        view.scrollTo(index)
        self.app.processEvents()
        position = view.visualRect(index).center()
        event = QHelpEvent(QEvent.Type.ToolTip, position, view.viewport().mapToGlobal(position))
        QCoreApplication.sendEvent(view.viewport(), event)
        self.assertEqual(QToolTip.text(), index.data(Qt.ItemDataRole.ToolTipRole))
        self.assertEqual(self.window.output_format, "sonal-srt")
        combo.hidePopup()

    def test_format_change_does_not_overwrite_an_existing_document(self):
        existing = self.source.with_suffix(".txt")
        existing.write_text("corrigé", encoding="utf-8")
        self.select_format("txt")
        self.assertEqual(Path(self.window.output_edit.text()), self.source.with_name(self.source.stem + " (2).txt"))
        result = self.start_and_wait()
        self.assertEqual(result["status"], "completed")
        self.assertEqual(existing.read_text(encoding="utf-8"), "corrigé")

    def test_each_format_exports_and_reuses_the_same_work(self):
        work = None
        events = []
        original = self.window.on_event
        def record(event):
            events.append(event)
            original(event)
        self.window.on_event = record
        for item in FORMATS:
            with self.subTest(format=item.id):
                self.select_format(item.id)
                self.window.output_edit.setText(str(self.root / (item.id + item.suffix)))
                events.clear()
                result = self.start_and_wait()
                self.assertEqual(result["status"], "completed")
                self.assertEqual(result["output_format"], item.id)
                output = Path(result["output"]).read_text(encoding="utf-8")
                if item.id == "vtt":
                    self.assertTrue(output.startswith("WEBVTT\n\n"))
                    self.assertNotIn("Speaker", output)
                elif item.id == "srt":
                    self.assertNotIn("Speaker", output)
                    self.assertIn(" --> ", output)
                elif item.id == "sonal-srt":
                    self.assertIn("Speaker 0:", output)
                elif item.id == "txt":
                    self.assertEqual(output, "Bonjour.\n")
                else:
                    self.assertIn("SPEAKER_00", output)
                if work is not None:
                    self.assertEqual(work, result["work"])
                    self.assertEqual([e["phase"] for e in events if e.get("status") == "reused"],
                                     ["audio", "asr", "diarization"])
                work = result["work"]

    def test_invalid_destination_text_is_handled_when_changing_format(self):
        self.window.output_edit.setText(self.root.anchor)
        self.select_format("vtt")
        self.assertIsNone(self.window.worker)
        self.assertTrue(self.window.status.text().startswith("Erreur :"))

    def test_format_extension_mismatch_is_rejected_before_loading_backend(self):
        self.select_format("vtt")
        self.window.output_edit.setText(str(self.root / "wrong.srt"))
        self.window.start()
        self.assertIsNone(self.window.worker)
        self.assertIn(".vtt", self.window.status.text())
        from transcrimoi.gui import Backend
        Backend.verified.assert_not_called()

    def test_missing_media_rejected_before_loading_backend(self):
        self.window.source_edit.setText(str(self.root / "absent.mp3"))
        self.window.start()
        self.assertIsNone(self.window.worker)
        self.assertIn("absent", self.window.status.text())
        from transcrimoi.gui import Backend
        Backend.verified.assert_not_called()

    def test_existing_output_never_overwritten(self):
        output = self.source.with_suffix(".srt")
        output.write_text("corrigé", encoding="utf-8")
        self.window.start()
        self.assertIsNone(self.window.worker)
        self.assertEqual(output.read_text(encoding="utf-8"), "corrigé")
        self.assertIn("existe déjà", self.window.status.text())

    def test_output_collision_after_start_is_protected(self):
        output = self.source.with_suffix(".srt")
        def collide(event):
            if event.get("phase") == "asr":
                output.write_text("correction concurrente", encoding="utf-8")
        self.window.on_event = collide
        result = self.start_and_wait()
        self.assertEqual(result["status"], "failed")
        self.assertEqual(output.read_text(encoding="utf-8"), "correction concurrente")

    def test_suggested_output_preserves_all_existing_files(self):
        first = self.source.with_suffix(".srt")
        first.touch()
        second = self.source.with_name(self.source.stem + " (2).srt")
        second.touch()
        self.assertEqual(suggested_output(self.source).name, self.source.stem + " (3).srt")

    def test_path_validation(self):
        for source, output in [("", ""), (str(self.source), str(self.source)),
                               (str(self.source), str(self.root / "out.txt"))]:
            with self.subTest(source=source, output=output), self.assertRaises(ValueError):
                validate_paths(source, output)

    def test_backend_error_restores_controls(self):
        with patch("transcrimoi.gui.Backend.verified", side_effect=ValueError("Modèle corrompu")):
            result = self.start_and_wait()
        self.assertEqual(result["status"], "failed")
        self.assertIn("Modèle corrompu", self.window.status.text())
        self.assertTrue(self.window.start_button.isEnabled())
        self.assertFalse(self.window.result_button.isEnabled())

    def test_long_error_keeps_full_details_without_expanding_status(self):
        message = "Erreur simulée : " + "chemin/" * 100 + "\nDiagnostic complet"
        self.window.set_error(message)
        self.assertLess(len(self.window.status.text()), 180)
        self.assertEqual(self.window._error, message)
        self.assertTrue(self.window.details_button.isVisible())

    def test_native_failure_preserves_last_detailed_measure(self):
        for stage, done, total, expected in (("decoding", 2, 10, 200), ("loading", 0, 1, 0)):
            with self.subTest(stage=stage):
                line = PREFIX + json.dumps({"stage": stage, "completed": done, "total": total}).encode() + b"\n"
                command = [sys.executable, "-c", f"import sys; sys.stderr.buffer.write({line!r}); sys.exit(2)"]
                with patch.object(self.backend, "asr_command", return_value=command):
                    result = self.start_and_wait()
                self.assertEqual(result["status"], "failed")
                self.assertEqual(self.window.progress.value(), 3)
                self.assertEqual(self.window.phase_progress.value(), expected)
                self.assertEqual(self.window.phase_progress.maximum(), 1000)
                self.assertIn("2 / 10" if stage == "decoding" else "Chargement", self.window.phase_detail.text())
                self.assertTrue(self.window.phase_progress.isVisible())
                self.assertIsNone(self.window._active_phase)

    def test_native_error_exposes_logs(self):
        self.backend.mode = "failure"
        result = self.start_and_wait()
        self.assertEqual(result["status"], "failed")
        self.assertIn("Journal", self.window.status.text())
        self.assertEqual(self.window.progress.value(), 3)
        self.assertTrue(self.window.logs_button.isEnabled())
        self.assertFalse(self.source.with_suffix(".srt").exists())

    def test_no_speech_is_explicit(self):
        self.backend.mode = "silence"
        result = self.start_and_wait()
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["cues"], 0)
        self.assertIn("Aucune parole", self.window.status.text())
        self.assertEqual(Path(result["output"]).read_bytes(), b"")

    def test_unknown_omissions_are_reported_without_exporting_marker(self):
        self.backend.mode = "unknown"
        result = self.start_and_wait()
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["omitted_token_count"], 1)
        self.assertIn("1 marqueur(s) <unk> omis", self.window.status.text())
        self.assertNotIn("<unk>", Path(result["output"]).read_text())
        self.assertTrue(self.window.logs_button.isEnabled())

    def test_all_unknown_is_not_misrepresented_as_no_speech(self):
        self.backend.mode = "all_unknown"
        result = self.start_and_wait()
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["cues"], 0)
        self.assertEqual(result["omitted_token_count"], 1)
        self.assertIn("Aucun texte exportable après filtrage", self.window.status.text())
        self.assertNotIn("Aucune parole détectée", self.window.status.text())
        self.assertIn("<unk> omis", self.window.status.text())

    def test_cancellation_and_resume_with_validated_audio(self):
        self.backend.mode = "slow"
        self.window.start()
        self.assertFalse(self.window.source_edit.isEnabled())
        self.assertFalse(self.window.start_button.isEnabled())
        self.assertFalse(self.window.format_combo.isEnabled())
        # Ne pas annuler avant le démarrage de la phase ASR.
        self.wait_for(lambda: self.window.status.text().startswith("Transcription"))
        self.assertEqual(self.window.progress.value(), 3)
        original_worker = self.window.worker
        self.window.start()  # Un second clic ne lance pas une deuxième tâche.
        self.assertIs(self.window.worker, original_worker)
        self.window.on_event({"phase": "asr", "status": "progress", "stage": "decoding",
                              "completed": 2, "total": 10})
        QTest.mouseClick(self.window.cancel_button, Qt.MouseButton.LeftButton)
        # Un événement déjà en attente ne doit pas faire avancer la barre après Annuler.
        self.window.on_event({"phase": "asr", "status": "completed"})
        self.assertEqual(self.window.progress.value(), 3)
        self.wait_for(lambda: self.window.worker is None)
        self.assertEqual(self.outcomes[-1]["status"], "cancelled")
        self.assertEqual(self.window.progress.value(), 3)
        self.assertEqual(self.window.phase_progress.value(), 200)
        self.assertIn("2 / 10", self.window.phase_detail.text())
        work = Path(self.outcomes[-1]["work"])
        state = json.loads((work / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(set(state["completed"]), {"audio"})
        self.assertFalse(self.source.with_suffix(".srt").exists())
        self.backend.mode = "normal"
        events = []
        original = self.window.on_event
        def record(event):
            events.append(event)
            original(event)
        self.window.on_event = record
        result = self.start_and_wait()
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["work"], str(work))
        self.assertIn("audio", [e["phase"] for e in events if e.get("status") == "reused"])

    def test_changed_destination_does_not_invalidate_checkpoints(self):
        first = self.start_and_wait()
        self.window.output_edit.setText(str(self.root / "autre.srt"))
        self.assertFalse(self.window.result_button.isEnabled())
        second = self.start_and_wait()
        self.assertEqual(first["work"], second["work"])
        self.assertEqual(Path(first["output"]).read_bytes(), Path(second["output"]).read_bytes())

    def test_close_refused_then_cancelled_without_destroying_running_thread(self):
        self.backend.mode = "slow"
        self.window.start()
        self.wait_for(lambda: self.window.status.text().startswith("Transcription"))
        with patch("transcrimoi.gui.QMessageBox.question", return_value=QMessageBox.StandardButton.No):
            event = QCloseEvent()
            self.window.closeEvent(event)
            self.assertFalse(event.isAccepted())
            self.assertFalse(self.window.worker.cancel.is_set())
        with patch("transcrimoi.gui.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            event = QCloseEvent()
            self.window.closeEvent(event)
            self.assertFalse(event.isAccepted())
        self.wait_for(lambda: self.window.worker is None)
        self.assertFalse(self.window.isVisible())
        self.assertEqual(self.outcomes[-1]["status"], "cancelled")

    def test_only_one_local_file_is_accepted_for_drop(self):
        class Drop:
            def __init__(self, urls):
                self.data = QMimeData()
                self.data.setUrls(urls)
            def mimeData(self):
                return self.data
        one = QUrl.fromLocalFile(str(self.source))
        self.assertEqual(self.window._dropped_file(Drop([one])), self.source)
        self.assertIsNone(self.window._dropped_file(Drop([one, one])))
        self.assertIsNone(self.window._dropped_file(Drop([QUrl("https://example.org/a.mp3")])))
