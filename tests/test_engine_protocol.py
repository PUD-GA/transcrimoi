"""Contrat expérimental : aucun modèle ni exécutable natif nécessaire."""
import json
import unittest

from transcrimoi.engine_protocol import (
    ARTIFACTS, MAX_LINE_BYTES, PREFIX, EngineEventReader, EngineSession, ProtocolError, parse_event,
)

RUN_ID = "a" * 32


def event(seq=1, kind="phase_started", **fields):
    value = {"protocol_version": 1, "run_id": RUN_ID, "seq": seq, "event": kind, **fields}
    return PREFIX + json.dumps(value, ensure_ascii=False).encode("utf-8") + b"\n"


class EngineEventTests(unittest.TestCase):
    def test_native_logs_and_legacy_progress_are_not_control_events(self):
        for line in (b"loading model\n", b"TRANSCRIMOI_PROGRESS {}\n", b"x" * 10000):
            self.assertIsNone(parse_event(line))

    def test_event_has_no_transcribed_text_and_accepts_real_progress(self):
        value = parse_event(event(kind="progress", phase="asr", stage="decoding", completed=16, total=32))
        self.assertEqual(value["completed"], 16)
        self.assertNotIn("text", value)
        value = parse_event(event(kind="progress", phase="diarization", stage="diarization",
                                  completed=21.12, total=45.0))
        self.assertEqual(value["completed"], 21.12)

    def test_malformed_control_messages_fail_instead_of_being_ignored(self):
        for payload in (b"{broken}", b"[]", b"null", b"\xff", b"{" * 1100):
            with self.subTest(payload=payload[:20]), self.assertRaises(ProtocolError):
                parse_event(PREFIX + payload)
        with self.assertRaises(ProtocolError):
            parse_event(PREFIX + b" " * MAX_LINE_BYTES)

    def test_duplicate_keys_and_non_finite_numbers_are_rejected(self):
        valid = event(phase="asr").decode("utf-8")
        duplicate = valid.replace('"protocol_version": 1', '"protocol_version": 1, "protocol_version": 1')
        with self.assertRaises(ProtocolError):
            parse_event(duplicate.encode("utf-8"))
        for number in (float("nan"), float("inf"), -float("inf")):
            with self.subTest(number=number), self.assertRaises(ProtocolError):
                parse_event(event(kind="progress", phase="diarization", stage="diarization",
                                  completed=number, total=10))

    def test_unknown_versions_fields_and_event_types_are_rejected(self):
        valid = json.loads(event(phase="asr")[len(PREFIX):])
        for change in ({"protocol_version": 2}, {"protocol_version": True}, {"seq": True},
                       {"seq": 0}, {"seq": 2 ** 53}, {"run_id": "../other"},
                       {"run_id": None}, {"event": "something_else"},
                       {"phase": []}, {"text": "ne pas accepter un champ imprévu"}):
            with self.subTest(change=change), self.assertRaises(ProtocolError):
                parse_event(PREFIX + json.dumps({**valid, **change}).encode())
        del valid["phase"]
        with self.assertRaises(ProtocolError):
            parse_event(PREFIX + json.dumps(valid).encode())

    def test_result_only_names_the_expected_artifact_not_an_arbitrary_path(self):
        for phase, artifact in ARTIFACTS.items():
            value = parse_event(event(kind="result_ready", phase=phase, artifact=artifact, bytes=123))
            self.assertEqual(value["artifact"], artifact)
        for artifact in ("../asr.json", "/tmp/asr.json", "C:\\work\\asr.json", "asr.json.part", "diarization.json"):
            with self.subTest(artifact=artifact), self.assertRaises(ProtocolError):
                parse_event(event(kind="result_ready", phase="asr", artifact=artifact, bytes=123))
        for size in (True, 0, -1, 1.5, "12"):
            with self.subTest(size=size), self.assertRaises(ProtocolError):
                parse_event(event(kind="result_ready", phase="asr", artifact="asr.json", bytes=size))

    def test_progress_uses_existing_measurement_rules_and_the_right_phase(self):
        for phase, stage, completed, total in (
                ("asr", "diarization", 1, 2), ("diarization", "decoding", 1, 2),
                ("asr", "decoding", 2, 1), ("asr", "decoding", 0.5, 1),
                ("asr", "loading", 0, 10), ("asr", "encoding", True, 2),
                ("asr", "encoding", 0, -1)):
            with self.subTest(phase=phase, stage=stage, completed=completed, total=total), \
                    self.assertRaises(ProtocolError):
                parse_event(event(kind="progress", phase=phase, stage=stage, completed=completed, total=total))
        self.assertIsNotNone(parse_event(event(kind="progress", phase="asr", stage="decoding", completed=0, total=0)))

    def test_error_codes_and_phases_are_validated(self):
        for phase in (None, "asr", "diarization"):
            self.assertEqual(parse_event(event(kind="error", phase=phase, code="model_load"))["code"], "model_load")
        for phase, code in (("audio", "inference"), (None, "unknown"), (None, [])):
            with self.subTest(phase=phase, code=code), self.assertRaises(ProtocolError):
                parse_event(event(kind="error", phase=phase, code=code))


class EngineReaderTests(unittest.TestCase):
    def test_fragmented_events_and_large_native_logs(self):
        received = []
        reader = EngineEventReader(lambda line: received.append(parse_event(line)))
        line = event(phase="asr")
        reader.feed(b"native log\n" + line[:5])
        reader.feed(line[5:19])
        reader.feed(line[19:] + b"x" * 100000)
        self.assertLessEqual(len(reader.pending), MAX_LINE_BYTES)
        reader.feed(b"ignored until newline\n" + event(2, "error", phase="asr", code="model_load"))
        reader.finish()
        self.assertEqual([item["event"] for item in received], ["phase_started", "error"])

    def test_oversized_control_is_fatal_even_when_fragmented(self):
        reader = EngineEventReader(lambda line: None)
        reader.feed(PREFIX[:3])
        with self.assertRaises(ProtocolError):
            reader.feed(PREFIX[3:] + b"x" * MAX_LINE_BYTES)

    def test_unterminated_control_is_not_a_completed_event(self):
        reader = EngineEventReader(lambda line: self.fail("Événement incomplet relayé"))
        reader.feed(event(phase="asr").rstrip(b"\n"))
        with self.assertRaises(ProtocolError):
            reader.finish()

    def test_unterminated_ordinary_log_can_be_discarded(self):
        reader = EngineEventReader(lambda line: self.fail("Journal relayé comme événement"))
        reader.feed(b"native last line")
        reader.finish()
        self.assertEqual(reader.pending, b"")


class EngineSessionTests(unittest.TestCase):
    def setUp(self):
        self.session = EngineSession(RUN_ID, ("asr", "diarization"))

    def result_ready(self, seq, phase):
        self.session.receive(event(seq, "result_ready", phase=phase, artifact=ARTIFACTS[phase], bytes=123))

    def test_complete_run_requires_two_separate_checkpoint_acknowledgements(self):
        self.session.receive(event(1, phase="asr"))
        self.session.receive(event(2, "progress", phase="asr", stage="decoding", completed=1, total=1))
        self.result_ready(3, "asr")
        ack = json.loads(self.session.acknowledge_result("asr"))
        self.assertEqual(ack, {"protocol_version": 1, "run_id": RUN_ID,
                               "command": "ack_result", "phase": "asr", "result_seq": 3})
        self.session.receive(event(4, phase="diarization"))
        self.result_ready(5, "diarization")
        self.session.acknowledge_result("diarization")
        self.session.receive(event(6, "completed"))
        self.assertTrue(self.session.terminal)

    def test_single_phase_modes_support_resuming_only_missing_work(self):
        for phase in ARTIFACTS:
            with self.subTest(phase=phase):
                session = EngineSession(RUN_ID, (phase,))
                session.receive(event(1, phase=phase))
                session.receive(event(2, "result_ready", phase=phase, artifact=ARTIFACTS[phase], bytes=123))
                session.acknowledge_result(phase)
                session.receive(event(3, "completed"))
                self.assertTrue(session.terminal)

    def test_invalid_phase_selection_or_identifier_fails_before_start(self):
        for phases in ((), ("diarization", "asr"), ("asr", "asr"), ("audio",), ["asr"], "asr"):
            with self.subTest(phases=phases), self.assertRaises(ProtocolError):
                EngineSession(RUN_ID, phases)
        with self.assertRaises(ProtocolError):
            EngineSession("wrong-id", ("asr",))

    def test_wrong_run_duplicate_or_missing_sequence_does_not_advance_session(self):
        for line in (event(2, phase="asr"), event(1, phase="asr").replace(RUN_ID.encode(), b"b" * 32)):
            with self.assertRaises(ProtocolError):
                self.session.receive(line)
            self.assertEqual(self.session.next_seq, 1)
        self.session.receive(event(1, phase="asr"))
        with self.assertRaises(ProtocolError):
            self.session.receive(event(1, phase="asr"))
        self.assertEqual(self.session.next_seq, 2)

    def test_native_logs_do_not_advance_sequence(self):
        self.assertIsNone(self.session.receive(b"native log\n"))
        self.assertEqual(self.session.next_seq, 1)

    def test_cannot_skip_start_or_enter_wrong_phase(self):
        for line in (event(1, phase="diarization"), event(1, "result_ready", phase="asr", artifact="asr.json", bytes=123),
                     event(1, "progress", phase="asr", stage="loading", completed=0, total=1), event(1, "completed")):
            with self.assertRaises(ProtocolError):
                self.session.receive(line)
            self.assertEqual(self.session.next_seq, 1)

    def test_diarization_waits_for_asr_ack_and_ack_cannot_be_fabricated(self):
        with self.assertRaises(ProtocolError):
            self.session.acknowledge_result("asr")
        self.session.receive(event(1, phase="asr"))
        with self.assertRaises(ProtocolError):
            self.session.receive(event(2, phase="asr"))
        self.result_ready(2, "asr")
        for line in (event(3, phase="diarization"), event(3, "completed"),
                     event(3, "progress", phase="asr", stage="decoding", completed=1, total=1)):
            with self.assertRaises(ProtocolError):
                self.session.receive(line)
        with self.assertRaises(ProtocolError):
            self.session.acknowledge_result("diarization")
        self.session.acknowledge_result("asr")
        with self.assertRaises(ProtocolError):
            self.session.acknowledge_result("asr")
        self.session.receive(event(3, phase="diarization"))

    def test_engine_failure_between_phases_does_not_request_asr_again(self):
        self.session.receive(event(1, phase="asr"))
        self.result_ready(2, "asr")
        self.session.acknowledge_result("asr")
        self.session.receive(event(3, "error", phase="diarization", code="model_load"))
        self.assertEqual(self.session.phase_index, 1)
        self.assertTrue(self.session.terminal)
        with self.assertRaises(ProtocolError):
            self.session.receive(event(4, phase="diarization"))
        with self.assertRaises(ProtocolError):
            self.session.acknowledge_result("diarization")

    def test_global_error_can_terminate_before_loading_any_model(self):
        self.session.receive(event(1, "error", phase=None, code="protocol"))
        self.assertTrue(self.session.terminal)

    def test_cancel_is_a_small_json_command_not_an_implicit_checkpoint(self):
        self.session.receive(event(1, phase="asr"))
        command = self.session.cancel_command()
        self.assertTrue(command.endswith(b"\n"))
        self.assertLess(len(command), MAX_LINE_BYTES)
        self.assertEqual(json.loads(command), {"protocol_version": 1, "run_id": RUN_ID, "command": "cancel"})
        self.assertEqual(self.session.phase_index, 0)
        self.session.receive(event(2, "error", phase="asr", code="cancelled"))
        with self.assertRaises(ProtocolError):
            self.session.cancel_command()


if __name__ == "__main__":
    unittest.main()
