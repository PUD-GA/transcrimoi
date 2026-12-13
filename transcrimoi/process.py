"""Sous-processus sans shell, sorties sur disque, annulation de l'arbre."""
from __future__ import annotations

import os
from pathlib import Path
import signal
import subprocess
import threading
import time
from typing import Callable, TypeVar

from .progress import ProgressReader


class Cancelled(RuntimeError):
    pass


class ProcessError(RuntimeError):
    pass


def stop_tree(process: subprocess.Popen) -> None:
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            pass
        # Un enfant peut survivre au processus parent ; tuer le groupe aussi.
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    else:
        try:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
                           creationflags=subprocess.CREATE_NO_WINDOW, timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            pass
        if process.poll() is None:
            process.kill()
    process.wait()


_T = TypeVar("_T")


def _retry_file_operation(operation: Callable[[], _T],
                          cancel: threading.Event | None = None) -> _T:
    """Tolérer brièvement les violations de partage Windows, pas les autres erreurs."""
    for attempt in range(21):
        if cancel is not None and cancel.is_set():
            raise Cancelled("Traitement annulé")
        try:
            return operation()
        except OSError as error:
            if getattr(error, "winerror", None) not in (32, 33) or attempt == 20:
                raise
        if cancel is not None:
            if cancel.wait(0.1):
                raise Cancelled("Traitement annulé")
        else:
            time.sleep(0.1)


def run_process(args: list[str], stdout: Path, stderr: Path, cancel: threading.Event | None = None,
                *, progress: Callable[[dict], None] | None = None) -> None:
    stdout.parent.mkdir(parents=True, exist_ok=True)
    stderr.parent.mkdir(parents=True, exist_ok=True)
    partial = stdout.with_name(stdout.name + ".part")
    process = None
    try:
        if cancel is not None and cancel.is_set():
            raise Cancelled("Traitement annulé")
        with _retry_file_operation(lambda: partial.open("wb"), cancel) as out, \
                stderr.open("wb") as err, stderr.open("rb") as log:
            process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                       start_new_session=os.name == "posix",
                                       creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            reader = ProgressReader(progress) if progress is not None else None
            while True:
                if cancel is not None and cancel.is_set():
                    raise Cancelled("Traitement annulé")
                try:
                    code = process.wait(timeout=0.1)
                except subprocess.TimeoutExpired:
                    code = None
                if reader is not None:
                    # Lire le journal sur disque, jamais un pipe pouvant bloquer
                    # le moteur. Travail borné par tour pour rester annulable.
                    while True:
                        if cancel is not None and cancel.is_set():
                            raise Cancelled("Traitement annulé")
                        block = log.read(64 * 1024)
                        if not block:
                            break
                        reader.feed(block)
                        if code is None:
                            break
                    if code is not None:
                        reader.feed(b"\n")  # dernière ligne, même sans saut final
                if code is not None:
                    break
        if code != 0:
            # Lire seulement la fin du journal, même sur un très long traitement.
            with stderr.open("rb") as stream:
                stream.seek(max(0, stderr.stat().st_size - 4000))
                detail = stream.read().decode("utf-8", errors="replace").strip()
            raise ProcessError(f"{Path(args[0]).name} a échoué (code {code}). Journal : {stderr}\n{detail}")
        _retry_file_operation(lambda: os.replace(partial, stdout), cancel)
    except BaseException:
        if process is not None:
            stop_tree(process)
        raise
    finally:
        try:
            _retry_file_operation(lambda: partial.unlink(missing_ok=True))
        except OSError as error:
            # Un fichier encore verrouillé peut rester en .part. Ne pas masquer
            # l'erreur du moteur (ou l'annulation) par celle du nettoyage.
            # Seule une sortie publiée avec succès est réutilisable par le job.
            if getattr(error, "winerror", None) not in (32, 33):
                raise
