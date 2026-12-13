#!/usr/bin/env python3
"""Entrée API de test : seul le backend est remplacé par un double explicite."""
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tests.tools.fake_unified_backend import fake_unified_backend
from transcrimoi.__main__ import main
from transcrimoi.storage import read_json


def run() -> int:
    root = Path(sys.argv[1]).resolve()
    scenario = root / "fake-engine-scenario.json"
    settings = read_json(scenario) if scenario.is_file() else {"mode": "normal"}
    backend = fake_unified_backend(root, settings.get("mode", "normal"))

    def verified(*args, **kwargs):
        if "check" in kwargs:
            kwargs["check"]()
        if settings.get("mode") == "backend_failure":
            raise ValueError("Build de test indisponible")
        return backend

    with patch("transcrimoi.api.UnifiedBackend.verified", side_effect=verified):
        return main(sys.argv[2:])


if __name__ == "__main__":
    raise SystemExit(run())
