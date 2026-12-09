"""Protocole de progression natif, sans texte transcrit ni dépendance Qt."""
from __future__ import annotations

import json
import math
from typing import Callable

PREFIX = b"TRANSCRIMOI_PROGRESS "
MAX_LINE_BYTES = 4096
STAGES = ("loading", "vad", "encoding", "decoding", "diarization")


def parse_progress(line: bytes) -> dict | None:
    """Ignorer les journaux ordinaires et toute mesure malformée/incohérente."""
    if len(line) > MAX_LINE_BYTES or not line.startswith(PREFIX):
        return None
    try:
        value = json.loads(line[len(PREFIX):])
        if not isinstance(value, dict):
            return None
        stage = value.get("stage")
        if not isinstance(stage, str) or stage not in STAGES:
            return None
        completed, total = value.get("completed"), value.get("total")
        for number in (completed, total):
            if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(number):
                return None
        if not 0 <= completed <= total:
            return None
        if stage != "diarization" and (not isinstance(completed, int) or not isinstance(total, int)):
            return None
        if stage in ("loading", "vad") and total != 1:
            return None
        return {"stage": stage, "completed": completed, "total": total}
    except (ValueError, UnicodeError, OverflowError, RecursionError):
        return None


class ProgressReader:
    """Assembler des lignes fragmentées avec une mémoire bornée.

    Une ligne trop longue est ignorée jusqu’au prochain saut de ligne. Elle reste
    néanmoins intégralement présente dans le fichier de journal natif.
    """

    def __init__(self, callback: Callable[[dict], None]):
        self.callback = callback
        self.pending = b""
        self.discarding = False

    def feed(self, data: bytes) -> None:
        pieces = data.split(b"\n")
        for index, piece in enumerate(pieces):
            complete = index < len(pieces) - 1
            if not self.discarding:
                if len(self.pending) + len(piece) > MAX_LINE_BYTES:
                    self.pending = b""
                    self.discarding = True
                else:
                    self.pending += piece
            if complete:
                if not self.discarding:
                    event = parse_progress(self.pending)
                    if event is not None:
                        self.callback(event)
                self.pending = b""
                self.discarding = False
