"""Backend de test explicite, jamais sélectionné par l'application."""
from dataclasses import dataclass
from pathlib import Path
import sys

from tests.paths import ROOT
from transcrimoi.backend import UnifiedBackend
from transcrimoi.storage import sha256_file, write_json


@dataclass(frozen=True)
class FakeUnifiedBackend(UnifiedBackend):
    scenario: Path

    def engine_command(self, request: Path) -> list[str]:
        return [sys.executable, str(ROOT / "tests/tools/fake_unified_engine.py"),
                "--request", str(request.resolve()), "--scenario", str(self.scenario)]


def fake_unified_backend(root: Path, mode: str = "normal") -> FakeUnifiedBackend:
    scenario = root / "fake-engine-scenario.json"
    write_json(scenario, {"mode": mode})
    return FakeUnifiedBackend(Path(sys.executable), root / "fake-asr.gguf", root / "fake-diar.gguf",
        root / "fake-vad.gguf", {"test_only": True, "runtime": "unified-test",
        "worker_sha256": sha256_file(ROOT / "tests/tools/fake_unified_engine.py")}, scenario)
