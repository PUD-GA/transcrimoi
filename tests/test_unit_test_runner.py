import io
from types import SimpleNamespace
import unittest

from tests.tools.run_unit_tests import emit_annotations


class UnitTestRunnerTests(unittest.TestCase):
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
