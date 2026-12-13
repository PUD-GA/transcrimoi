"""Supervision du worker unifié : journaux sur disque, ACK et arrêt borné.

Aucun checkpoint ici : le callback du contrôleur doit valider et enregistrer le
résultat avant de revenir. Alors seulement un ACK peut être envoyé au moteur.
"""
from __future__ import annotations

from pathlib import Path
import os
import subprocess
import threading
import time
from typing import Callable

from .engine_protocol import EngineEventReader, EngineSession, ProtocolError
from .process import Cancelled, ProcessError, stop_tree


def _close_input(process: subprocess.Popen) -> None:
    try:
        process.stdin.close()
    except (OSError, ValueError):
        pass


def _abort(process: subprocess.Popen, session: EngineSession) -> None:
    if process.poll() is None:
        if not session.terminal:
            try:
                process.stdin.write(session.cancel_command())
                process.stdin.flush()
            except (OSError, ValueError):
                pass
        _close_input(process)
        try:
            process.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            pass
    # Même après la sortie du parent, arrêter d'éventuels enfants de son groupe.
    stop_tree(process)


def _detail(path: Path) -> str:
    try:
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 4000))
            return stream.read().decode("utf-8", errors="replace").strip()
    except OSError:
        return "Journal temporairement inaccessible"


def run_engine(args: list[str], directory: Path, *, run_id: str, phases: tuple[str, ...],
               cancel: threading.Event, event: Callable[[dict], None]) -> None:
    """Un processus pour les phases manquantes, sans repli sur d'autres moteurs.

    Les seules commandes écrites sont au plus deux ACK et une annulation, chacune
    très petite : aucune sortie d'inférence ni flot non borné ne passe dans stdin.
    """
    session = EngineSession(run_id, phases)
    if cancel.is_set():
        raise Cancelled("Traitement annulé")
    stdout, stderr = directory / "stdout.log", directory / "stderr.log"
    terminal = None
    terminal_at = None
    process = None
    with stdout.open("wb") as out, stderr.open("wb") as err, stderr.open("rb") as log:
        try:
            process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=out, stderr=err,
                                       start_new_session=os.name == "posix",
                                       creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)

            def receive(line: bytes) -> None:
                nonlocal terminal, terminal_at
                if cancel.is_set():
                    raise Cancelled("Traitement annulé")
                value = session.receive(line)
                if value["event"] in ("completed", "error"):
                    terminal = value
                    terminal_at = time.monotonic()
                    return
                event(value)
                if cancel.is_set():
                    raise Cancelled("Traitement annulé")
                if value["event"] == "result_ready":
                    # Le callback a validé le fichier ET sauvegardé son checkpoint.
                    try:
                        process.stdin.write(session.acknowledge_result(value["phase"]))
                        process.stdin.flush()
                    except (BrokenPipeError, OSError) as error:
                        raise ProcessError(f"Le moteur a fermé le canal d’acquittement. Journal : {stderr}") from error

            reader = EngineEventReader(receive)
            while True:
                if cancel.is_set():
                    raise Cancelled("Traitement annulé")
                data = log.read(65536)
                if data:
                    reader.feed(data)
                code = process.poll()
                if code is not None:
                    # Le dernier read peut précéder la dernière écriture du moteur.
                    while data := log.read(65536):
                        if cancel.is_set():
                            raise Cancelled("Traitement annulé")
                        reader.feed(data)
                    reader.finish()
                    break
                if terminal_at is not None and time.monotonic() - terminal_at > 3:
                    raise ProcessError(f"Le moteur ne s’arrête pas après son événement terminal. Journal : {stderr}")
                if not data:
                    cancel.wait(0.02)
            if cancel.is_set() or (terminal and terminal.get("code") == "cancelled" and code == 130):
                raise Cancelled("Traitement annulé")
            if code != 0 or terminal is None or terminal["event"] != "completed":
                phase = terminal.get("phase") if terminal is not None else None
                reason = terminal.get("code", "fin absente") if terminal is not None else "fin absente"
                raise ProcessError(f"Moteur unifié en échec ({phase or 'supervision'}, {reason}, code {code}). "
                                   f"Journal : {stderr}\n{_detail(stderr)}")
        except BaseException as error:
            if process is not None:
                try:
                    # Ne jamais promouvoir des événements restés en attente après l'erreur.
                    _abort(process, session)
                except Exception as cleanup:
                    error.add_note(f"Arrêt du moteur incomplet : {cleanup}")
            if isinstance(error, ProtocolError):
                raise ProcessError(f"Protocole du moteur unifié invalide : {error}. Journal : {stderr}") from error
            raise
        finally:
            if process is not None:
                _close_input(process)
