#!/usr/bin/env python3
"""Installateur Inno Setup du paquet unifié déjà testé, puis qualification Windows."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.check_windows_installer import APP_ID, APP_NAME, check_installer
from transcrimoi import __version__
from transcrimoi.storage import read_json, sha256_file, write_json


def find_iscc(explicit: Path | None = None) -> Path:
    if explicit is not None:
        if not explicit.is_file():
            raise FileNotFoundError(f"Compilateur Inno Setup absent : {explicit}")
        return explicit.resolve()
    found = shutil.which("ISCC.exe")
    if found:
        return Path(found).resolve()
    for variable in ("ProgramFiles(x86)", "ProgramFiles"):
        base = os.environ.get(variable)
        if base:
            path = Path(base) / "Inno Setup 6/ISCC.exe"
            if path.is_file():
                return path.resolve()
    raise FileNotFoundError("Inno Setup 6.3+ requis ; utiliser le runner Windows ou fournir --iscc")


def installer_version(version: str, commit: str) -> tuple[str, str]:
    if (re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) is None
            or any(int(part) > 65535 for part in version.split("."))):
        raise ValueError("Version numérique majeure.mineure.correctif requise")
    if re.fullmatch(r"[0-9a-f]{40}", commit) is None:
        raise ValueError("Commit Git complet requis")
    return f"{version}+{commit[:8]}", f"{version}.0"


def validate_bundle(bundle: Path, diagnostic: Path, *, commit: str) -> None:
    """Lecture seule : ne pas ajouter un cache de modèles au paquet déjà vérifié."""
    report = read_json(diagnostic)
    if (report.get("status") != "completed" or report.get("frozen") is not True
            or report.get("runtime") != "unified" or report.get("api_cancellation") is not True
            or Path(report.get("bundle", "")).resolve() != bundle.resolve()):
        raise ValueError("Diagnostic complet du paquet source requis avant installation")
    if {path.name for path in bundle.iterdir()} != {"Transcrimoi.exe", "transcrimoi-cli.exe", "_internal"}:
        raise ValueError("Contenu racine inattendu dans le paquet Windows")
    for name in ("Transcrimoi.exe", "transcrimoi-cli.exe"):
        if not (bundle / name).is_file():
            raise FileNotFoundError(name)
    runtime = bundle / "_internal"
    lock_path = runtime / "backend.lock.json"
    manifest_path = runtime / "build/engine-build.json"
    manifest = read_json(manifest_path)
    package = manifest.get("package", {})
    if (package.get("runtime") != "unified" or package.get("source_commit") != commit
            or package.get("application") != __version__):
        raise ValueError("Paquet d'une autre version ou révision")
    digest = sha256_file(lock_path)
    if digest != sha256_file(ROOT / "backend.lock.json") or digest != manifest.get("lock_sha256"):
        raise ValueError("Verrou du paquet incompatible")
    relative = Path(manifest["binary"]["file"])
    engine = (runtime / "build" / relative).resolve()
    if (relative.is_absolute() or ".." in relative.parts or not engine.is_relative_to((runtime / "build").resolve())
            or sha256_file(engine) != manifest["binary"]["sha256"]):
        raise ValueError("Moteur du paquet modifié ou hors du build")
    lock = read_json(lock_path)
    models = (runtime / "models").resolve()
    expected = set()
    for item in lock["models"].values():
        path = (models / item["file"]).resolve()
        if (not path.is_relative_to(models) or path.stat().st_size != item["size"]
                or sha256_file(path) != item["sha256"]):
            raise ValueError("Modèle du paquet modifié")
        expected.add(path)
    if {path.resolve() for path in bundle.rglob("*.gguf")} != expected:
        raise ValueError("Modèle supplémentaire dans le paquet")
    if any(path.is_symlink() for path in bundle.rglob("*")):
        raise ValueError("Lien symbolique inattendu dans le paquet Windows")


def compile_installer(bundle: Path, diagnostic: Path, output: Path, *, compiler: Path,
                      commit: str, publisher: str) -> Path:
    version, numeric = installer_version(__version__, commit)
    bundle, output = bundle.resolve(), output.resolve()
    validate_bundle(bundle, diagnostic, commit=commit)
    name = f"transcrimoi-unified-{__version__}-{commit[:8]}-windows-x86_64-setup"
    installer = output / f"{name}.exe"
    if installer.exists():
        raise FileExistsError(f"Installateur existant, non écrasé : {installer}")
    defines = {"InstallerAppId": APP_ID, "InstallerAppName": APP_NAME, "InstallerPublisher": publisher,
               "InstallerVersion": version, "NumericVersion": numeric, "BundleDir": str(bundle),
               "RepositoryRoot": str(ROOT), "InstallerOutputDir": str(output), "InstallerOutputName": name}
    if any(any(char in value for char in ('\0', '\n', '\r', '"')) for value in defines.values()):
        raise ValueError("Caractère invalide dans les paramètres de l'installateur")
    output.mkdir(parents=True, exist_ok=True)
    subprocess.run([str(compiler), "/Qp", *[f"/D{key}={value}" for key, value in defines.items()],
                    str(ROOT / "scripts/windows/transcrimoi.iss")], check=True)
    if not installer.is_file():
        raise FileNotFoundError("Inno Setup n'a pas produit l'installateur attendu")
    return installer


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, default=ROOT / "build/unified-desktop/extracted été/transcrimoi-unified")
    parser.add_argument("--package-report", type=Path, default=ROOT / "build/unified-desktop/self-test/report.json")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist/windows-installer")
    parser.add_argument("--work-dir", type=Path, default=ROOT / "build/windows-installer")
    parser.add_argument("--iscc", type=Path)
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Construction réservée à Windows ; utiliser GitHub Actions")
    work = args.work_dir.resolve()
    if work.exists():
        parser.error("Dossier de diagnostic existant ; choisir un nouveau --work-dir")
    compiler = find_iscc(args.iscc)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    publisher = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["authors"][0]["name"]
    installer = compile_installer(args.bundle, args.package_report, args.output_dir, compiler=compiler,
                                  commit=commit, publisher=publisher)
    version, _ = installer_version(__version__, commit)
    check_installer(installer, work, version=version, publisher=publisher)
    write_json(installer.with_suffix(".exe.sha256.json"), {
        "file": installer.name, "bytes": installer.stat().st_size, "sha256": sha256_file(installer),
        "application": __version__, "source_commit": commit, "signed_for_distribution": False,
    })
    print(f"Installateur expérimental construit, installé et désinstallé en test : {installer}")


if __name__ == "__main__":
    main()
