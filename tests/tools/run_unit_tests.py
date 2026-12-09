#!/usr/bin/env python3
"""Suite unittest avec annotations GitHub lisibles même sans accès aux logs détaillés."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def emit_annotations(result, stream=None) -> None:
    for test, details in result.failures + result.errors:
        message = f"{test.id()}\n{details}"
        message = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::error title=Tests unitaires::{message}", file=stream or sys.stdout, flush=True)


def main() -> int:
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    emit_annotations(result)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
