"""Identité visuelle et lanceur Linux ; aucune dépendance Qt à l’import."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import sys

APP_ID = "org.transcrimoi.desktop"
DESKTOP_NAME = "transcrimoi"


def icon_path() -> Path:
    # __file__ convient aussi aux wheels et aux ressources collectées par PyInstaller.
    return Path(__file__).resolve().parent / "assets/transcrimoi.png"


def prepare_platform_identity() -> None:
    """À appeler avant QApplication pour l’icône et le regroupement Windows."""
    if sys.platform == "win32":
        import ctypes
        set_id = ctypes.WinDLL("shell32").SetCurrentProcessExplicitAppUserModelID
        set_id.argtypes = [ctypes.c_wchar_p]
        set_id.restype = ctypes.c_long
        set_id(APP_ID)


def configure_application(app) -> None:
    from PySide6.QtGui import QIcon

    app.setApplicationName("Transcrimoi")
    app.setApplicationDisplayName("Transcrimoi")
    app.setOrganizationName("transcrimoi")
    app.setDesktopFileName(DESKTOP_NAME)
    icon = QIcon(str(icon_path()))
    if icon.pixmap(32, 32).isNull():
        raise RuntimeError("L’icône de Transcrimoi est absente ou illisible")
    app.setWindowIcon(icon)


def install_linux_launcher(executable: Path) -> Path:
    """Installer explicitement un lanceur utilisateur, sans déplacer le paquet."""
    if not sys.platform.startswith("linux"):
        raise ValueError("Le lanceur .desktop est réservé à Linux")
    executable = executable.resolve(strict=True)
    if not executable.is_file():
        raise ValueError("Exécutable Transcrimoi attendu")
    base = Path(os.environ.get("XDG_DATA_HOME", ""))
    if not base.is_absolute():
        base = Path.home() / ".local/share"
    target_icon = base / "icons/hicolor/512x512/apps/transcrimoi.png"
    # Refuser une injection de clé dans le .desktop, même via un chemin inhabituel.
    if any(char in str(executable) + str(target_icon) for char in "\r\n\0"):
        raise ValueError("Les chemins du lanceur ne doivent pas contenir de saut de ligne")

    def value(text: str) -> str:
        return text.replace("\\", "\\\\")

    # Exec est analysé par le bureau, jamais par un shell ; %% est un % littéral.
    quoted = str(executable).replace("%", "%%")
    for char in ("\\", '"', "`", "$"):
        quoted = quoted.replace(char, "\\" + char)
    content = ("[Desktop Entry]\nType=Application\nName=Transcrimoi\n"
               "Comment=Transcription et diarisation locales\n"
               # GIO vérifie le premier exécutable avant d’expanser %%. Passer par
               # env permet aussi les chemins contenant %, sans invoquer de shell.
               f'Exec=/usr/bin/env "{value(quoted)}"\n'
               f"Icon={value(str(target_icon))}\nTerminal=false\n"
               "Categories=AudioVideo;Audio;\nStartupWMClass=Transcrimoi\n")
    launcher = base / "applications" / f"{DESKTOP_NAME}.desktop"
    target_icon.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(icon_path(), target_icon)
    launcher.parent.mkdir(parents=True, exist_ok=True)
    launcher.write_text(content, encoding="utf-8")
    launcher.chmod(0o644)
    return launcher
