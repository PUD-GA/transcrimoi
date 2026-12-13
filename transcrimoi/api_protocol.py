"""API externe v1 : requête et contrôle pour applications hôtes, sans Qt.

Cette version est indépendante du protocole privé du worker et du schéma des
résultats. Les messages ne contiennent jamais de transcription dans la progression.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re

from .exports import DEFAULT_FORMAT, FORMATS

API_VERSION = 1
MAX_REQUEST_BYTES = 65536
MAX_EVENT_BYTES = 65536
MAX_CONTROL_BYTES = 4096
PHASES = ("backend_verification", "verification", "audio", "asr", "diarization", "assignment", "export")
REQUIRED_FIELDS = ("protocol_version", "run_id", "source", "output", "work_dir", "project_root", "engine_build")
OPTIONAL_FIELDS = ("models_dir", "ffmpeg", "format", "threads")


class ApiError(Exception):
    def __init__(self, code: str, message: str, exit_code: int = 2):
        super().__init__(message)
        self.code, self.exit_code = code, exit_code


def _pairs(pairs: list[tuple]) -> dict:
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("Champ JSON dupliqué")
        value[key] = item
    return value


def _constant(value: str):
    raise ValueError("Nombre JSON non fini interdit")


def json_object(data: bytes, *, code: str) -> dict:
    try:
        value = json.loads(data.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_constant)
        if not isinstance(value, dict):
            raise ValueError("Objet JSON attendu")
        return value
    except (ValueError, UnicodeError, RecursionError) as error:
        raise ApiError(code, f"JSON invalide : {error}") from error


def valid_run_id(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{32}", value) is not None


def absolute_path(value: object, field: str) -> Path:
    if not isinstance(value, str) or not value or "\0" in value:
        raise ApiError("invalid_request", f"Chemin invalide : {field}")
    try:
        value.encode("utf-8")
        path = Path(value)
        if not path.is_absolute():
            raise ValueError("chemin absolu requis")
        path = path.resolve()
        str(path).encode("utf-8")
        return path
    except (ValueError, OSError, UnicodeError, RuntimeError) as error:
        raise ApiError("invalid_request", f"Chemin absolu UTF-8 invalide : {field}") from error


@dataclass(frozen=True)
class ApiRequest:
    run_id: str
    source: Path
    output: Path
    work_dir: Path
    project_root: Path
    engine_build: Path
    models_dir: Path | None = None
    ffmpeg: Path | None = None
    format: str = DEFAULT_FORMAT
    threads: int = 4


def parse_request(data: bytes) -> ApiRequest:
    if len(data) > MAX_REQUEST_BYTES:
        raise ApiError("invalid_request", "Requête supérieure à 64 Kio")
    value = json_object(data, code="invalid_request")
    required, optional = set(REQUIRED_FIELDS), set(OPTIONAL_FIELDS)
    if not required <= value.keys() or value.keys() - required - optional:
        raise ApiError("invalid_request", "Champs de requête absents ou inconnus")
    if type(value["protocol_version"]) is not int or value["protocol_version"] != API_VERSION:
        raise ApiError("unsupported_protocol", "Version de requête incompatible ; version acceptée : 1")
    if not valid_run_id(value["run_id"]):
        raise ApiError("invalid_request", "run_id doit contenir 32 caractères hexadécimaux minuscules")
    threads = value.get("threads", 4)
    if type(threads) is not int or not 1 <= threads <= 1024:
        raise ApiError("invalid_request", "threads doit être un entier de 1 à 1024")
    format_id = value.get("format", DEFAULT_FORMAT)
    if not isinstance(format_id, str) or format_id not in {item.id for item in FORMATS}:
        raise ApiError("invalid_request", "Format d’export inconnu")
    paths = {field: absolute_path(value[field], field) for field in
             ("source", "output", "work_dir", "project_root", "engine_build")}
    for field in ("models_dir", "ffmpeg"):
        if field in value:
            paths[field] = absolute_path(value[field], field)
    if paths["source"].is_relative_to(paths["work_dir"]) or paths["output"].is_relative_to(paths["work_dir"]):
        raise ApiError("invalid_request", "Média et export doivent être hors du dossier de travail")
    return ApiRequest(value["run_id"], **paths, format=format_id, threads=threads)


def load_request(path: Path) -> ApiRequest:
    if not path.is_absolute() or not path.is_file():
        raise ApiError("invalid_request", "Fichier de requête régulier et chemin absolu requis")
    try:
        with path.open("rb") as stream:
            return parse_request(stream.read(MAX_REQUEST_BYTES + 1))
    except OSError as error:
        raise ApiError("invalid_request", f"Lecture de la requête impossible : {error}") from error


def parse_control(data: bytes, run_id: str) -> None:
    if len(data) > MAX_CONTROL_BYTES or not data.endswith(b"\n"):
        raise ApiError("invalid_control", "Commande de contrôle tronquée ou supérieure à 4096 octets")
    value = json_object(data, code="invalid_control")
    if (value.keys() != {"protocol_version", "run_id", "command"}
            or type(value.get("protocol_version")) is not int or value["protocol_version"] != API_VERSION
            or value.get("run_id") != run_id or value.get("command") != "cancel"):
        raise ApiError("invalid_control", "Commande, version ou run_id de contrôle incompatible")
