"""Client de processus pour essais de l'API, sans Qt ni modèle imposé."""
import json
from pathlib import Path
import queue
import subprocess
import tempfile
import threading
import time

from tests.paths import ROOT
from transcrimoi.api_protocol import MAX_EVENT_BYTES


def run_api(prefix: list[str], request_path: Path, *, on_event=None, timeout: float = 20) -> dict:
    lines = queue.Queue()
    events = []
    with tempfile.TemporaryFile() as err:
        process = subprocess.Popen([*prefix, "api", "--protocol-version", "1", "run", "--request", str(request_path)],
                                   cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err)
        def read():
            while line := process.stdout.readline(MAX_EVENT_BYTES + 1):
                lines.put(line)
            lines.put(None)
        thread = threading.Thread(target=read, daemon=True)
        thread.start()
        deadline = time.monotonic() + timeout
        try:
            while True:
                try:
                    line = lines.get(timeout=max(0.01, deadline - time.monotonic()))
                except queue.Empty as error:
                    raise TimeoutError("API de test sans réponse") from error
                if line is None:
                    break
                if len(line) > MAX_EVENT_BYTES or not line.endswith(b"\n"):
                    raise ValueError("Ligne API tronquée ou trop longue")
                value = json.loads(line.decode("utf-8"))
                events.append(value)
                if on_event is not None:
                    on_event(value, process)
            code = process.wait(timeout=5)
            err.seek(0)
            return {"code": code, "events": events, "stderr": err.read().decode("utf-8", errors="replace")}
        finally:
            if process.poll() is None:
                if not process.stdin.closed:
                    process.stdin.close()  # Déconnexion : annulation portable, puis délai de nettoyage.
                try:
                    process.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)
            if not process.stdin.closed:
                process.stdin.close()
            thread.join(timeout=2)
            process.stdout.close()
