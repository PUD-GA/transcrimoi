"""Adaptation des runtimes natifs figés ; aucune inférence dans Python."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys
from typing import Callable

from .engine_protocol import PROTOCOL_VERSION
from .model_verification import verify_model
from .storage import read_json, sha256_file


@dataclass(frozen=True)
class Backend:
    cli: Path
    diarize: Path
    asr_model: Path
    diar_model: Path
    vad_model: Path
    provenance: dict

    @classmethod
    def verified(cls, root: Path, *, force_models: bool = False) -> Backend:
        lock_path = root / "backend.lock.json"
        lock = read_json(lock_path)
        manifest = read_json(root / "build/backend.json")
        if manifest.get("lock_sha256") != sha256_file(lock_path):
            raise ValueError("Build incompatible avec backend.lock.json ; relancer scripts/prepare_backend.py")
        if manifest.get("native_commit") != lock["native"]["commit"] or manifest.get("backend") != "cpu":
            raise ValueError("Build CPU de référence attendu")
        binaries = {}
        for name, item in manifest["binaries"].items():
            path = Path(item["path"])
            if not path.is_absolute():
                path = root / path
            if sha256_file(path) != item["sha256"]:
                raise ValueError(f"Binaire modifié : {path}")
            binaries[name] = path
        models = {}
        for role, item in lock["models"].items():
            path = root / "models" / item["file"]
            verify_model(path, size=item["size"], sha256=item["sha256"], force=force_models)
            models[role] = path
        return cls(binaries["parakeet-cli"], binaries["diarize"], models["asr"],
                   models["diarization"], models["vad"], {"lock": lock, "build": manifest})

    def asr_command(self, audio: Path, threads: int) -> list[str]:
        return [str(self.cli), "transcribe", "--model", str(self.asr_model), "--input", str(audio),
                "--decoder", "tdt", "--json", "--threads", str(threads), "--vad",
                "--vad-model", str(self.vad_model), "--vad-max-seg", "30", *self._progress_args()]

    def diarization_command(self, audio: Path) -> list[str]:
        # Le mode model = 21,12 s avec cache continu, pas de faible latence.
        # Ce CLI ne propose pas --threads ; son défaut natif est conservé.
        return [str(self.diarize), str(self.diar_model), str(audio), "--stream", "model", *self._progress_args()]

    def _progress_args(self) -> list[str]:
        # Les anciens runtimes restent utilisables, sans jauge détaillée.
        return ["--progress"] if self.provenance.get("build", {}).get("progress_protocol") == 1 else []


@dataclass(frozen=True)
class UnifiedBackend:
    """Worker expérimental sélectionné explicitement, sans repli sur les anciens CLI."""

    engine: Path
    asr_model: Path
    diar_model: Path
    vad_model: Path
    provenance: dict

    @classmethod
    def verified(cls, root: Path, engine_build: Path, *, models_dir: Path | None = None,
                 force_models: bool = False, check: Callable[[], None] | None = None) -> UnifiedBackend:
        if check is not None:
            check()
        root, engine_build = root.resolve(), engine_build.resolve()
        lock_path = root / "backend.lock.json"
        lock, manifest = read_json(lock_path), read_json(engine_build)
        if (not isinstance(manifest, dict)
                or type(manifest.get("schema_version")) is not int or manifest["schema_version"] != 1
                or manifest.get("experimental") is not True
                or type(manifest.get("protocol_version")) is not int
                or manifest["protocol_version"] != PROTOCOL_VERSION):
            raise ValueError("Manifeste du moteur unifié incompatible")
        if (manifest.get("lock_sha256") != sha256_file(lock_path)
                or manifest.get("native_commit") != lock["native"]["commit"]
                or manifest.get("ggml_commit") != lock["native"]["ggml_commit"]
                or manifest.get("cmake_options") != lock["native"]["cmake_options"]):
            raise ValueError("Build du moteur unifié incompatible avec backend.lock.json")
        binary = manifest.get("binary")
        if not isinstance(binary, dict) or not isinstance(binary.get("file"), str):
            raise ValueError("Binaire du moteur unifié absent du manifeste")
        relative = Path(binary["file"])
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            raise ValueError("Chemin du moteur unifié invalide")
        engine = (engine_build.parent / relative).resolve()
        allowed = engine_build.parent
        # BUNDLE sépare JSON (Resources) et binaires (Frameworks), avec liens
        # croisés. Autoriser seulement le manifeste embarqué et son sous-arbre
        # build, pas une exception générale pour les manifests externes.
        package = manifest.get("package", {})
        if (getattr(sys, "frozen", False) and sys.platform == "darwin"
                and isinstance(package, dict) and package.get("runtime") == "unified"
                and engine_build == (root / "build/engine-build.json").resolve()):
            allowed = (root / "build").resolve()
        if not engine.is_relative_to(allowed) or not engine.is_file():
            raise ValueError("Moteur unifié absent ou hors du dossier de build")
        digest = sha256_file(engine) if check is None else sha256_file(engine, check=check)
        if digest != binary.get("sha256"):
            raise ValueError(f"Binaire du moteur unifié modifié : {engine}")
        directory = (models_dir if models_dir is not None else root / "models").resolve()
        models = {}
        for role in ("asr", "diarization", "vad"):
            item = lock["models"][role]
            path = (directory / item["file"]).resolve()
            if not path.is_relative_to(directory):
                raise ValueError("Chemin de modèle hors du dossier configuré")
            verify_model(path, size=item["size"], sha256=item["sha256"], force=force_models,
                         **({"check": check} if check is not None else {}))
            models[role] = path
        return cls(engine, models["asr"], models["diarization"], models["vad"], {
            "runtime": "unified", "engine_protocol": PROTOCOL_VERSION,
            "lock": lock, "build": manifest,
        })

    def engine_command(self, request: Path) -> list[str]:
        return [str(self.engine), "run", "--request", str(request.resolve())]

    def request(self, audio: Path, directory: Path, *, run_id: str, job_id: str,
                phases: tuple[str, ...], threads: int) -> dict:
        if type(threads) is not int or not 1 <= threads <= 1024:
            raise ValueError("Threads ASR du moteur unifié attendus entre 1 et 1024")
        models = {}
        if "asr" in phases:
            models.update(asr=str(self.asr_model.resolve()), vad=str(self.vad_model.resolve()))
        if "diarization" in phases:
            models["diarization"] = str(self.diar_model.resolve())
        return {"protocol_version": PROTOCOL_VERSION, "run_id": run_id, "job_id": job_id,
                "audio_path": str(audio.resolve()), "work_dir": str(directory.resolve()),
                "phases": list(phases), "models": models, "threads_asr": threads,
                "ack_timeout_seconds": 30}
