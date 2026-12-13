#!/usr/bin/env python3
"""Essais du paquet extrait, depuis un autre cwd et sans Python/FFmpeg hôte."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from transcrimoi.storage import read_json, write_json


def bundle_paths(bundle: Path) -> tuple[Path, Path, Path]:
    if sys.platform == "darwin":
        executables = bundle / "Contents/MacOS"
        return bundle / "Contents/Frameworks", executables / "transcrimoi", executables / "transcrimoi-cli"
    gui = "Transcrimoi.exe" if os.name == "nt" else "transcrimoi"
    cli = "transcrimoi-cli.exe" if os.name == "nt" else "transcrimoi-cli"
    return bundle / "_internal", bundle / gui, bundle / cli


def isolated_environment() -> dict:
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    env["PYTHONNOUSERSITE"] = "1"
    system_root = env.get("SYSTEMROOT", env.get("SystemRoot", r"C:\Windows"))
    env["PATH"] = str(Path(system_root) / "System32") if os.name == "nt" else ""
    return env


def check_package(bundle: Path, directory: Path) -> dict:
    bundle, directory = bundle.resolve(), directory.resolve()
    directory.mkdir(parents=True, exist_ok=False)
    report = {"status": "running", "bundle": str(bundle)}
    runtime, gui, cli = bundle_paths(bundle)
    env = isolated_environment()

    def run(name, args):
        with tempfile.TemporaryDirectory(prefix="transcrimoi-package-cwd-") as cwd, \
                (directory / f"{name}.stdout.log").open("wb") as out, \
                (directory / f"{name}.stderr.log").open("wb") as err:
            try:
                subprocess.run([str(arg) for arg in args], cwd=cwd, env=env, stdout=out, stderr=err,
                               check=True, timeout=300)
            except subprocess.CalledProcessError as error:
                try:
                    diagnostic = read_json(directory / name / "report.json")
                except (OSError, ValueError):
                    diagnostic = None
                if isinstance(diagnostic, dict) and isinstance(diagnostic.get("error"), str):
                    raise RuntimeError(f"Diagnostic {name} en échec : {diagnostic['error'][:6000]}") from error
                raise

    try:
        node = shutil.which("node")
        if node is None:
            raise FileNotFoundError("Node est requis comme hôte de test de l’API")
        for path in (gui, cli, runtime / "build/engine-build.json"):
            if not path.is_file():
                raise FileNotFoundError(f"Composant du paquet absent : {path}")
        if len(list(bundle.rglob("*.gguf"))) != 3:
            raise ValueError("Le paquet doit contenir exactement une copie des trois modèles")
        if any(bundle.rglob("parakeet-cli*")) or any(bundle.rglob("diarize")) or any(bundle.rglob("diarize.exe")):
            raise ValueError("Les anciens CLI ne doivent pas être distribués dans le paquet unifié")
        run("gui", [gui, "--self-test", directory / "gui"])
        gui_report = read_json(directory / "gui/report.json")
        if (gui_report.get("status") != "completed" or gui_report.get("frozen") is not True
                or gui_report.get("runtime") != "unified" or gui_report.get("icon_loaded") is not True):
            raise ValueError("Diagnostic GUI gelé invalide")
        run("cli", [cli, "--self-test", directory / "cli"])
        cli_report = read_json(directory / "cli/report.json")
        if (cli_report.get("status") != "completed" or cli_report.get("frozen") is not True
                or cli_report.get("qt_imported") is not False or cli_report.get("native_launches") != 1):
            raise ValueError("Diagnostic CLI gelé invalide")
        run("api", [node, ROOT / "tests/tools/unified_package_probe.mjs", cli, directory / "api"])
        api_report = read_json(directory / "api/report.json")
        if (api_report.get("status") != "completed" or api_report.get("cancellation") is not True
                or api_report.get("reexport_without_worker") is not True):
            raise ValueError("Diagnostic Node → API gelée invalide")
        for value in api_report["runtime_defaults"].values():
            if not Path(value).resolve().is_relative_to(bundle):
                raise ValueError("Une dépendance de l’API sort du paquet extrait")
        report.update(status="completed", frozen=True, runtime="unified", icon_loaded=True,
                      qt_imported_by_cli=False, native_launches=1, api_protocol=1,
                      api_cancellation=True, reexport_without_worker=True)
    except BaseException as error:
        report.update(status="failed", error=str(error))
        raise
    finally:
        write_json(directory / "report.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    print(check_package(args.bundle, args.output_dir))
