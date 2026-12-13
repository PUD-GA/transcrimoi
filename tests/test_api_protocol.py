import io
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest

from transcrimoi.api import main
from transcrimoi.api_io import ApiControl, ApiOutput
from transcrimoi.api_protocol import MAX_CONTROL_BYTES, ApiError, parse_control, parse_request

RUN_ID = "a" * 32


class ApiProtocolTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="api été ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.value = {"protocol_version": 1, "run_id": RUN_ID,
                      **{key: str(self.root / name) for key, name in (
                          ("source", "source.wav"), ("output", "out.srt"), ("work_dir", "work"),
                          ("project_root", "runtime"), ("engine_build", "engine-build.json"))}}

    def parse(self, value=None):
        return parse_request(json.dumps(self.value if value is None else value).encode())

    def test_request_has_explicit_paths_and_safe_defaults(self):
        request = self.parse()
        self.assertEqual(request.run_id, RUN_ID)
        self.assertEqual(request.threads, 4)
        self.assertEqual(request.format, "sonal-srt")
        self.assertIsNone(request.models_dir)
        self.assertTrue(request.source.is_absolute())

    def test_bad_versions_types_fields_paths_and_workspace_overlap(self):
        for change in ({"protocol_version": True}, {"protocol_version": 2}, {"run_id": "bad"},
                       {"threads": True}, {"threads": 0}, {"threads": 1025}, {"threads": 1.5},
                       {"source": "relative.wav"}, {"models_dir": None}, {"format": "unknown"},
                       {"output": str(self.root / "work/out.srt")}, {"source": str(self.root / "work/source.wav")},
                       {"source": "/bad\0path"}, {"source": "/bad\ud800path"}, {"overwrite": True}):
            with self.subTest(change=change), self.assertRaises(ApiError):
                self.parse({**self.value, **change})

    def test_duplicate_keys_non_finite_numbers_invalid_utf8_and_large_request(self):
        valid = json.dumps(self.value).encode()
        for data in (valid.replace(b'"protocol_version": 1', b'"protocol_version": 1, "protocol_version": 1'),
                     valid.replace(b'"source": "', b'"source": "\xff'),
                     b"[]", b"{broken}", b"{" * 1100, b" " * 65537,
                     json.dumps({**self.value, "threads": float("nan")}).encode()):
            with self.subTest(data=data[:30]), self.assertRaises(ApiError):
                parse_request(data)

    def test_control_is_only_cancel_for_the_current_run(self):
        valid = {"protocol_version": 1, "run_id": RUN_ID, "command": "cancel"}
        parse_control(json.dumps(valid).encode() + b"\n", RUN_ID)
        for change in ({"run_id": "b" * 32}, {"protocol_version": True}, {"command": "run"}, {"extra": 1}):
            with self.subTest(change=change), self.assertRaises(ApiError):
                parse_control(json.dumps({**valid, **change}).encode() + b"\n", RUN_ID)
        for data in (b"{}", b"x" * (MAX_CONTROL_BYTES + 1), b"\n"):
            with self.assertRaises(ApiError):
                parse_control(data, RUN_ID)

    def test_capabilities_and_parser_errors_are_machine_readable_without_models(self):
        for args, code, event in ((["--protocol-version", "1", "capabilities"], 0, "capabilities"),
                                  (["--help"], 0, "capabilities"),
                                  (["--protocol-version", "2", "capabilities"], 2, "error"),
                                  (["--protocol-version", "1", "unknown"], 2, "error"),
                                  (["--protocol-version", "1", "run"], 2, "error")):
            with self.subTest(args=args):
                output = io.BytesIO()
                self.assertEqual(main(args, output=output), code)
                lines = [json.loads(line) for line in output.getvalue().splitlines()]
                self.assertEqual(len(lines), 1)
                self.assertEqual(lines[0]["event"], event)
                self.assertIsNone(lines[0]["run_id"])
                self.assertEqual(lines[0]["seq"], 1)
                if event == "error" and lines[0]["error"]["code"] == "unsupported_protocol":
                    self.assertEqual(lines[0]["error"]["supported_protocol_versions"], [1])
                if event == "capabilities":
                    self.assertEqual(lines[0]["capabilities"]["protocol_versions"], [1])
                    self.assertEqual(lines[0]["capabilities"]["progress_units"]["diarization"], "seconds")


class ApiControlTests(unittest.TestCase):
    def exercise(self, data, *, close=False):
        read_fd, write_fd = os.pipe()
        cancel = threading.Event()
        control = ApiControl(RUN_ID, cancel, read_fd)
        control.start()
        try:
            if data:
                for chunk in (data[:4], data[4:]):
                    os.write(write_fd, chunk)
            if close:
                os.close(write_fd)
                write_fd = None
            self.assertTrue(cancel.wait(2), "Le contrôle n’a pas interrompu le traitement")
            control.finish()
            self.assertFalse(control.thread.is_alive())
            return control
        finally:
            control.finish()
            os.close(read_fd)
            if write_fd is not None:
                os.close(write_fd)

    def test_fragmented_cancel_and_parent_eof(self):
        command = json.dumps({"protocol_version": 1, "run_id": RUN_ID, "command": "cancel"}).encode() + b"\n"
        control = self.exercise(command)
        self.assertEqual(control.reason, "requested")
        self.assertIsNone(control.failure)
        control = self.exercise(b"", close=True)
        self.assertEqual(control.reason, "parent_closed")
        self.assertIsNone(control.failure)

    def test_truncated_oversized_and_foreign_control_cancel_with_protocol_error(self):
        for data, close in ((b"{broken}\n", False), (b"x" * 4097, False), (b"{truncated", True),
                            (json.dumps({"protocol_version": 1, "run_id": "b" * 32, "command": "cancel"}).encode() + b"\n", False)):
            with self.subTest(prefix=data[:20]):
                control = self.exercise(data, close=close)
                self.assertEqual(control.failure.code, "invalid_control")


class ApiOutputTests(unittest.TestCase):
    def test_events_are_utf8_sequenced_and_no_event_can_follow_terminal(self):
        sink = io.BytesIO()
        output = ApiOutput(threading.Event(), sink)
        output.run_id = RUN_ID
        output.emit("started", label="été")
        output.emit("cancelled", reason="requested")
        with self.assertRaises(ApiError):
            output.emit("progress")
        self.assertTrue(output.finish())
        values = [json.loads(line) for line in sink.getvalue().splitlines()]
        self.assertEqual([v["seq"] for v in values], [1, 2])
        self.assertEqual(values[0]["label"], "été")
        self.assertTrue(sink.getvalue().endswith(b"\n"))

    def test_client_backpressure_is_bounded_and_sets_cancellation(self):
        read_fd, write_fd = os.pipe()
        cancel = threading.Event()
        with os.fdopen(write_fd, "wb", buffering=0) as stream:
            output = ApiOutput(cancel, stream)
            try:
                with self.assertRaises(ApiError):
                    for _ in range(1000):
                        output.emit("phase", data="x" * 60000)
                self.assertTrue(cancel.is_set())
                self.assertLessEqual(output.messages.qsize(), 64)
                started = time.monotonic()
                self.assertFalse(output.finish())
                self.assertLess(time.monotonic() - started, 2)
            finally:
                os.close(read_fd)  # Débloquer aussi le writer du test, pas seulement le processus CLI.
                output.thread.join(timeout=2)
                self.assertFalse(output.thread.is_alive())
