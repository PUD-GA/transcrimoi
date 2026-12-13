"""Diagnostic du launcher CLI gelé : runtime embarqué, inférence et reprise sans Qt."""
from pathlib import Path
import platform
import sys
import wave

from . import __version__
from .backend import UnifiedBackend
from .job import Job
from .runtime import default_engine_build, project_root
from .storage import write_json


def check_cli(directory: Path) -> None:
    directory = directory.resolve()
    directory.mkdir(parents=True, exist_ok=False)
    report = {"status": "running", "application": __version__, "platform": platform.platform(),
              "frozen": bool(getattr(sys, "frozen", False)), "runtime": "unified"}
    try:
        if not report["frozen"]:
            raise ValueError("Diagnostic réservé au launcher autonome")
        root = project_root()
        engine_build = default_engine_build(root)
        if engine_build is None:
            raise ValueError("Le paquet CLI doit contenir le moteur unifié")
        backend = UnifiedBackend.verified(root, engine_build)
        ffmpeg = root / "bin" / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")
        if not ffmpeg.is_file():
            raise FileNotFoundError("FFmpeg embarqué absent")
        source = directory / "silence été.wav"
        with wave.open(str(source), "wb") as audio:
            audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            audio.writeframes(b"\0\0" * 16000 * 3)
        work = directory / "work"
        events = []
        job = Job(backend, ffmpeg=ffmpeg, event=events.append)
        result = job.run(source, directory / "out.srt", work)
        if result["cues"]:
            raise ValueError("Le silence ne doit pas produire de parole")
        launches = list((work / "engine-runs").iterdir())
        if len(launches) != 1:
            raise ValueError("Un seul worker est attendu pour les deux phases")
        first = len(events)
        if job.run(source, directory / "out.vtt", work, output_format="vtt") != result:
            raise ValueError("Résultat différent à la reprise")
        if list((work / "engine-runs").iterdir()) != launches:
            raise ValueError("Le réexport a relancé le worker")
        reused = [e["phase"] for e in events[first:] if e["status"] == "reused"]
        if reused != ["audio", "asr", "diarization"]:
            raise ValueError("Reprise incomplète du paquet CLI")
        if any(name == "PySide6" or name.startswith("PySide6.") for name in sys.modules):
            raise ValueError("Qt ne doit pas être importé par le launcher CLI")
        report.update(status="completed", cues=0, qt_imported=False, native_launches=1,
                      reused=reused, progress_protocol=1)
    except BaseException as error:
        report.update(status="failed", error=str(error))
        raise
    finally:
        write_json(directory / "report.json", report)
