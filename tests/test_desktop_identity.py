import importlib.util
import os
from pathlib import Path
import shutil
import shlex
import struct
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tests.paths import ROOT
from transcrimoi.desktop import (APP_ID, configure_application, icon_path,
                                install_linux_launcher, prepare_platform_identity)

HAS_QT = importlib.util.find_spec("PySide6") is not None


class IconResourcesTests(unittest.TestCase):
    def test_png_is_packaged_next_to_the_application(self):
        self.assertEqual(icon_path(), ROOT / "transcrimoi/assets/transcrimoi.png")
        data = icon_path().read_bytes()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(struct.unpack(">II", data[16:24]), (512, 512))

    def test_windows_ico_has_seven_valid_png_representations(self):
        data = (ROOT / "icones/transcrimoi.ico").read_bytes()
        self.assertEqual(struct.unpack("<HHH", data[:6]), (0, 1, 7))
        sizes = []
        for index in range(7):
            width, height, _, _, planes, bits, length, offset = struct.unpack_from("<BBBBHHII", data, 6 + 16 * index)
            self.assertEqual((planes, bits), (1, 32))
            self.assertEqual(len(data[offset:offset + length]), length)
            size = width or 256
            self.assertEqual(size, height or 256)
            self.assertEqual(struct.unpack(">II", data[offset + 16:offset + 24]), (size, size))
            sizes.append(size)
        self.assertEqual(sizes, [16, 24, 32, 48, 64, 128, 256])

    def test_macos_icns_includes_retina(self):
        data = (ROOT / "icones/transcrimoi.icns").read_bytes()
        self.assertEqual(data[:4], b"icns")
        self.assertEqual(struct.unpack(">I", data[4:8])[0], len(data))
        offset, sizes = 8, []
        while offset < len(data):
            length = struct.unpack_from(">I", data, offset + 4)[0]
            self.assertGreater(length, 8)
            self.assertLessEqual(offset + length, len(data))
            sizes.append(struct.unpack_from(">II", data, offset + 24))
            offset += length
        self.assertEqual(sizes, [(size, size) for size in (16, 32, 64, 128, 256, 512, 1024)])

    def test_windows_identity_is_registered_before_qt(self):
        set_id = Mock(return_value=0)
        with patch.object(sys, "platform", "win32"), \
                patch("ctypes.WinDLL", create=True, return_value=SimpleNamespace(
                    SetCurrentProcessExplicitAppUserModelID=set_id)):
            prepare_platform_identity()
        set_id.assert_called_once_with(APP_ID)


@unittest.skipUnless(sys.platform.startswith("linux"), "Intégration du bureau Linux")
class LinuxLauncherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="transcrimoi icône ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data = self.root / "données utilisateur"
        self.executable = self.root / 'paquet été 100% $test "cité"' / "transcrimoi"
        self.executable.parent.mkdir()
        self.executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        self.executable.chmod(0o755)

    def test_installs_only_to_user_data_and_preserves_binary(self):
        with patch.dict(os.environ, {"XDG_DATA_HOME": str(self.data)}):
            launcher = install_linux_launcher(self.executable)
        self.assertEqual(launcher, self.data / "applications/transcrimoi.desktop")
        text = launcher.read_text(encoding="utf-8")
        self.assertIn("Name=Transcrimoi\n", text)
        self.assertIn("100%%", text)
        self.assertIn('\\\\$test', text)
        self.assertIn('\\\\"cité\\\\"', text)
        self.assertIn('Exec=/usr/bin/env "', text)
        self.assertIn("Terminal=false\n", text)
        self.assertEqual((self.data / "icons/hicolor/512x512/apps/transcrimoi.png").read_bytes(),
                         icon_path().read_bytes())
        self.assertEqual(list(self.executable.parent.iterdir()), [self.executable])

    @unittest.skipUnless(shutil.which("gio"), "GIO nécessaire pour tester le vrai parseur .desktop")
    def test_gio_launches_paths_containing_percent_and_quotes(self):
        output = self.root / "launched"
        self.executable.write_text('#!/bin/sh\nprintf "%s" "$0" > ' + shlex.quote(str(output)) + '\n',
                                   encoding="utf-8")
        with patch.dict(os.environ, {"XDG_DATA_HOME": str(self.data)}):
            launcher = install_linux_launcher(self.executable)
        result = subprocess.run(["gio", "launch", str(launcher)], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        deadline = time.monotonic() + 5
        while not output.exists() and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertTrue(output.exists())
        self.assertEqual(output.read_text(encoding="utf-8"), str(self.executable.resolve()))

    def test_relative_xdg_data_home_is_ignored(self):
        with patch.dict(os.environ, {"XDG_DATA_HOME": "relative-not-allowed"}), \
                patch("transcrimoi.desktop.Path.home", return_value=self.root):
            launcher = install_linux_launcher(self.executable)
        self.assertEqual(launcher, self.root / ".local/share/applications/transcrimoi.desktop")

    def test_newline_cannot_inject_desktop_entries(self):
        with patch.dict(os.environ, {"XDG_DATA_HOME": str(self.data) + "\nExec=other"}):
            with self.assertRaisesRegex(ValueError, "saut de ligne"):
                install_linux_launcher(self.executable)
        self.assertFalse(self.data.exists())

    def test_other_platforms_do_not_install_linux_launchers(self):
        with patch.object(sys, "platform", "win32"):
            with self.assertRaisesRegex(ValueError, "réservé à Linux"):
                install_linux_launcher(self.executable)


@unittest.skipUnless(HAS_QT, "Installer .[gui]")
class QtIconTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_application_icon_and_desktop_name_are_configured(self):
        configure_application(self.app)
        self.assertFalse(self.app.windowIcon().pixmap(32, 32).isNull())
        self.assertEqual(self.app.desktopFileName(), "transcrimoi")

    def test_missing_icon_is_not_silently_accepted(self):
        with patch("transcrimoi.desktop.icon_path", return_value=ROOT / "absent.png"):
            with self.assertRaisesRegex(RuntimeError, "icône"):
                configure_application(self.app)

    def test_all_ico_and_icns_representations_are_readable(self):
        from PySide6.QtGui import QImageReader
        for suffix in ("ico", "icns"):
            reader = QImageReader(str(ROOT / f"icones/transcrimoi.{suffix}"))
            self.assertEqual(reader.imageCount(), 7)
            for index in range(reader.imageCount()):
                if index:
                    self.assertTrue(reader.jumpToImage(index))
                self.assertFalse(reader.read().isNull())

    def test_icons_can_be_regenerated_without_altering_the_original(self):
        from scripts.prepare_icons import prepare_icons
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "icones").mkdir()
            source = ROOT / "icones/Ico1Transcrimoi.png"
            shutil.copyfile(source, root / "icones" / source.name)
            prepare_icons(root)
            self.assertEqual((root / "icones" / source.name).read_bytes(), source.read_bytes())
            from PySide6.QtGui import QImageReader
            for name in ("transcrimoi/assets/transcrimoi.png", "icones/transcrimoi.ico", "icones/transcrimoi.icns"):
                reader = QImageReader(str(root / name))
                try:
                    self.assertEqual(reader.imageCount(), 1 if name.endswith("png") else 7)
                    self.assertFalse(reader.read().isNull())
                finally:
                    # QImageReader garde son fichier ouvert ; le fermer avant
                    # TemporaryDirectory.cleanup(), notamment sous Windows.
                    del reader
