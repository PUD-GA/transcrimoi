#!/usr/bin/env python3
"""Suite unittest avec annotations GitHub lisibles même sans accès aux logs détaillés."""
import argparse
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from transcrimoi.storage import read_json, sha256_file


def configure_engine(path: Path) -> None:
    path = path.resolve()
    manifest = read_json(path)
    binary = (path.parent / manifest["binary"]["file"]).resolve()
    if not binary.is_relative_to(path.parent) or not binary.is_file():
        raise ValueError("Binaire natif absent ou hors du dossier du manifeste de test")
    if sha256_file(binary) != manifest["binary"]["sha256"]:
        raise ValueError("Empreinte du binaire de test incorrecte")
    os.environ["TRANSCRIMOI_TEST_ENGINE"] = str(binary)
    os.environ["TRANSCRIMOI_TEST_ENGINE_BUILD"] = str(path)


def emit_annotations(result, stream=None) -> None:
    for test, details in result.failures + result.errors:
        message = f"{test.id()}\n{details}"
        message = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::error title=Tests unitaires::{message}", file=stream or sys.stdout, flush=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine-build", type=Path, help="Activer les tests du binaire compilé (chemin portable depuis le manifeste)")
    args = parser.parse_args(argv)
    if args.engine_build is not None:
        configure_engine(args.engine_build)
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    emit_annotations(result)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
