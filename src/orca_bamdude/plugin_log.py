"""The plugin's own log: what it decided and why, one line per event, in its storage folder.

OrcaSlicer's own log says only that a send failed (``send_job: failed, result = -1``), and the reason was in a
notification gone a few seconds later. This file keeps it: OrcaSlicer's version and whether sending is allowed, every
notification, every send's outcome with its code, a read channel's failure, halt and recovery, a refused connect and
a send that broke.

Never written: a server address, an API key, an access code, a proxy header, a request or answer body, an exception's
message (a transport error's names the address, an OS error's the path). Callers pass codes, file and printer names,
HTTP statuses, exception class names and OS error numbers only (``error_fields``).

The file is ``logs/orca-bamdude.log`` in the plugin's storage -- OrcaSlicer's data folder, written without a prompt --
UTF-8, rotated at ``MAX_BYTES`` with ``BACKUPS`` older files (``.1``, ``.2``). Lines written before the storage folder
is known wait in a bounded buffer. A write that fails is dropped: the log never stops the plugin.
"""

from __future__ import annotations

import collections
import datetime
import json
import os
import threading
import traceback
from collections.abc import Callable

from .locking import replace

FOLDER = "logs"
FILE = "orca-bamdude.log"
MAX_BYTES = 512 * 1024
BACKUPS = 2
PENDING = 200
_PLAIN = frozenset("._-:+@")


def _value(value) -> str:
    text = str(value)
    if text and all(c.isalnum() or c in _PLAIN for c in text):
        return text
    return json.dumps(text, ensure_ascii=False)


def error_fields(exc: BaseException) -> dict:
    """What a log may say about an exception: its class, an HTTP status and stable code or a transport failure's
    stable kind, an operating system error's numbers, and where it was raised -- never its message, which for an
    OS error names the path."""
    fields: dict = {"error": type(exc).__name__}
    status, code, kind = getattr(exc, "status", None), getattr(exc, "code", None), getattr(exc, "kind", None)
    if isinstance(status, int) and not isinstance(status, bool):
        fields["status"] = status
    if isinstance(code, str) and code:
        fields["code"] = code
    if isinstance(kind, str) and kind:
        fields["kind"] = kind
    if isinstance(exc, OSError):
        for name in ("errno", "winerror"):  # winerror only on Windows, and only when the system set it
            number = getattr(exc, name, None)
            if isinstance(number, int) and not isinstance(number, bool):
                fields[name] = number
    frames = traceback.extract_tb(exc.__traceback__)
    if frames:
        fields["at"] = f"{os.path.basename(frames[-1].filename)}:{frames[-1].lineno}"
    return fields


class PluginLog:
    def __init__(self, storage: Callable[[], str | None], clock: Callable[[], datetime.datetime] | None = None):
        self._storage = storage
        self._clock = clock or (lambda: datetime.datetime.now().astimezone())
        self._lock = threading.Lock()
        self._pending: collections.deque[str] = collections.deque(maxlen=PENDING)

    def path(self) -> str | None:
        storage = self._storage()
        return os.path.join(storage, FOLDER, FILE) if storage else None

    def write(self, event: str, **fields) -> None:
        stamp = self._clock().isoformat(timespec="milliseconds")
        parts = [stamp, event, *(f"{k}={_value(v)}" for k, v in fields.items() if v is not None)]
        line = " ".join(parts).replace("\r", " ").replace("\n", " ") + "\n"
        with self._lock:
            self._pending.append(line)
            path = self.path()
            if path is None:
                return
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                self._rotate(path)
                with open(path, "a", encoding="utf-8", newline="\n") as handle:
                    handle.write("".join(self._pending))
                self._pending.clear()
            except OSError:
                pass  # kept in the bounded buffer for the next write

    def failure(self, event: str, exc: BaseException, **fields) -> None:
        self.write(event, **fields, **error_fields(exc))

    @staticmethod
    def _rotate(path: str) -> None:
        try:
            if os.path.getsize(path) < MAX_BYTES:
                return
        except FileNotFoundError:
            return
        for index in range(BACKUPS, 0, -1):
            source = path if index == 1 else f"{path}.{index - 1}"
            if os.path.exists(source):
                replace(source, f"{path}.{index}")
