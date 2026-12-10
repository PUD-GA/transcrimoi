# Préversion autonome : seuls le produit, son runtime et les notices sont collectés.
import json
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_dynamic_libs

root = Path(SPECPATH).resolve().parent
stage = Path(os.environ["TRANSCRIMOI_PACKAGE_STAGE"])
lock = json.loads((stage / "backend.lock.json").read_text(encoding="utf-8"))
a = Analysis(
    [str(root / "scripts/desktop_entry.py")],
    pathex=[str(root)],
    binaries=[(str(path), "bin") for path in (stage / "bin").iterdir()]
             + collect_dynamic_libs("shiboken6"),
    datas=[(str(stage / "backend.lock.json"), "."),
           (str(stage / "build/backend.json"), "build"),
           (str(stage / "notices"), "notices"),
           (str(root / "transcrimoi/assets/transcrimoi.png"), "transcrimoi/assets")]
          + [(str(stage / "models" / item["file"]), "models") for item in lock["models"].values()],
    excludes=["tests", "scripts", "torch", "moondream", "kestrel"],
    # PySide6 checks for a physical sibling shiboken6 directory on Windows,
    # even when its Python modules are importable from PYZ. Keep the package
    # on disk as well, including when dependency scanning relocates its DLLs.
    module_collection_mode={"shiboken6": "pyz+py"},
    noarchive=False,
)
pyz = PYZ(a.pure)
executable_name = "Transcrimoi" if sys.platform == "win32" else "transcrimoi"
namespace = {}
exec((root / "transcrimoi/__init__.py").read_text(encoding="utf-8"), namespace)
version = namespace["__version__"]
version_info = None
if sys.platform == "win32":
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable,
        VSVersionInfo, VarFileInfo, VarStruct,
    )

    version_parts = tuple(int(part) for part in version.split("."))
    version_tuple = (*version_parts, *([0] * (4 - len(version_parts))))[:4]
    version_info = VSVersionInfo(
        ffi=FixedFileInfo(filevers=version_tuple, prodvers=version_tuple),
        kids=[
            StringFileInfo([StringTable("040904B0", [
                StringStruct("CompanyName", "transcrimoi"),
                StringStruct("FileDescription", "Transcrimoi"),
                StringStruct("FileVersion", version),
                StringStruct("InternalName", "Transcrimoi"),
                StringStruct("OriginalFilename", "Transcrimoi.exe"),
                StringStruct("ProductName", "Transcrimoi"),
                StringStruct("ProductVersion", version),
            ])]),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ],
    )
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=executable_name,
          console=False, strip=False, upx=False, version=version_info,
          icon=str(root / "icones/transcrimoi.ico") if sys.platform == "win32" else None)
collection = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="transcrimoi")
if sys.platform == "darwin":
    bundle = BUNDLE(collection, name="transcrimoi.app", bundle_identifier="org.transcrimoi.desktop", version=version,
                    icon=str(root / "icones/transcrimoi.icns"),
                    info_plist={"NSHighResolutionCapable": True})
