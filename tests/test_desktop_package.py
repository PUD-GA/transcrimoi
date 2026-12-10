import io
import os
from pathlib import Path
import runpy
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zipfile

from scripts.build_desktop import archive_bundle, artifact_name, collect_notices, stage_runtime, stamp_manifest
from transcrimoi import __version__
from transcrimoi.model_verification import verify_model
from transcrimoi.runtime import model_cache_directory, project_root
from transcrimoi.storage import read_json, sha256_file, write_json


class RuntimePathsTests(unittest.TestCase):
    def test_developer_root_and_cache_remain_unchanged(self):
        with patch.object(sys, "frozen", False, create=True):
            self.assertEqual(project_root(), Path(__file__).resolve().parents[1])
            self.assertIsNone(model_cache_directory())

    def test_frozen_root_uses_pyinstaller_resources_not_current_directory(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(sys, "frozen", True, create=True), \
                patch.object(sys, "_MEIPASS", tmp, create=True):
            self.assertEqual(project_root(), Path(tmp))

    def test_frozen_cache_is_in_user_space_on_each_os(self):
        home = Path.home()
        with patch.object(sys, "frozen", True, create=True):
            for name, env, expected in (
                ("win32", {"LOCALAPPDATA": str(home / "local")}, home / "local"),
                ("darwin", {}, home / "Library/Caches"),
                ("linux", {"XDG_CACHE_HOME": str(home / "cache")}, home / "cache"),
            ):
                with self.subTest(platform=name), patch.object(sys, "platform", name), patch.dict(os.environ, env):
                    self.assertEqual(model_cache_directory(), expected / "transcrimoi/model-verification")

    def test_model_cache_does_not_modify_bundle_resources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            model = root / "bundle/model.gguf"
            model.parent.mkdir()
            model.write_bytes(b"fake model")
            expected = {"size": model.stat().st_size, "sha256": sha256_file(model)}
            with patch("transcrimoi.model_verification.model_cache_directory", return_value=root / "user-cache"):
                verify_model(model, **expected)
                with patch("transcrimoi.model_verification.sha256_file") as digest:
                    verify_model(model, **expected)
                    digest.assert_not_called()
            self.assertEqual(list(model.parent.iterdir()), [model])
            self.assertEqual(len(list((root / "user-cache").glob("*.json"))), 1)


class PackageTests(unittest.TestCase):
    def test_macos_spec_sets_the_release_version_and_native_icon(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            (stage / "bin").mkdir()
            write_json(stage / "backend.lock.json", {"models": {}})
            analysis = Mock(return_value=SimpleNamespace(pure=[], scripts=[], binaries=[], datas=[]))
            bundle = Mock()
            shiboken_libraries = [("/runtime/shiboken6.dll", "shiboken6")]
            collect_libraries = Mock(return_value=shiboken_libraries)
            with patch.object(sys, "platform", "darwin"), \
                    patch.dict(sys.modules, {"PyInstaller.utils.hooks": SimpleNamespace(
                        collect_dynamic_libs=collect_libraries)}), \
                    patch.dict(os.environ, {"TRANSCRIMOI_PACKAGE_STAGE": str(stage)}):
                runpy.run_path(str(root / "scripts/transcrimoi.spec"), init_globals={
                    "SPECPATH": str(root / "scripts"), "Analysis": analysis,
                    "PYZ": Mock(), "EXE": Mock(), "COLLECT": Mock(), "BUNDLE": bundle,
                })
            collect_libraries.assert_called_once_with("shiboken6")
            self.assertEqual(analysis.call_args.kwargs["binaries"], shiboken_libraries)
            self.assertEqual(analysis.call_args.kwargs["module_collection_mode"]["shiboken6"], "pyz+py")
            self.assertEqual(bundle.call_args.kwargs["version"], __version__)
            self.assertEqual(bundle.call_args.kwargs["icon"], str(root / "icones/transcrimoi.icns"))
            self.assertIn((str(root / "transcrimoi/assets/transcrimoi.png"), "transcrimoi/assets"),
                          analysis.call_args.kwargs["datas"])

    def test_artifact_name_contains_version_os_and_architecture(self):
        with patch("scripts.build_desktop.platform.system", return_value="Windows"), \
                patch("scripts.build_desktop.platform.machine", return_value="AMD64"):
            self.assertEqual(artifact_name(), f"transcrimoi-preview-{__version__}-windows-x86_64")

    def test_staging_copies_only_declared_runtime_not_private_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, stage = Path(tmp) / "source", Path(tmp) / "stage"
            (root / "models").mkdir(parents=True)
            (root / "native").mkdir()
            models = {}
            for role in ("asr", "vad", "diarization"):
                path = root / "models" / f"{role}.gguf"
                path.write_bytes(b"fake model")
                models[role] = {"file": path.name}
            (root / "models/private.txt").write_text("never packaged")
            cli, diar, ffmpeg = [root / "native" / name for name in ("cli", "diar", "ffmpeg")]
            for path in (cli, diar, ffmpeg):
                path.write_bytes(b"fake executable")
            lock = {"models": models}
            write_json(root / "backend.lock.json", lock)
            write_json(root / "build/backend.json", {"binaries": {"parakeet-cli": {}, "diarize": {}}})
            backend = SimpleNamespace(cli=cli, diarize=diar, provenance={"lock": lock})
            with patch("scripts.build_desktop.Backend.verified", return_value=backend):
                stage_runtime(root, stage, ffmpeg)
            self.assertEqual(sorted(path.name for path in (stage / "models").iterdir()),
                             ["asr.gguf", "diarization.gguf", "vad.gguf"])
            for item in read_json(stage / "build/backend.json")["binaries"].values():
                self.assertTrue(item["path"].startswith("bin/"))
                self.assertEqual(item["sha256"], sha256_file(stage / item["path"]))

    def test_desktop_notices_preserve_project_and_third_party_licenses(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, stage = Path(tmp) / "source", Path(tmp) / "stage"
            files = {"LICENSE": "Apache License, Version 2.0 — project license",
                     "NOTICE": "Project notice with upstream attribution",
                     "AUTHORS.md": "Project authors and affiliations",
                     "docs/paquets-autonomes.md": "test guide",
                     "docs/composants-tiers.md": "test third-party inventory",
                     "docs/formats-export.md": "test export guide",
                     "vendor/parakeet.cpp/LICENSE": "test upstream MIT license",
                     "vendor/parakeet.cpp/third_party/ggml/LICENSE": "test GGML MIT license"}
            for name, text in files.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            write_json(stage / "backend.lock.json", {
                "model_repository": "test/models", "model_revision": "test-revision",
                "models": {"asr": {"repository": "test/fluid", "revision": "test-revision"}},
            })
            with patch("scripts.build_desktop.urllib.request.urlopen",
                       side_effect=lambda *args, **kwargs: io.BytesIO(b"test model license")), \
                    patch("scripts.build_desktop.importlib.metadata.distribution", return_value=SimpleNamespace(files=[])), \
                    patch("scripts.build_desktop.subprocess.run", return_value=SimpleNamespace(stdout=b"test FFmpeg license")):
                collect_notices(root, stage, root / "ffmpeg")
            notices = stage / "notices"
            self.assertEqual((notices / "transcrimoi-LICENSE").read_bytes(), (root / "LICENSE").read_bytes())
            self.assertEqual((notices / "transcrimoi-NOTICE").read_bytes(), (root / "NOTICE").read_bytes())
            self.assertEqual((notices / "AUTHORS.md").read_bytes(), (root / "AUTHORS.md").read_bytes())
            self.assertEqual((notices / "parakeet.cpp-LICENSE").read_text(), "test upstream MIT license")
            self.assertEqual((notices / "ggml-LICENSE").read_text(), "test GGML MIT license")
            self.assertTrue((notices / "FluidSpeechPro-LICENSE.txt").is_file())

    def test_manifest_uses_final_binary_hashes_after_packaging(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = root / "bin/cli"
            binary.parent.mkdir()
            binary.write_bytes(b"rewritten by PyInstaller")
            write_json(root / "build/backend.json", {"binaries": {"cli": {"path": "bin/cli", "sha256": "old"}}})
            with patch("scripts.build_desktop.importlib.metadata.version", return_value="test-only"):
                stamp_manifest(root)
            manifest = read_json(root / "build/backend.json")
            self.assertEqual(manifest["binaries"]["cli"]["sha256"], sha256_file(binary))
            self.assertFalse(manifest["package"]["signed_for_distribution"])

    @unittest.skipUnless(sys.platform.startswith("linux"), "Archive tar Linux")
    def test_linux_archive_preserves_full_name_and_file_permissions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bundle = root / "bundle"
            bundle.mkdir()
            binary = bundle / "transcrimoi"
            binary.write_bytes(b"fake executable")
            binary.chmod(0o755)
            archive = archive_bundle(bundle, root / "transcrimoi-preview-0.2.0-linux-x86_64")
            self.assertEqual(archive.name, "transcrimoi-preview-0.2.0-linux-x86_64.tar.gz")
            with tarfile.open(archive) as stream:
                self.assertEqual(stream.getmember("transcrimoi/transcrimoi").mode & 0o111, 0o111)

    def test_windows_final_archive_is_compressed_and_contains_bundle_directly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bundle = root / "transcrimoi"
            bundle.mkdir()
            (bundle / "Transcrimoi.exe").write_bytes(b"fake executable" * 100)
            with patch("scripts.build_desktop.os", SimpleNamespace(name="nt")), \
                    patch.object(sys, "platform", "win32"):
                archive = archive_bundle(bundle, root / "transcrimoi-preview-windows-x86_64")
            with zipfile.ZipFile(archive) as stream:
                entry = stream.getinfo("transcrimoi/Transcrimoi.exe")
                self.assertEqual(entry.compress_type, zipfile.ZIP_DEFLATED)
                self.assertLess(entry.compress_size, entry.file_size)
                self.assertFalse(any(name.endswith(".zip") for name in stream.namelist()))

    def test_macos_archive_uses_ditto_and_preserves_full_name(self):
        with patch.object(sys, "platform", "darwin"), patch("scripts.build_desktop.subprocess.run") as run:
            result = archive_bundle(Path("transcrimoi.app"), Path("transcrimoi-preview-0.2.0-macos-arm64"))
        self.assertEqual(result.name, "transcrimoi-preview-0.2.0-macos-arm64.app.zip")
        self.assertIn("--keepParent", run.call_args.args[0])
