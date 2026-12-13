#!/usr/bin/env python3
"""Hôte de test qui disparaît brutalement après la première progression."""
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
root, request = Path(sys.argv[1]), Path(sys.argv[2])
process = subprocess.Popen([sys.executable, str(ROOT / "tests/tools/fake_api.py"), str(root),
                            "api", "--protocol-version", "1", "run", "--request", str(request)],
                           stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
(root / "controller-pid.json").write_text(json.dumps({"pid": process.pid}), encoding="utf-8")
for line in process.stdout:
    if json.loads(line).get("event") == "progress":
        os._exit(0)  # Pas de close(), pas de cleanup Python : simuler le crash de l'hôte.
raise SystemExit(1)
