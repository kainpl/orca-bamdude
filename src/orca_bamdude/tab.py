"""The tab's own logic (spec r2 §8), outside OrcaSlicer's API.

- :class:`LiveMonitoring` -- "Live monitoring" (§8.2): on until the person switches it off, and kept across starts
  in the plugin's own storage (owner 2026-12-05, replacing RF-12's ten-minute lease, which switched itself off and
  never outlived a restart); a minimised window pauses the tab's demand.
- :func:`check_connection` -- the stepwise check (§8.1): permission, reach, protocol, key, printers, features, each
  refusal with its own answer, nothing uploaded or queued. What the Device tab's buttons lack is said apart
  (``controls_missing``): they are optional, and a BamDude without their commands is not a key without a right.
- :func:`fleet_rows` / :func:`history_rows` -- what the page is told, field by field: never a key, a hash, a body
  or an address.
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Callable

from . import recovery
from .api import ConnectorClient, IncompatibleServer
from .control import CONTROL, DEVICE_TAB
from .journal import Journal, foreign_records
from .transport import HttpError, Transport, TransportError

LIVE_FILE = "live_monitoring.json"  # in the plugin's storage, inside OrcaSlicer's own data folder
FEATURES = ("monitor", "library_upload", "submissions", "camera_stream")


class LiveMonitoring:
    def __init__(self, storage: Callable[[], str | None]):
        self._storage = storage  # known only once on_load has handed the storage over
        self._lock = threading.RLock()  # the page's UI thread and the fleet's loop both ask
        self._on = False
        self._hidden = False
        self._read = False

    def _path(self) -> str | None:
        folder = self._storage()
        return os.path.join(folder, LIVE_FILE) if folder else None

    def _load(self) -> None:
        """Under the lock: the saved switch, read once the storage is known; anything unreadable is off."""
        if self._read:
            return
        path = self._path()
        if path is None:
            return
        self._read = True
        try:
            with open(path, encoding="utf-8") as handle:
                saved = json.load(handle)
        except (OSError, ValueError):
            return
        self._on = isinstance(saved, dict) and saved.get("on") is True

    @property
    def on(self) -> bool:
        with self._lock:
            self._load()
            return self._on

    def switch(self, on: bool) -> bool:
        """The person's switch, kept for the next start. ``False`` when it could not be saved: it still holds now."""
        with self._lock:
            self._load()
            self._on = bool(on)
            path = self._path()
            if path is None:
                self._read = True  # nothing older to read over what the person just chose
                return False
            temp = path + ".tmp"
            try:
                with open(temp, "w", encoding="utf-8") as handle:
                    json.dump({"on": self._on}, handle)
                os.replace(temp, path)
            except OSError:
                return False
            return True

    def visibility(self, *, hidden: bool) -> None:
        with self._lock:
            self._hidden = bool(hidden)

    def wanted(self) -> bool:
        """Whether the tab's demand for the fleet is on now."""
        with self._lock:
            self._load()
            return self._on and not self._hidden


def _step(name: str, ok: bool, code: str | None = None, **extra) -> dict:
    return {"step": name, "ok": ok, "code": code, **extra}


def check_connection(connection, *, blocked: str | None, timeout: float = 10.0) -> list[dict]:
    """The stepwise check of the current connection (no upload, no queue). Runs on a plugin thread."""
    if blocked is not None or connection is None:
        return [_step("permission", False, blocked or "missing")]
    steps = [_step("permission", True)]
    client = ConnectorClient(Transport(connection, timeout=timeout))
    try:
        try:
            capabilities = client.capabilities()
        except TransportError as exc:
            return [*steps, _step("reach", False, "html_answer" if exc.kind == "protocol" else exc.kind)]
        except HttpError as exc:
            if exc.status in (401, 403):
                return [
                    *steps,
                    _step("reach", True),
                    _step("key", False, "unauthorized" if exc.status == 401 else "forbidden"),
                ]
            return [*steps, _step("reach", False, exc.code or f"http_{exc.status}")]
        except IncompatibleServer as exc:
            return [*steps, _step("reach", True), _step("protocol", False, str(exc))]
        steps.append(_step("reach", True))
        if not capabilities.enabled:
            return [*steps, _step("protocol", False, "connector_disabled")]
        steps += [_step("protocol", True, server_version=capabilities.server_version), _step("key", True)]
        try:
            printers = client.printers()
        except (HttpError, TransportError) as exc:
            code = exc.code if isinstance(exc, HttpError) else exc.kind
            return [*steps, _step("printers", False, code)]
        known = sum(1 for p in printers if isinstance(p, dict) and p.get("model_code"))
        steps.append(_step("printers", True, count=len(printers), known=known))
        missing = [name for name in FEATURES if not capabilities.allows(name)]
        controls = None  # a BamDude without the printer commands for slicers names none of them (0.7.5)
        if CONTROL in capabilities.features:
            controls = [name for name in DEVICE_TAB if not capabilities.allows(name)]
        auto_target = capabilities.allows("auto_target")
        steps.append(_step("features", True, missing=missing, controls_missing=controls, auto_target=auto_target))
        return steps
    finally:
        client.close()


def fleet_rows(printers: list, statuses: dict) -> list[dict]:
    """The fleet as the tab shows it: names, models and state, nothing else."""
    rows = []
    for printer in printers:
        if not isinstance(printer, dict) or not isinstance(printer.get("id"), int):
            continue
        status = statuses.get(printer["id"]) if isinstance(statuses, dict) else None
        status = status if isinstance(status, dict) else {}
        if status.get("connected") is not True:
            # BamDude keeps the last state of a printer it lost (H4 review R3): not current, so not shown as such.
            status = {"connected": False}
        rows.append(
            {
                "id": printer["id"],
                "name": str(printer.get("name") or ""),
                "model": printer.get("model_code") or None,
                "state": status.get("state") if isinstance(status.get("state"), str) else None,
                "progress": status.get("progress") if isinstance(status.get("progress"), (int, float)) else None,
                "remaining": status.get("remaining_time") if isinstance(status.get("remaining_time"), int) else None,
                "connected": status.get("connected") is True,
            }
        )
    return rows


def _latest_milestone(record) -> str | None:
    """The last milestone said for the operation (§9.4: every notification has its line in the history)."""
    seen = record.milestones.get("latest:*")  # tracking.LATEST: noted with the milestone itself
    return seen[-1] if isinstance(seen, list) and seen else None


def _row(record, journal: Journal, foreign: bool) -> dict:
    target = record.target if isinstance(record.target, dict) else {}
    return {
        "operation_id": record.operation_id,
        "file": record.filename,
        "created": record.created_at,
        "phase": record.phase,
        "error": record.error,
        "plates": list(record.plates),
        "target": target.get("kind"),
        "origin": record.origin,
        "foreign": foreign,
        "milestone": _latest_milestone(record),
        "actions": [] if foreign else list(recovery.actions_for(record, journal)),
    }


WRITERS = ("resume", "send_as_new")  # spec r2 §10: writer functions, for the verified OrcaSlicer only


def history_rows(journal: Journal, root: str, limit: int = 100, *, writable: bool = True) -> list[dict]:
    """This namespace's records and every other namespace's (shown as unknown, never sent again), newest first. On an
    OrcaSlicer the plugin may not write from, no writer action is offered (H4 review R4)."""
    mine = [_row(record, journal, False) for record in journal.records()]
    if not writable:
        for row in mine:
            row["actions"] = [action for action in row["actions"] if action not in WRITERS]
    theirs = [_row(record, journal, True) for _ns, record in foreign_records(root, journal.namespace)]
    return sorted(mine + theirs, key=lambda row: row["created"], reverse=True)[:limit]
