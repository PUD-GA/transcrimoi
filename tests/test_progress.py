import json
import unittest

from transcrimoi.progress import MAX_LINE_BYTES, PREFIX, ProgressReader, parse_progress


def progress_line(stage="encoding", completed=1, total=20):
    return PREFIX + json.dumps({"stage": stage, "completed": completed, "total": total}).encode()


class ProgressTests(unittest.TestCase):
    def test_only_structured_measurements_are_returned(self):
        self.assertEqual(parse_progress(progress_line()), {"stage": "encoding", "completed": 1, "total": 20})
        self.assertEqual(parse_progress(progress_line("diarization", 21.12, 100.5)),
                         {"stage": "diarization", "completed": 21.12, "total": 100.5})
        self.assertEqual(parse_progress(progress_line("decoding", 0, 0))["total"], 0)
        line = PREFIX + b'{"stage":"loading","completed":0,"total":1,"text":"private"}'
        self.assertNotIn("text", parse_progress(line))

    def test_invalid_and_ordinary_logs_are_ignored(self):
        lines = [b"ordinary log", b"TRANSCRIMOI_PROGRESS {broken}", PREFIX + b"[]",
                 PREFIX + b"null", PREFIX + b"{\xff}", PREFIX + b'{"stage":{}}',
                 PREFIX + b'{"stage":"encoding"}',
                 progress_line("unknown"), progress_line("encoding", -1),
                 progress_line("encoding", 21), progress_line("encoding", True),
                 progress_line("encoding", "1"), progress_line("encoding", 1.5),
                 progress_line("loading", 0, 20), progress_line("vad", 0, 0),
                 progress_line("diarization", float("nan")),
                 progress_line("diarization", 0, float("inf")),
                 progress_line("diarization", 0, 10**400),
                 progress_line() + b" " * MAX_LINE_BYTES]
        for line in lines:
            with self.subTest(line=line[:100]):
                self.assertIsNone(parse_progress(line))

    def test_fragmented_lines_and_multiple_events(self):
        events = []
        reader = ProgressReader(events.append)
        first = progress_line()
        for byte in first:
            reader.feed(bytes([byte]))
        self.assertEqual(events, [])
        reader.feed(b"\r\nordinary\n" + progress_line("decoding", 16) + b"\n")
        self.assertEqual([e["completed"] for e in events], [1, 16])
        self.assertEqual(reader.pending, b"")

    def test_oversized_lines_are_skipped_with_bounded_memory_and_recovery(self):
        events = []
        reader = ProgressReader(events.append)
        reader.feed(PREFIX)
        for _ in range(100):
            reader.feed(b"x" * 1024)
            self.assertLessEqual(len(reader.pending), MAX_LINE_BYTES)
        # Même un préfixe valide dans la fin d’une ligne trop longue est ignoré.
        reader.feed(progress_line() + b"\n" + progress_line("decoding", 20) + b"\n")
        self.assertEqual(events, [{"stage": "decoding", "completed": 20, "total": 20}])
