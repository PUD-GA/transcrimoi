import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from scripts.build_unified_desktop import artifact_name, make_archive, stage_runtime, stamp_manifest
from scripts.check_unified_package import bundle_paths, check_package, isolated_environment
from transcrimoi.api import capabilities
from transcrimoi.backend import UnifiedBackend
from transcrimoi.runtime import default_engine_build
from transcrimoi.storage import read_json, sha256_file, write_json


class UnifiedPackageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.models = self.root / "models"
        self.models.mkdir()
        models = {}
        for role in ("asr", "diarization", "vad"):
            path = self.models / f"{role}.gguf"
            path.write_bytes(b"not a real model")
            models[role] = {"file": path.name, "size": path.stat().st_size, "sha256": sha256_file(path)}
        (self.models / "private.txt").write_text("never packaged")
        self.lock = {"native": {"commit": "native-pin", "ggml_commit": "ggml-pin", "cmake_options": {}}, "models": models}
        write_json(self.root / "backend.lock.json", self.lock)
        self.build = self.root / "native"
        self.build.mkdir()
        self.engine = self.build / "engine"
        self.engine.write_bytes(b"fake native executable")
        self.manifest = {"schema_version": 1, "experimental": True, "protocol_version": 1,
                         "native_commit": "native-pin", "ggml_commit": "ggml-pin", "cmake_options": {},
                         "lock_sha256": sha256_file(self.root / "backend.lock.json"),
                         "binary": {"file": "engine", "sha256": sha256_file(self.engine)}}
        self.manifest_path = self.build / "engine-build.json"
        write_json(self.manifest_path, self.manifest)
        self.ffmpeg = self.root / "ffmpeg"
        self.ffmpeg.write_bytes(b"fake ffmpeg")

    def test_stage_has_one_engine_no_legacy_and_only_declared_models(self):
        stage = self.root / "stage"
        stage_runtime(self.root, stage, self.ffmpeg, self.manifest_path)
        self.assertEqual(len(list(stage.rglob("*.gguf"))), 3)
        self.assertFalse((stage / "models/private.txt").exists())
        self.assertFalse((stage / "build/backend.json").exists())
        self.assertFalse(list(stage.rglob("parakeet-cli*")))
        staged = read_json(stage / "build/engine-build.json")
        engine = stage / "build" / staged["binary"]["file"]
        self.assertEqual(sha256_file(engine), self.manifest["binary"]["sha256"])
        self.assertEqual(UnifiedBackend.verified(stage, stage / "build/engine-build.json").engine, engine.resolve())

    def test_final_manifest_rehashes_packaged_binary_not_source(self):
        stage = self.root / "stage"
        stage_runtime(self.root, stage, self.ffmpeg, self.manifest_path)
        manifest = read_json(stage / "build/engine-build.json")
        engine = stage / "build" / manifest["binary"]["file"]
        engine.write_bytes(b"rewritten by packaging or signing")
        with patch("scripts.build_unified_desktop.importlib.metadata.version", return_value="test-only"):
            stamp_manifest(stage, "a" * 40)
        packaged = read_json(stage / "build/engine-build.json")
        self.assertEqual(packaged["binary"]["sha256"], sha256_file(engine))
        self.assertEqual(packaged["package"]["runtime"], "unified")
        self.assertEqual(packaged["package"]["source_commit"], "a" * 40)
        self.assertFalse(packaged["package"]["signed_for_distribution"])

    def test_defaults_only_change_for_explicitly_frozen_unified_runtime(self):
        package = self.root / "package"
        path = package / "build/engine-build.json"
        write_json(path, {})
        with patch.object(sys, "frozen", False, create=True):
            self.assertIsNone(default_engine_build(package))
        with patch.object(sys, "frozen", True, create=True):
            self.assertEqual(default_engine_build(package), path)
            self.assertIsNone(default_engine_build(self.root))

    def test_frozen_capabilities_expose_relocatable_paths_without_loading_models(self):
        package = self.root / "package"
        write_json(package / "build/engine-build.json", {})
        with patch.object(sys, "frozen", True, create=True), patch.object(sys, "_MEIPASS", str(package), create=True), \
                patch("transcrimoi.api.UnifiedBackend.verified") as load:
            defaults = capabilities()["runtime_defaults"]
        self.assertEqual(defaults["project_root"], str(package))
        self.assertEqual(defaults["engine_build"], str(package / "build/engine-build.json"))
        load.assert_not_called()
        with patch.object(sys, "frozen", False, create=True):
            self.assertIsNone(capabilities()["runtime_defaults"])

    def test_missing_node_host_is_recorded_as_failed_ci_diagnostic(self):
        directory = self.root / "diagnostic"
        with patch("scripts.check_unified_package.shutil.which", return_value=None):
            with self.assertRaisesRegex(FileNotFoundError, "Node"):
                check_package(self.root / "missing-bundle", directory)
        self.assertEqual(read_json(directory / "report.json")["status"], "failed")

    def test_gui_failure_exposes_embedded_diagnostic_in_ci_error(self):
        bundle = self.root / "fake-bundle"
        runtime, gui, cli = bundle_paths(bundle)
        for path in (gui, cli, runtime / "build/engine-build.json"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"not an executable")
        (runtime / "models").mkdir()
        for role in ("asr", "diarization", "vad"):
            (runtime / "models" / f"{role}.gguf").write_bytes(b"not a model")
        directory = self.root / "diagnostic"
        detail = "Cannot reopen VAD weights in extracted été"
        def fail_gui(args, **kwargs):
            write_json(directory / "gui/report.json", {"status": "failed", "error": detail})
            raise subprocess.CalledProcessError(1, args)
        with patch("scripts.check_unified_package.shutil.which", return_value="unused-node"), \
                patch("scripts.check_unified_package.subprocess.run", side_effect=fail_gui):
            with self.assertRaisesRegex(RuntimeError, "Cannot reopen VAD") as failure:
                check_package(bundle, directory)
        self.assertIsInstance(failure.exception.__cause__, subprocess.CalledProcessError)
        self.assertIn(detail, read_json(directory / "report.json")["error"])

    @unittest.skipUnless(os.name == "posix", "Archive Linux avec permissions et liens POSIX")
    def test_linux_archive_preserves_executable_mode_and_shared_runtime_links(self):
        bundle = self.root / "transcrimoi-unified"
        bundle.mkdir()
        binary = bundle / "transcrimoi-cli"
        binary.write_bytes(b"not an executable")
        binary.chmod(0o755)
        (bundle / "shared-link").symlink_to("transcrimoi-cli")
        with patch.object(sys, "platform", "linux"):
            archive = make_archive(bundle, self.root / "archive")
        with tarfile.open(archive, "r:gz") as stream:
            self.assertEqual(stream.getmember("transcrimoi-unified/transcrimoi-cli").mode & 0o777, 0o755)
            self.assertEqual(stream.getmember("transcrimoi-unified/shared-link").linkname, "transcrimoi-cli")

    def test_artifact_names_cannot_be_confused_with_public_preview(self):
        with patch("scripts.build_unified_desktop.platform.system", return_value="Windows"), \
                patch("scripts.build_unified_desktop.platform.machine", return_value="AMD64"):
            name = artifact_name("abcdef0123456789")
        self.assertIn("unified", name)
        self.assertIn("abcdef01", name)
        self.assertTrue(name.endswith("windows-x86_64"))
        self.assertNotIn("preview-", name)

    def test_isolated_child_has_no_host_python_or_ffmpeg_search_path(self):
        with patch.dict(os.environ, {"PYTHONPATH": "private-source", "PYTHONHOME": "host-python"}):
            env = isolated_environment()
        self.assertNotIn("PYTHONPATH", env)
        self.assertNotIn("PYTHONHOME", env)
        self.assertEqual(env["PYTHONNOUSERSITE"], "1")
        if os.name != "nt":
            self.assertEqual(env["PATH"], "")

    def test_spec_has_two_launchers_but_only_one_resource_collection(self):
        root = Path(__file__).resolve().parents[1]
        stage = self.root / "stage"
        (stage / "bin").mkdir(parents=True)
        (stage / "build/bin").mkdir(parents=True)
        write_json(stage / "backend.lock.json", {"models": {}})
        analysis = Mock(return_value=SimpleNamespace(pure=[], scripts=[], binaries=[], datas=[]))
        exe, bundle = Mock(), Mock()
        with patch.dict(os.environ, {"TRANSCRIMOI_PACKAGE_STAGE": str(stage)}), patch.object(sys, "platform", "darwin"):
            runpy.run_path(str(root / "scripts/transcrimoi_unified.spec"), init_globals={
                "SPECPATH": str(root / "scripts"), "Analysis": analysis, "PYZ": Mock(),
                "EXE": exe, "COLLECT": Mock(), "BUNDLE": bundle,
            })
        self.assertEqual(analysis.call_count, 2)
        self.assertTrue(analysis.call_args_list[0].kwargs["datas"])
        self.assertEqual(analysis.call_args_list[1].kwargs["datas"], [])
        self.assertIn("PySide6", analysis.call_args_list[1].kwargs["excludes"])
        self.assertEqual([call.kwargs["console"] for call in exe.call_args_list], [False, True])
        self.assertFalse(bundle.call_args.kwargs["info_plist"]["LSBackgroundOnly"])

    @unittest.skipUnless(os.name == "posix", "Simulation des liens BUNDLE sur POSIX")
    def test_macos_bundle_manifest_links_do_not_weaken_external_manifest_guard(self):
        frames, resources = self.root / "Contents/Frameworks", self.root / "Contents/Resources"
        (frames / "build/bin").mkdir(parents=True)
        (resources / "build").mkdir(parents=True)
        shutil.copytree(self.models, resources / "models")
        (frames / "models").symlink_to(resources / "models", target_is_directory=True)
        write_json(frames / "backend.lock.json", self.lock)
        engine = frames / "build/bin/engine"
        shutil.copy2(self.engine, engine)
        (resources / "build/bin").symlink_to(frames / "build/bin", target_is_directory=True)
        manifest = {**self.manifest, "binary": {"file": "bin/engine", "sha256": sha256_file(engine)},
                    "package": {"runtime": "unified"}}
        write_json(resources / "build/engine-build.json", manifest)
        path = frames / "build/engine-build.json"
        path.symlink_to(resources / "build/engine-build.json")
        with patch("scripts.build_unified_desktop.importlib.metadata.version", return_value="test-only"):
            stamp_manifest(frames, "a" * 40)
        self.assertTrue(path.is_symlink(), "Le rehash ne doit pas remplacer le lien Frameworks → Resources")
        self.assertEqual(read_json(path)["package"]["source_commit"], "a" * 40)
        with patch.object(sys, "frozen", True, create=True), patch.object(sys, "platform", "darwin"), \
                patch("transcrimoi.model_verification.model_cache_directory", return_value=self.root / "cache"):
            self.assertEqual(UnifiedBackend.verified(frames, path).engine, engine.resolve())
            external = self.root / "external"
            external.mkdir()
            (external / "bin").symlink_to(frames / "build/bin", target_is_directory=True)
            write_json(external / "engine-build.json", manifest)
            with self.assertRaisesRegex(ValueError, "hors du dossier"):
                UnifiedBackend.verified(frames, external / "engine-build.json")
