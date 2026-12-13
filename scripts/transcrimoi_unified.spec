# Paquet expérimental : deux launchers, un runtime et une seule copie des modèles.
import json
import os
import sys
from pathlib import Path

root = Path(SPECPATH).resolve().parent
stage = Path(os.environ["TRANSCRIMOI_PACKAGE_STAGE"])
lock = json.loads((stage / "backend.lock.json").read_text(encoding="utf-8"))
namespace = {}
exec((root / "transcrimoi/__init__.py").read_text(encoding="utf-8"), namespace)
version = namespace["__version__"]
excluded = ["tests", "scripts", "torch", "moondream", "kestrel"]
resources = [(str(stage / "backend.lock.json"), "."),
             (str(stage / "build/engine-build.json"), "build"),
             (str(stage / "notices"), "notices"),
             (str(stage / "examples"), "examples"),
             (str(root / "transcrimoi/assets/transcrimoi.png"), "transcrimoi/assets")]
resources += [(str(stage / "models" / item["file"]), "models") for item in lock["models"].values()]
binaries = [(str(path), "bin") for path in (stage / "bin").iterdir()]
binaries += [(str(path), "build/bin") for path in (stage / "build/bin").iterdir()]
gui = Analysis([str(root / "scripts/desktop_entry.py")], pathex=[str(root)],
               binaries=binaries, datas=resources, excludes=excluded, noarchive=False)
cli = Analysis([str(root / "scripts/cli_entry.py")], pathex=[str(root)],
               binaries=[], datas=[], noarchive=False,
               excludes=excluded + ["PySide6", "shiboken6", "transcrimoi.gui", "transcrimoi.desktop_check"])


def windows_version(name):
    if sys.platform != "win32":
        return None
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VSVersionInfo, VarFileInfo, VarStruct,
    )
    parts = tuple(int(part) for part in version.split("."))
    numbers = (*parts, *([0] * (4 - len(parts))))[:4]
    return VSVersionInfo(ffi=FixedFileInfo(filevers=numbers, prodvers=numbers), kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("FileDescription", name + " — moteur unifié expérimental"),
            StringStruct("FileVersion", version), StringStruct("ProductVersion", version),
            StringStruct("ProductName", "Transcrimoi"),
            StringStruct("OriginalFilename", name + ".exe"),
        ])]), VarFileInfo([VarStruct("Translation", [1033, 1200])]),
    ])


gui_name = "Transcrimoi" if sys.platform == "win32" else "transcrimoi"
gui_exe = EXE(PYZ(gui.pure), gui.scripts, [], exclude_binaries=True, name=gui_name,
              console=False, strip=False, upx=False, version=windows_version(gui_name),
              icon=str(root / "icones/transcrimoi.ico") if sys.platform == "win32" else None)
cli_exe = EXE(PYZ(cli.pure), cli.scripts, [], exclude_binaries=True, name="transcrimoi-cli",
              console=True, strip=False, upx=False, version=windows_version("transcrimoi-cli"),
              icon=str(root / "icones/transcrimoi.ico") if sys.platform == "win32" else None)
collection = COLLECT(gui_exe, cli_exe, gui.binaries, cli.binaries, gui.datas, cli.datas,
                     strip=False, upx=False, name="transcrimoi-unified")
if sys.platform == "darwin":
    bundle = BUNDLE(collection, name="transcrimoi-unified.app", version=version,
                    bundle_identifier="org.transcrimoi.desktop.unified",
                    icon=str(root / "icones/transcrimoi.icns"),
                    info_plist={"NSHighResolutionCapable": True, "LSBackgroundOnly": False})
