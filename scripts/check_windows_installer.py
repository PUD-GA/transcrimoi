#!/usr/bin/env python3
"""Qualification CI de l'installation par utilisateur et de la désinstallation."""
from __future__ import annotations

import ctypes
from pathlib import Path
import shlex
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.check_unified_package import check_package
from transcrimoi.storage import write_json

# Identité stable pour les mises à jour expérimentales, distincte d'une future release.
APP_ID = "Transcrimoi.Unified.Experimental"
APP_NAME = "Transcrimoi (expérimental)"
UNINSTALL_KEY = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{APP_ID}_is1"


def installed_entry(*, machine: bool = False) -> dict | None:
    import winreg
    hive = winreg.HKEY_LOCAL_MACHINE if machine else winreg.HKEY_CURRENT_USER
    try:
        key = winreg.OpenKey(hive, UNINSTALL_KEY, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY)
    except FileNotFoundError:
        return None
    with key:
        return {name: winreg.QueryValueEx(key, name)[0] for name in
                ("DisplayName", "DisplayVersion", "Publisher", "InstallLocation", "UninstallString")}


def user_folder(csidl: int) -> Path:
    buffer = ctypes.create_unicode_buffer(32768)
    code = ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buffer)
    if code != 0:
        raise OSError(f"Dossier Windows introuvable : {csidl} ({code})")
    return Path(buffer.value)


def check_installer(installer: Path, directory: Path, *, version: str, publisher: str) -> dict:
    if sys.platform != "win32":
        raise RuntimeError("Le diagnostic d'installation nécessite Windows")
    directory = directory.resolve()
    directory.mkdir(parents=True, exist_ok=False)
    report = {"status": "running", "app_id": APP_ID, "version": version}
    app = directory / "installation été"
    uninstaller = None
    installed = False
    try:
        # Ne jamais désinstaller une installation préexistante sur un poste développeur.
        if installed_entry() is not None or installed_entry(machine=True) is not None:
            raise ValueError("Installation expérimentale préexistante ; diagnostic réservé à un compte CI propre")
        start = user_folder(2) / APP_NAME / "Transcrimoi.lnk"  # CSIDL_PROGRAMS
        desktop = user_folder(16) / f"{APP_NAME}.lnk"  # CSIDL_DESKTOPDIRECTORY
        if start.exists() or desktop.exists():
            raise ValueError("Raccourci préexistant ; refus de le remplacer pendant le diagnostic")
        subprocess.run([str(installer.resolve()), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-",
                        "/TASKS=desktopicon", f"/DIR={app}", f"/LOG={directory / 'install.log'}"],
                       check=True, timeout=600)
        installed = True
        candidates = list(app.glob("unins*.exe"))
        if len(candidates) != 1:
            raise ValueError("Désinstalleur unique introuvable")
        uninstaller = candidates[0]
        entry = installed_entry()
        if (entry is None or entry["DisplayName"] != APP_NAME or entry["DisplayVersion"] != version
                or entry["Publisher"] != publisher or Path(entry["InstallLocation"]).resolve() != app
                or Path(shlex.split(entry["UninstallString"], posix=False)[0].strip('"')).resolve() != uninstaller.resolve()):
            raise ValueError("Entrée Applications installées invalide")
        if installed_entry(machine=True) is not None:
            raise ValueError("L'installation ne doit pas écrire une entrée tous utilisateurs")
        if not start.is_file() or not desktop.is_file():
            raise ValueError("Raccourci du menu Démarrer ou du bureau absent")
        report["installed_entry"] = entry
        report["shortcuts_created"] = True
        # Même qualification que le ZIP, cette fois depuis les fichiers installés.
        check_package(app, directory / "installed-check")
        outside = directory / "données utilisateur/export.srt"
        inside = app / "export-utilisateur.txt"
        for path in (outside, inside):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("Conserver mes données", encoding="utf-8")
        subprocess.run([str(uninstaller), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                        f"/LOG={directory / 'uninstall.log'}"], check=True, timeout=300)
        # Le bootstrap du désinstalleur peut terminer avant son processus temporaire.
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if (installed_entry() is None and not (app / "Transcrimoi.exe").exists()
                    and not (app / "_internal").exists() and not start.exists() and not desktop.exists()):
                break
            time.sleep(.2)
        if installed_entry() is not None or (app / "Transcrimoi.exe").exists() or (app / "_internal").exists():
            raise ValueError("Fichiers installés ou entrée de désinstallation encore présents")
        if start.exists() or desktop.exists():
            raise ValueError("Raccourcis non supprimés")
        for path in (outside, inside):
            if path.read_text(encoding="utf-8") != "Conserver mes données":
                raise ValueError("Donnée utilisateur modifiée à la désinstallation")
        if not (directory / "installed-check/api/first.srt").is_file():
            raise ValueError("Export du diagnostic supprimé à la désinstallation")
        installed = False
        report.update(status="completed", user_install=True, uninstalled=True,
                      user_data_preserved=True, installed_package_checked=True)
    except BaseException as error:
        report.update(status="failed", error=str(error))
        raise
    finally:
        if installed and uninstaller is not None and uninstaller.is_file():
            try:
                subprocess.run([str(uninstaller), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"],
                               check=True, timeout=300)
            except Exception as error:
                report["cleanup_error"] = str(error)
        write_json(directory / "report.json", report)
    return report
