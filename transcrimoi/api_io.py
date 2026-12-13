"""Canaux de l'API : sorties bornées et contrôle stdin sans Qt ni boucle bloquante."""
from __future__ import annotations

import os
import queue
import select
import sys
import threading
from typing import IO

from .api_protocol import API_VERSION, MAX_CONTROL_BYTES, MAX_EVENT_BYTES, ApiError, parse_control


class ApiOutput:
    """NDJSON immédiatement écrit, queue bornée ; un hôte doit drainer stdout.

    Le writer utilise un fd brut, pas un BufferedWriter : si le client refuse de
    lire, une écriture OS peut rester bloquée, mais ni le calcul ni la fermeture
    du processus ne doivent attendre indéfiniment son thread daemon.
    """

    def __init__(self, cancel: threading.Event, stream: IO | None = None):
        self.cancel = cancel
        self.run_id = None
        self.seq = 0
        self.terminal = False
        self.failure: ApiError | None = None
        self.messages = queue.Queue(maxsize=64)
        self.closing = threading.Event()
        self.abandon = threading.Event()
        self.stream = sys.stdout if stream is None else stream
        if self.stream is None:
            raise ApiError("output_unavailable", "Cette entrée ne dispose pas de stdout ; utiliser la CLI", 3)
        try:
            source_fd = self.stream.fileno()
        except (AttributeError, OSError, ValueError):
            self.fd = None  # StringIO/BytesIO : injection non bloquante pour les tests.
        else:
            try:
                self.fd = os.dup(source_fd)
            except OSError as error:
                raise ApiError("output_unavailable", "Impossible de dupliquer stdout", 3) from error
        if self.fd is not None and os.name == "nt":
            import msvcrt
            try:
                msvcrt.setmode(self.fd, os.O_BINARY)
            except OSError:
                os.close(self.fd)
                raise
        self.thread = threading.Thread(target=self._write_loop, name="transcrimoi-api-output", daemon=True)
        try:
            self.thread.start()
        except RuntimeError as error:
            if self.fd is not None:
                os.close(self.fd)
            raise ApiError("output_unavailable", "Impossible de démarrer la sortie API", 3) from error

    def _fail(self, message: str) -> None:
        if self.failure is None:
            self.failure = ApiError("output_unavailable", message, 3)
        self.cancel.set()

    def emit(self, kind: str, **fields) -> None:
        import json
        if self.failure is not None:
            raise self.failure
        if self.terminal or self.closing.is_set():
            raise ApiError("internal_error", "Événement après fermeture de l’API", 1)
        if self.seq >= 2 ** 53 - 1:
            raise ApiError("internal_error", "Séquence d’événements épuisée", 1)
        value = {"protocol_version": API_VERSION, "run_id": self.run_id,
                 "seq": self.seq + 1, "event": kind, **fields}
        try:
            data = (json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode("utf-8")
        except (ValueError, UnicodeError) as error:
            raise ApiError("internal_error", "Événement non sérialisable", 1) from error
        if len(data) > MAX_EVENT_BYTES:
            raise ApiError("internal_error", "Événement supérieur à 64 Kio", 1)
        try:
            self.messages.put_nowait(data)
        except queue.Full as error:
            self._fail("Le client ne lit pas assez vite les événements stdout")
            raise self.failure from error
        self.seq += 1
        self.terminal = kind in ("capabilities", "completed", "cancelled", "error")

    def _write_loop(self) -> None:
        try:
            while not self.abandon.is_set():
                try:
                    data = self.messages.get(timeout=0.05)
                except queue.Empty:
                    if self.closing.is_set():
                        return
                    continue
                if self.fd is not None:
                    remaining = memoryview(data)
                    while remaining:
                        written = os.write(self.fd, remaining)
                        if written <= 0:
                            raise OSError("Écriture stdout interrompue")
                        remaining = remaining[written:]
                else:
                    try:
                        self.stream.write(data)
                    except TypeError:
                        self.stream.write(data.decode("utf-8"))
                    self.stream.flush()
        except Exception as error:
            self._fail(f"Canal stdout fermé ou inaccessible : {error}")
        finally:
            if self.fd is not None:
                os.close(self.fd)

    def finish(self) -> bool:
        self.closing.set()
        self.thread.join(timeout=1)
        if self.thread.is_alive():
            self.abandon.set()
            self._fail("Le client ne draine plus stdout ; arrêt sans attendre la sortie")
        return self.failure is None


class ApiControl:
    """Contrôle portable par pipe ; EOF signifie disparition/déconnexion de l'hôte."""

    def __init__(self, run_id: str, cancel: threading.Event, fd: int):
        self.run_id, self.cancel = run_id, cancel
        self.fd = os.dup(fd)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.setmode(self.fd, os.O_BINARY)
            except OSError:
                os.close(self.fd)
                raise
        self.started = False
        self.stopping = threading.Event()
        self.failure: ApiError | None = None
        self.reason: str | None = None
        self.pending = b""
        self.thread = threading.Thread(target=self._read_loop, name="transcrimoi-api-control", daemon=True)

    def request_cancel(self, reason: str) -> None:
        if self.reason is None:
            self.reason = reason
        self.cancel.set()

    def _read_chunk(self) -> bytes | None:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes
            import msvcrt
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            peek = kernel.PeekNamedPipe
            peek.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
                             wintypes.LPDWORD, wintypes.LPDWORD, wintypes.LPDWORD]
            peek.restype = wintypes.BOOL
            available = wintypes.DWORD()
            handle = msvcrt.get_osfhandle(self.fd)
            if not peek(handle, None, 0, None, ctypes.byref(available), None):
                error = ctypes.get_last_error()
                if error in (109, 232, 233):  # BROKEN_PIPE / NO_DATA / PIPE_NOT_CONNECTED
                    return b""
                raise ApiError("control_unavailable", f"stdin doit être un pipe lisible (Windows {error})", 3)
            if not available.value:
                self.stopping.wait(0.02)
                return None
            return os.read(self.fd, min(1024, available.value))
        readable, _, _ = select.select([self.fd], [], [], 0.05)
        return os.read(self.fd, 1024) if readable else None

    def _read_loop(self) -> None:
        try:
            while not self.stopping.is_set():
                data = self._read_chunk()
                if data is None:
                    continue
                if not data:
                    if self.pending:
                        raise ApiError("invalid_control", "Commande de contrôle tronquée à la fermeture de stdin")
                    if not self.stopping.is_set():
                        self.request_cancel("parent_closed")
                    return
                for byte in data:
                    self.pending += bytes((byte,))
                    if len(self.pending) > MAX_CONTROL_BYTES:
                        raise ApiError("invalid_control", "Commande de contrôle supérieure à 4096 octets")
                    if byte == 10:
                        parse_control(self.pending, self.run_id)
                        self.pending = b""
                        self.request_cancel("requested")
                        return
        except ApiError as error:
            self.failure = error
            self.cancel.set()
        except (OSError, ValueError) as error:
            if not self.stopping.is_set():
                self.failure = ApiError("control_unavailable", f"Canal de contrôle inaccessible : {error}", 3)
                self.cancel.set()
        finally:
            os.close(self.fd)

    def start(self) -> None:
        try:
            self.thread.start()
            self.started = True
        except RuntimeError as error:
            os.close(self.fd)
            raise ApiError("control_unavailable", "Impossible de démarrer le contrôle API", 3) from error

    def finish(self) -> None:
        self.stopping.set()
        if not self.started:
            return
        self.thread.join(timeout=1)
        if self.thread.is_alive():
            raise ApiError("control_unavailable", "Le lecteur de contrôle ne s’arrête pas", 3)
