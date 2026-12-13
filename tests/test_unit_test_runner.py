import io
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests.tools.run_unit_tests import configure_engine, emit_annotations
from transcrimoi.storage import sha256_file, write_json


class UnitTestRunnerTests(unittest.TestCase):
    def test_native_test_binary_is_resolved_from_verified_manifest(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ):
            root = Path(tmp)
            binary = root / "Release/engine.exe"
            binary.parent.mkdir()
            binary.write_bytes(b"not an executable")
            path = root / "engine-build.json"
            write_json(path, {"binary": {"file": "Release/engine.exe", "sha256": sha256_file(binary)}})
            configure_engine(path)
            self.assertEqual(os.environ["TRANSCRIMOI_TEST_ENGINE"], str(binary.resolve()))
            self.assertEqual(os.environ["TRANSCRIMOI_TEST_ENGINE_BUILD"], str(path.resolve()))
            binary.write_bytes(b"modified")
            with self.assertRaisesRegex(ValueError, "Empreinte"):
                configure_engine(path)

    def test_native_test_manifest_cannot_execute_binary_outside_its_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = root / "outside"
            binary.write_bytes(b"not an executable")
            path = root / "build/engine-build.json"
            write_json(path, {"binary": {"file": "../outside", "sha256": sha256_file(binary)}})
            with self.assertRaisesRegex(ValueError, "hors du dossier"):
                configure_engine(path)

    def test_failures_and_errors_are_exposed_as_escaped_annotations(self):
        test = SimpleNamespace(id=lambda: "example.test")
        result = SimpleNamespace(failures=[(test, "assertion: 100%\nsecond line")],
                                 errors=[(test, "exception\r\ntraceback")])
        stream = io.StringIO()
        emit_annotations(result, stream)
        lines = stream.getvalue().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("::error title=Tests unitaires::example.test%0Aassertion: 100%25%0Asecond line", lines[0])
        self.assertIn("exception%0D%0Atraceback", lines[1])

    def test_success_produces_no_error_annotations(self):
        stream = io.StringIO()
        emit_annotations(SimpleNamespace(failures=[], errors=[]), stream)
        self.assertEqual(stream.getvalue(), "")
