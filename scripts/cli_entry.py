"""Launcher console PyInstaller de la CLI/API, sans initialisation de Qt."""
import argparse
import json
from pathlib import Path
import sys

if __name__ == "__main__":
    if sys.argv[1:2] == ["--self-test"]:
        parser = argparse.ArgumentParser()
        parser.add_argument("--self-test", required=True, type=Path)
        args = parser.parse_args()
        try:
            from transcrimoi.package_check import check_cli
            check_cli(args.self_test)
        except Exception as error:
            args.self_test.mkdir(parents=True, exist_ok=True)
            if not (args.self_test / "report.json").exists():
                (args.self_test / "report.json").write_text(
                    json.dumps({"status": "failed", "error": str(error)}), encoding="utf-8")
            raise SystemExit(1)
    else:
        from transcrimoi.__main__ import main
        raise SystemExit(main())
