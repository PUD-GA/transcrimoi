import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.build_windows_installer import compile_installer, find_iscc, installer_version, validate_bundle
from scripts.check_windows_installer import APP_ID, check_installer
from transcrimoi import __version__
from transcrimoi.storage import read_json, sha256_file, write_json

ROOT = Path(__file__).resolve().parents[1]


class WindowsInstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.bundle = self.root / "paquet été"
        self.runtime = self.bundle / "_internal"
        self.runtime.mkdir(parents=True)
        for name in ("Transcrimoi.exe", "transcrimoi-cli.exe"):
            (self.bundle / name).write_bytes(b"not an executable")
        engine = self.runtime / "build/bin/engine.exe"
        engine.parent.mkdir(parents=True)
        engine.write_bytes(b"not a native executable")
        models = {}
        (self.runtime / "models").mkdir()
        for role in ("asr", "diarization", "vad"):
            model = self.runtime / "models" / f"{role}.gguf"
            model.write_bytes(b"not a model")
            models[role] = {"file": model.name, "size": model.stat().st_size, "sha256": sha256_file(model)}
        self.lock = {"models": models}
        write_json(self.root / "backend.lock.json", self.lock)
        write_json(self.runtime / "backend.lock.json", self.lock)
        self.commit = "a" * 40
        self.manifest_path = self.runtime / "build/engine-build.json"
        self.manifest = {"binary": {"file": "bin/engine.exe", "sha256": sha256_file(engine)},
                         "lock_sha256": sha256_file(self.root / "backend.lock.json"),
                         "package": {"runtime": "unified", "source_commit": self.commit, "application": __version__}}
        write_json(self.manifest_path, self.manifest)
        self.report = self.root / "package-report.json"
        self.report_data = {"status": "completed", "frozen": True, "runtime": "unified",
                            "api_cancellation": True, "bundle": str(self.bundle)}
        write_json(self.report, self.report_data)
        self.root_patch = patch("scripts.build_windows_installer.ROOT", self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)

    def validate(self):
        validate_bundle(self.bundle, self.report, commit=self.commit)

    def test_only_a_successfully_tested_matching_bundle_is_accepted(self):
        self.validate()
        for change in ({"status": "failed"}, {"frozen": False}, {"api_cancellation": False},
                       {"bundle": str(self.root / "other")}):
            write_json(self.report, {**self.report_data, **change})
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.validate()
        write_json(self.report, self.report_data)
        self.manifest["package"]["source_commit"] = "b" * 40
        write_json(self.manifest_path, self.manifest)
        with self.assertRaisesRegex(ValueError, "révision"):
            self.validate()

    def test_validation_is_read_only_and_rechecks_models_and_engine(self):
        before = {p.relative_to(self.bundle): sha256_file(p) for p in self.bundle.rglob("*") if p.is_file()}
        self.validate()
        after = {p.relative_to(self.bundle): sha256_file(p) for p in self.bundle.rglob("*") if p.is_file()}
        self.assertEqual(before, after)
        (self.runtime / "models/asr.gguf").write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "Modèle"):
            self.validate()
        (self.runtime / "models/asr.gguf").write_bytes(b"not a model")
        (self.runtime / "build/bin/engine.exe").write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "Moteur"):
            self.validate()

    def test_extra_payload_and_escaping_native_path_are_rejected(self):
        extra = self.bundle / "export.srt"
        extra.write_text("private")
        with self.assertRaisesRegex(ValueError, "Contenu racine"):
            self.validate()
        extra.unlink()
        self.manifest["binary"]["file"] = "../../../outside.exe"
        write_json(self.manifest_path, self.manifest)
        with self.assertRaisesRegex(ValueError, "Moteur"):
            self.validate()

    def test_version_is_traceable_and_invalid_preprocessor_inputs_are_rejected(self):
        self.assertEqual(installer_version("0.5.0", self.commit), ("0.5.0+aaaaaaaa", "0.5.0.0"))
        for version, commit in (("0.5", self.commit), ("0.5.0\nInjected", self.commit),
                                ("65536.0.0", self.commit), ("0.5.0", "../../output")):
            with self.subTest(version=version, commit=commit), self.assertRaises(ValueError):
                installer_version(version, commit)

    def test_compiler_receives_unicode_bundle_and_no_shell(self):
        output = self.root / "output"
        def compile_fake(args, **kwargs):
            self.assertNotIn("shell", kwargs)
            defines = dict(arg[2:].split("=", 1) for arg in args if arg.startswith("/D"))
            self.assertEqual(defines["BundleDir"], str(self.bundle))
            self.assertEqual(defines["InstallerAppId"], APP_ID)
            self.assertEqual(defines["InstallerPublisher"], "Max Beligné")
            path = Path(defines["InstallerOutputDir"]) / (defines["InstallerOutputName"] + ".exe")
            path.write_bytes(b"fake installer, never executed")
        with patch("scripts.build_windows_installer.subprocess.run", side_effect=compile_fake) as run:
            installer = compile_installer(self.bundle, self.report, output, compiler=self.root / "ISCC.exe",
                                          commit=self.commit, publisher="Max Beligné")
        self.assertTrue(installer.name.endswith("windows-x86_64-setup.exe"))
        run.assert_called_once()
        with self.assertRaises(FileExistsError):
            compile_installer(self.bundle, self.report, output, compiler=self.root / "ISCC.exe",
                              commit=self.commit, publisher="Max Beligné")

    def test_compiler_failure_is_not_published_as_success(self):
        with patch("scripts.build_windows_installer.subprocess.run", side_effect=subprocess.CalledProcessError(1, "ISCC")):
            with self.assertRaises(subprocess.CalledProcessError):
                compile_installer(self.bundle, self.report, self.root / "output", compiler=self.root / "ISCC.exe",
                                  commit=self.commit, publisher="publisher")
        self.assertFalse(list((self.root / "output").glob("*.exe")))

    def test_preinstalled_inno_setup_is_used_without_downloading(self):
        compiler = self.root / "Inno Setup 6/ISCC.exe"
        compiler.parent.mkdir()
        compiler.write_bytes(b"fake compiler")
        with patch.dict(os.environ, {"ProgramFiles(x86)": str(self.root)}), \
                patch("scripts.build_windows_installer.shutil.which", return_value=None):
            self.assertEqual(find_iscc(), compiler.resolve())
        self.assertEqual(find_iscc(compiler), compiler.resolve())
        with self.assertRaises(FileNotFoundError):
            find_iscc(self.root / "missing.exe")

    def test_inno_script_is_per_user_and_has_no_recursive_uninstall_or_autorun(self):
        text = (ROOT / "scripts/windows/transcrimoi.iss").read_text(encoding="utf-8")
        directives = [line.strip() for line in text.splitlines() if line.strip() and not line.startswith(";")]
        self.assertIn("PrivilegesRequired=lowest", directives)
        self.assertIn("CreateUninstallRegKey=yes", directives)
        self.assertIn("DefaultDirName={localappdata}\\Programs\\Transcrimoi Experimental", directives)
        self.assertIn("UninstallDisplayName={#InstallerAppName}", directives)
        self.assertNotIn("[UninstallDelete]", directives)
        self.assertNotIn("[Registry]", directives)
        self.assertNotIn("[Run]", directives)
        self.assertIn('MessagesFile: "compiler:Languages\\French.isl"', text)
        self.assertIn("Flags: unchecked", text)
        self.assertIn("recursesubdirs createallsubdirs", text)

    def test_install_check_lifecycle_with_explicitly_fake_installer_and_registry(self):
        directory = self.root / "install-check"
        app = directory / "installation été"
        start_root, desktop_root = self.root / "start", self.root / "desktop"
        start = start_root / "Transcrimoi (expérimental)/Transcrimoi.lnk"
        desktop = desktop_root / "Transcrimoi (expérimental).lnk"
        uninstaller = app / "unins000.exe"
        state = {"installed": False}
        def entry(*, machine=False):
            if machine or not state["installed"]:
                return None
            return {"DisplayName": "Transcrimoi (expérimental)", "DisplayVersion": "test-version",
                    "Publisher": "test-publisher", "InstallLocation": str(app),
                    "UninstallString": f'"{uninstaller}"'}
        def fake_process(args, **kwargs):
            self.assertIn("/VERYSILENT", args)
            if args[0] == str(uninstaller):
                shutil.rmtree(app / "_internal")
                for path in (app / "Transcrimoi.exe", uninstaller, start, desktop):
                    path.unlink()
                state["installed"] = False
            else:
                (app / "_internal").mkdir(parents=True)
                for path in (app / "Transcrimoi.exe", uninstaller, start, desktop):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(b"not executable")
                state["installed"] = True
        def fake_package_check(bundle, output):
            self.assertEqual(bundle, app)
            (output / "api").mkdir(parents=True)
            (output / "api/first.srt").write_text("test export")
        with patch.object(sys, "platform", "win32"), \
                patch("scripts.check_windows_installer.installed_entry", side_effect=entry), \
                patch("scripts.check_windows_installer.user_folder", side_effect=lambda n: start_root if n == 2 else desktop_root), \
                patch("scripts.check_windows_installer.subprocess.run", side_effect=fake_process) as run, \
                patch("scripts.check_windows_installer.check_package", side_effect=fake_package_check):
            report = check_installer(self.root / "fake-setup.exe", directory,
                                     version="test-version", publisher="test-publisher")
        self.assertEqual(run.call_count, 2)
        self.assertEqual(report["status"], "completed")
        self.assertTrue(report["user_data_preserved"])
        self.assertFalse(state["installed"])
        self.assertTrue((app / "export-utilisateur.txt").is_file())

    def test_install_check_refuses_an_existing_installation_before_executing_anything(self):
        directory = self.root / "install-check"
        with patch.object(sys, "platform", "win32"), \
                patch("scripts.check_windows_installer.installed_entry", return_value={"DisplayName": "existing"}), \
                patch("scripts.check_windows_installer.subprocess.run") as run:
            with self.assertRaisesRegex(ValueError, "préexistante"):
                check_installer(self.root / "unused.exe", directory, version="test", publisher="test")
        run.assert_not_called()
        self.assertEqual(read_json(directory / "report.json")["status"], "failed")
