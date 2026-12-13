"""Contrat du moteur unifié expérimental, sélectionné explicitement sur la branche.

Les sorties de calcul restent sur disque. Un acquittement ne doit être produit
qu'après validation et enregistrement du checkpoint par le contrôleur.
"""
from __future__ import annotations

import json
import re
from typing import Callable

from .progress import PREFIX as PROGRESS_PREFIX, parse_progress

PROTOCOL_VERSION = 1
PREFIX = b"TRANSCRIMOI_ENGINE "
MAX_LINE_BYTES = 4096
PHASES = (("asr",), ("diarization",), ("asr", "diarization"))
ARTIFACTS = {"asr": "asr.json", "diarization": "diarization.json"}
ERROR_CODES = {"model_load", "inference", "output_io", "protocol", "cancelled"}
BASE_FIELDS = {"protocol_version", "run_id", "seq", "event"}
EVENT_FIELDS = {
    "phase_started": {"phase"},
    "progress": {"phase", "stage", "completed", "total"},
    "result_ready": {"phase", "artifact", "bytes"},
    "completed": set(),
    "error": {"phase", "code"},
}


class ProtocolError(ValueError):
    pass


def _run_id(value: object) -> None:
    if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{32}", value) is None:
        raise ProtocolError("Identifiant d’exécution invalide")


def _integer(value: object, minimum: int = 1) -> bool:
    return type(value) is int and minimum <= value <= 2 ** 53 - 1


def _unique_object(pairs: list[tuple]) -> dict:
    value = {}
    for key, item in pairs:
        if key in value:
            raise ProtocolError("Champ JSON dupliqué")
        value[key] = item
    return value


def _invalid_constant(value: str) -> None:
    raise ProtocolError("Constante JSON non finie interdite")


def parse_event(line: bytes) -> dict | None:
    """Ignorer un log ordinaire ; refuser un message de contrôle malformé."""
    if not line.startswith(PREFIX):
        return None
    if len(line) > MAX_LINE_BYTES:
        raise ProtocolError("Événement moteur trop long")
    try:
        value = json.loads(line[len(PREFIX):].decode("utf-8"), object_pairs_hook=_unique_object,
                           parse_constant=_invalid_constant)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise ProtocolError("Événement moteur JSON invalide") from error
    if not isinstance(value, dict):
        raise ProtocolError("Objet événement moteur attendu")
    kind = value.get("event")
    if not isinstance(kind, str) or kind not in EVENT_FIELDS:
        raise ProtocolError("Type d’événement moteur inconnu")
    if value.keys() != BASE_FIELDS | EVENT_FIELDS[kind]:
        raise ProtocolError("Champs d’événement moteur invalides")
    if type(value["protocol_version"]) is not int or value["protocol_version"] != PROTOCOL_VERSION:
        raise ProtocolError("Version du protocole moteur incompatible")
    _run_id(value["run_id"])
    if not _integer(value["seq"]):
        raise ProtocolError("Numéro de séquence invalide")
    if kind == "error":
        if value["phase"] not in (None, "asr", "diarization"):
            raise ProtocolError("Phase d’erreur invalide")
        if not isinstance(value["code"], str) or value["code"] not in ERROR_CODES:
            raise ProtocolError("Code d’erreur moteur invalide")
    elif kind != "completed":
        phase = value["phase"]
        if not isinstance(phase, str) or phase not in ARTIFACTS:
            raise ProtocolError("Phase moteur invalide")
        if kind == "progress":
            measure = {key: value[key] for key in ("stage", "completed", "total")}
            parsed = parse_progress(PROGRESS_PREFIX + json.dumps(measure).encode("utf-8"))
            stages = ("loading", "vad", "encoding", "decoding") if phase == "asr" else ("loading", "diarization")
            if parsed is None or parsed["stage"] not in stages:
                raise ProtocolError("Mesure de progression moteur invalide")
        elif kind == "result_ready":
            if value["artifact"] != ARTIFACTS[phase] or not _integer(value["bytes"]):
                raise ProtocolError("Artefact moteur invalide")
    return value


class EngineEventReader:
    """Assembler des lignes bornées ; un contrôle tronqué n’est jamais accepté."""

    def __init__(self, callback: Callable[[bytes], None]):
        self.callback = callback
        self.pending = b""
        self.discarding = False

    def feed(self, data: bytes) -> None:
        pieces = data.split(b"\n")
        for index, piece in enumerate(pieces):
            complete = index < len(pieces) - 1
            if not self.discarding:
                if len(self.pending) + len(piece) > MAX_LINE_BYTES:
                    prefix = (self.pending + piece[:len(PREFIX)])[:len(PREFIX)]
                    if prefix == PREFIX:
                        raise ProtocolError("Événement moteur trop long")
                    self.pending = b""
                    self.discarding = True
                else:
                    self.pending += piece
            if complete:
                if not self.discarding and self.pending.startswith(PREFIX):
                    self.callback(self.pending + b"\n")
                self.pending = b""
                self.discarding = False

    def finish(self) -> None:
        if self.pending.startswith(PREFIX):
            raise ProtocolError("Événement moteur tronqué à la fin du journal")
        self.pending = b""
        self.discarding = False


class EngineSession:
    """Vérifier l’ordre des événements d’une exécution, sans I/O ni import Qt."""

    def __init__(self, run_id: str, phases: tuple[str, ...]):
        _run_id(run_id)
        if phases not in PHASES:
            raise ProtocolError("Sélection de phases invalide")
        self.run_id = run_id
        self.phases = phases
        self.next_seq = 1
        self.phase_index = 0
        self.active = False
        self.pending_result_seq: int | None = None
        self.terminal = False

    def receive(self, line: bytes) -> dict | None:
        value = parse_event(line)
        if value is None:
            return None
        if self.terminal:
            raise ProtocolError("Événement reçu après la fin du moteur")
        if value["run_id"] != self.run_id or value["seq"] != self.next_seq:
            raise ProtocolError("Événement d’une autre exécution, dupliqué ou hors séquence")
        kind = value["event"]
        expected = self.phases[self.phase_index] if self.phase_index < len(self.phases) else None
        if kind == "error":
            if value["phase"] is not None and value["phase"] != expected:
                raise ProtocolError("Erreur d’une autre phase")
            self.terminal = True
        elif kind == "completed":
            if expected is not None or self.active:
                raise ProtocolError("Fin du moteur avant validation de toutes les phases")
            self.terminal = True
        else:
            if value["phase"] != expected or self.pending_result_seq is not None:
                raise ProtocolError("Phase inattendue ou résultat non acquitté")
            if kind == "phase_started":
                if self.active:
                    raise ProtocolError("Phase déjà démarrée")
                self.active = True
            elif not self.active:
                raise ProtocolError("Phase non démarrée")
            elif kind == "result_ready":
                self.pending_result_seq = value["seq"]
        self.next_seq += 1
        return value

    def acknowledge_result(self, phase: str) -> bytes:
        """À appeler seulement après validation du résultat ET sauvegarde du checkpoint."""
        if self.terminal or self.pending_result_seq is None or phase != self.phases[self.phase_index]:
            raise ProtocolError("Aucun résultat de cette phase à acquitter")
        command = self._command("ack_result", phase=phase, result_seq=self.pending_result_seq)
        self.pending_result_seq = None
        self.active = False
        self.phase_index += 1
        return command

    def cancel_command(self) -> bytes:
        if self.terminal:
            raise ProtocolError("Le moteur est déjà terminé")
        return self._command("cancel")

    def _command(self, command: str, **fields) -> bytes:
        value = {"protocol_version": PROTOCOL_VERSION, "run_id": self.run_id,
                 "command": command, **fields}
        return (json.dumps(value, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
