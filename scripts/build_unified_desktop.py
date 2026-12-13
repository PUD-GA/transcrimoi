#!/usr/bin/env python3
"""Paquet expérimental GUI + CLI/API, un seul worker et une copie des modèles."""
from __future__ import annotations

import argparse
import importlib.metadata
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.build_desktop import archive_bundle, collect_notices, find_ffmpeg
from scripts.check_unified_package import bundle_paths, check_package
from transcrimoi import __version__
from transcrimoi.backend import UnifiedBackend
from transcrimoi.storage import read_json, sha256_file, write_json


def artifact_name(commit: str) -> str:
    system = {"Darwin": "macos", "Windows": "windows", "Linux": "linux"}[platform.system()]
    machine = {"AMD64": "x86_64", "aarch64": "arm64"}.get(platform.machine(), platform.machine())
    return f"transcrimoi-unified-{__version__}-{commit[:8]}-{system}-{machine}"


def stage_runtime(root: Path, stage: Path, ffmpeg: Path, engine_build: Path) -> None:
    backend = UnifiedBackend.verified(root, engine_build)
    stage.mkdir(parents=True, exist_ok=False)
    for directory in ("bin", "build/bin", "models"):
        (stage / directory).mkdir(parents=True, exist_ok=True)
    shutil.copy2(root / "backend.lock.json", stage / "backend.lock.json")
    name = "transcrimoi-engine" + (".exe" if os.name == "nt" else "")
    engine = stage / "build/bin" / name
    shutil.copy2(backend.engine, engine)
    manifest = read_json(engine_build)
    manifest["binary"] = {"file": f"bin/{name}", "sha256": sha256_file(engine)}
    write_json(stage / "build/engine-build.json", manifest)
    shutil.copy2(ffmpeg, stage / "bin" / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg"))
    for role, source in (("asr", backend.asr_model), ("diarization", backend.diar_model), ("vad", backend.vad_model)):
        shutil.copy2(source, stage / "models" / backend.provenance["lock"]["models"][role]["file"])


def stamp_manifest(runtime: Path, commit: str) -> None:
    # Écrire la cible Resources, sans remplacer le lien Frameworks sur macOS.
    path = (runtime / "build/engine-build.json").resolve()
    manifest = read_json(path)
    manifest["binary"]["sha256"] = sha256_file(runtime / "build" / manifest["binary"]["file"])
    manifest["package"] = {"runtime": "unified", "application": __version__, "source_commit": commit,
                           "platform": platform.platform(), "machine": platform.machine(),
                           "python": platform.python_version(), "pyinstaller": importlib.metadata.version("pyinstaller"),
                           "preview": True, "signed_for_distribution": False}
    write_json(path, manifest)


def make_archive(bundle: Path, destination: Path) -> Path:
    if sys.platform == "darwin" or os.name == "nt":
        return archive_bundle(bundle, destination)
    archive = Path(str(destination) + ".tar.gz")
    with tarfile.open(archive, "w:gz") as stream:
        stream.add(bundle, arcname=bundle.name)
    return archive


def extract_archive(archive: Path, directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=False)
    if sys.platform == "darwin":
        subprocess.run(["ditto", "-x", "-k", str(archive), str(directory)], check=True)
    elif os.name == "nt":
        with zipfile.ZipFile(archive) as stream:
            stream.extractall(directory)
    else:
        with tarfile.open(archive, "r:gz") as stream:
            stream.extractall(directory, filter="data")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine-build", type=Path, default=ROOT / "build/unified-engine/engine-build.json")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist/unified")
    parser.add_argument("--work-dir", type=Path, default=ROOT / "build/unified-desktop")
    parser.add_argument("--ffmpeg", type=Path)
    args = parser.parse_args()
    if sys.version_info < (3, 12):
        parser.error("Le packaging utilise Python 3.12+ ; il est effectué dans GitHub Actions")
    work, output = args.work_dir.resolve(), args.output_dir.resolve()
    if work.exists():
        parser.error("Dossier de build existant ; choisir un nouveau --work-dir")
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    output.mkdir(parents=True, exist_ok=True)
    if any(output.glob(artifact_name(commit) + "*")):
        parser.error("Paquet déjà présent ; choisir un nouveau --output-dir")
    ffmpeg = args.ffmpeg.resolve() if args.ffmpeg else find_ffmpeg()
    stage = work / "runtime"
    stage_runtime(ROOT, stage, ffmpeg, args.engine_build.resolve())
    collect_notices(ROOT, stage, ffmpeg)
    shutil.copy2(ROOT / "docs/paquets-unifies.md", stage / "notices/LISEZ-MOI.md")
    for name in ("paquets-unifies.md", "api-cli.md"):
        shutil.copy2(ROOT / "docs" / name, stage / "notices" / name)
    (stage / "examples").mkdir()
    shutil.copy2(ROOT / "examples/sonalpi-cli-client.mjs", stage / "examples/sonalpi-cli-client.mjs")
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
                    "--distpath", str(work / "dist"), "--workpath", str(work / "pyinstaller"),
                    str(ROOT / "scripts/transcrimoi_unified.spec")], check=True,
                   env={**os.environ, "TRANSCRIMOI_PACKAGE_STAGE": str(stage)})
    bundle = work / "dist" / ("transcrimoi-unified.app" if sys.platform == "darwin" else "transcrimoi-unified")
    runtime, _, _ = bundle_paths(bundle)
    stamp_manifest(runtime, commit)
    if sys.platform == "darwin":
        subprocess.run(["codesign", "--force", "--sign", "-", str(bundle)], check=True)
        subprocess.run(["codesign", "--verify", "--deep", "--strict", str(bundle)], check=True)
    archive = make_archive(bundle, output / artifact_name(commit))
    # Tester l'archive extraite dans un chemin Unicode, avec un cwd isolé.
    extracted = work / "extracted été"
    extract_archive(archive, extracted)
    report = check_package(extracted / bundle.name, work / "self-test")
    if report["status"] != "completed":
        raise RuntimeError("Diagnostic du paquet unifié non abouti")
    write_json(output / f"{archive.name}.sha256.json", {"file": archive.name, "bytes": archive.stat().st_size,
                                                      "sha256": sha256_file(archive)})
    print(f"Paquet expérimental testé : {archive}", flush=True)


if __name__ == "__main__":
    main()
