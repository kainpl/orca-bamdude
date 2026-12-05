"""The tab's handlers end to end on the fake OrcaSlicer, against a scripted BamDude on 127.0.0.1 (spec r2 §8; plan r2
H4): the page asks, the UI thread answers at once, the plugin's threads read and post back -- and no secret reaches
the page."""

import base64
import json
import sys
from urllib.parse import urlsplit

import pytest
from fake_orca import Host
from fakes import json_answer
from test_agent import AGENT, connected, wait_for
from test_agent_send import SendFarm

KEY = "bd_test_key_SENTINEL"
JPEG = b"\xff\xd8\xff\xe0 a picture \xff\xd9"


class TabFarm(SendFarm):
    def route(self, method, path):
        parts = urlsplit(path)
        if parts.path == "/base/api/v1/connector/capabilities":
            status, headers, payload = super().route(method, path)
            body = json.loads(payload)
            body["features"].update(camera_snapshot=True)
            return json_answer(200, body)
        if parts.path == "/base/api/v1/printers/1/camera/snapshot":
            return 200, {"Content-Type": "image/jpeg"}, JPEG
        if parts.path.startswith("/base/api/v1/connector/submissions/") and method == "GET":
            return json_answer(200, {"operation_id": parts.path.rsplit("/", 1)[1], "state": "complete", "entries": []})
        return super().route(method, path)


@pytest.fixture
def farm():
    farm = TabFarm()
    yield farm
    farm.server.close()


@pytest.fixture
def host(tmp_path, farm):
    host = Host(tmp_path / "data")
    host.install()
    exports = tmp_path / "exports"
    exports.mkdir()
    (exports / "bracket.gcode.3mf").write_bytes(b"PK\x03\x04 not a real project")
    host.write_base(AGENT, {"server_url": farm.server.url + "/base", "api_key": KEY, "export_dir": str(exports)})
    yield host
    host.close()


def adapter():
    return sys.modules["orca_bamdude.orca_adapter"]


def posts(host, kind):
    return [p for p in host.page_posts if p.get("kind") == kind]


def test_ready_tells_the_page_its_state_and_the_lease_without_a_secret(host, farm):
    connected(host)
    host.page_message({"op": "ready"})
    assert wait_for(lambda: posts(host, "state") and posts(host, "live"))
    assert posts(host, "live")[-1]["on"] is False
    assert KEY not in json.dumps(host.page_posts)


def test_live_monitoring_reads_the_fleet_until_it_is_switched_off(host, farm):
    connected(host)
    host.page_message({"op": "live", "on": True})
    assert wait_for(lambda: posts(host, "fleet"))
    names = {row["name"] for row in posts(host, "fleet")[-1]["rows"]}
    assert "X1C left" in names
    host.page_message({"op": "live", "on": False})
    assert posts(host, "live")[-1]["on"] is False


def test_live_monitoring_switched_on_is_on_again_at_the_next_start(tmp_path):
    farm = TabFarm()
    try:
        host = Host(tmp_path / "data-live")
        host.install()
        host.write_base(AGENT, {"server_url": farm.server.url + "/base", "api_key": KEY})
        connected(host)
        host.page_message({"op": "live", "on": True})
        host.close()
        again = Host(tmp_path / "data-live")  # the same OrcaSlicer data folder, started again
        again.install()
        assert again.load()
        again.page_message({"op": "ready"})
        assert wait_for(lambda: posts(again, "live"))
        assert posts(again, "live")[-1]["on"] is True
        assert wait_for(lambda: posts(again, "fleet"))  # the farm is read with nothing pressed
        again.close()
    finally:
        farm.server.close()


def test_the_send_switch_and_the_folder_are_saved_the_moment_they_change_and_alone(host, farm):
    # The owner ticked "Send without the window", did not press Save, and Send opened the window (2026-12-05).
    connected(host)
    host.page_message({"op": "preference", "send_direct": True})
    assert wait_for(lambda: posts(host, "preference"))
    assert posts(host, "preference")[-1] == {"kind": "preference", "saved": True, "send_direct": True,
                                             "library_folders": {}}  # fmt: skip
    stored = host.read_base(AGENT)
    assert stored["send_direct"] is True and stored["api_key"] == KEY  # the rest of the base is kept
    assert adapter().RUNTIME.snapshot.base.send_direct is True  # the next send reads it
    host.page_message({"op": "preference", "library_folder": {"server_id": "server-1", "folder_id": 4}})
    assert wait_for(lambda: posts(host, "preference")[-1]["library_folders"] == {"server-1": 4})
    assert host.read_base(AGENT)["library_folders"] == {"server-1": 4} and host.read_base(AGENT)["send_direct"]


@pytest.mark.parametrize(
    "message",
    [
        {"op": "preference"},
        {"op": "preference", "send_direct": "yes"},
        {"op": "preference", "send_direct": True, "library_folder": {"server_id": "server-1", "folder_id": 4}},
        {"op": "preference", "api_key": {"action": "clear"}},
    ],
)
def test_a_preference_change_the_tab_could_not_have_made_is_refused_and_nothing_is_saved(host, farm, message):
    connected(host)
    before = host.read_base(AGENT)
    host.page_message(message)
    assert wait_for(lambda: posts(host, "preference"))
    assert posts(host, "preference")[-1]["saved"] is False
    assert posts(host, "error")[-1]["op"] == "preference"
    assert host.read_base(AGENT) == before


def test_refresh_reads_the_fleet_once(host, farm):
    connected(host)
    host.page_message({"op": "refresh"})
    assert wait_for(lambda: posts(host, "fleet"))


def test_the_connection_check_reports_each_step(host, farm):
    connected(host)
    host.page_message({"op": "test"})
    assert wait_for(lambda: posts(host, "test"))
    steps = posts(host, "test")[-1]["steps"]
    assert [s["step"] for s in steps] == ["permission", "reach", "protocol", "key", "printers", "features"]
    assert all(s["ok"] for s in steps)


def test_the_history_lists_records_and_reconciles_one(host, farm):
    from orca_bamdude.journal import Journal

    connected(host)
    journal = Journal(str(host.storage_dir), ("server-1", "epoch-1", "actor-1"))
    record = journal.create("part.gcode.3mf", "a" * 64, origin="native", plates=[1])
    journal.update(record.operation_id, lambda r: (setattr(r, "phase", "unknown"), setattr(r, "body", {"x": 1})))
    host.page_message({"op": "history"})
    assert wait_for(lambda: posts(host, "history"))
    (row,) = [r for r in posts(host, "history")[-1]["rows"] if r["operation_id"] == record.operation_id]
    assert row["actions"] == ["reconcile"]
    host.page_message({"op": "history_action", "operation_id": record.operation_id, "action": "reconcile"})
    assert wait_for(lambda: journal.load(record.operation_id).phase == "accepted")


def test_the_export_folder_is_listed_by_tokens(host, farm, tmp_path):
    connected(host)
    host.page_message({"op": "exports"})
    assert wait_for(lambda: posts(host, "exports"))
    (row,) = posts(host, "exports")[-1]["rows"]
    assert row["relative"] == "bracket.gcode.3mf" and row["token"]
    assert str(tmp_path) not in json.dumps(posts(host, "exports"))


def test_a_camera_snapshot_comes_to_the_page_as_a_data_url(host, farm):
    connected(host)
    host.page_message({"op": "snapshot", "printer_id": 1})
    assert wait_for(lambda: posts(host, "snapshot"))
    shot = posts(host, "snapshot")[-1]
    assert shot["printer_id"] == 1
    assert shot["data_url"] == "data:image/jpeg;base64," + base64.b64encode(JPEG).decode()


def test_open_bamdude_opens_exactly_the_declared_dashboard(host, farm, monkeypatch):
    connected(host)
    opened = []
    monkeypatch.setattr(adapter(), "_launch", opened.append)
    host.page_message({"op": "open_bamdude"})
    assert opened == [farm.server.url + "/base/"]


def test_a_dashboard_not_yet_allowed_is_not_opened(host, farm, monkeypatch):
    connected(host)
    opened = []
    monkeypatch.setattr(adapter(), "_launch", opened.append)
    monkeypatch.setitem(adapter().REQUEST, "process", [])
    host.page_message({"op": "open_bamdude"})
    assert opened == [] and posts(host, "notice")[-1]["code"] == "dashboard_needs_restart"


def test_on_an_unsupported_orcaslicer_the_history_neither_offers_nor_runs_a_writer(tmp_path):
    # H4 review R4 (Codex's reproduction): spec r2 §10 -- resume and "send as new" are writers, for 2.5.0-rc and newer.
    import uuid

    from orca_bamdude.journal import Journal

    farm = TabFarm()
    host = Host(tmp_path / "data")
    try:
        host.install()
        host.write_base(AGENT, {"server_url": farm.server.url + "/base", "api_key": KEY})
        real_info = host.orca.host.app_info
        host.orca.host.app_info = lambda: {**real_info(), "version": "2.5.0-beta"}
        connected(host)
        assert adapter().RUNTIME.host_writable is False
        journal = Journal(str(host.storage_dir), ("server-1", "epoch-1", "actor-1"))
        record = journal.create("part.gcode.3mf", "a" * 64, origin="native", plates=[1])

        def saved(r):
            r.phase, r.library_file_id = "uploaded", 41
            r.body = {"operation_id": r.operation_id, "entries": [{"entry_id": str(uuid.uuid4()), "plate_id": 1}]}

        journal.update(record.operation_id, saved)
        host.page_message({"op": "history"})
        assert wait_for(lambda: posts(host, "history"))
        history = posts(host, "history")[-1]
        (row,) = [r for r in history["rows"] if r["operation_id"] == record.operation_id]
        assert "resume" not in row["actions"] and "send_as_new" not in row["actions"]
        assert history["writable"] is False
        host.page_message({"op": "history_action", "operation_id": record.operation_id, "action": "resume"})
        assert wait_for(lambda: posts(host, "error"))
        assert posts(host, "error")[-1]["code"] == "host_version"
        assert not [r for r in farm.requests("/connector/submissions") if r["method"] == "POST"]
    finally:
        host.close()
        farm.server.close()


# -- the H5 review R2 (Codex's reproduction): an open history hears a milestone and a pause ----------------------------


class _LiveFarm(TabFarm):
    def __init__(self):
        self.observed_state = "queued"
        super().__init__()

    def route(self, method, path):
        parsed = urlsplit(path)
        if method == "GET" and parsed.path.startswith("/base/api/v1/connector/submissions/"):
            if self.observed_state == "forbidden":
                return json_answer(403, {"detail": "Not enough permissions"})
            op = parsed.path.rsplit("/", 1)[1]
            runs = (
                [{"identity": "run1", "state": "printing", "first_layer": None}]
                if self.observed_state == "printing"
                else []
            )
            jobs = [
                {
                    "entry_id": "e1",
                    "job": {"kind": "queue", "identity": "q1"},
                    "state": self.observed_state,
                    "printer": {"id": 1, "identity": "p1"},
                    "executions": runs,
                    "executions_complete": True,
                }
            ]
            return json_answer(200, {"operation_id": op, "state": "complete",
                                     "entries": [{"entry_id": "e1", "state": "published"}],
                                     "observations": {"jobs": jobs, "next_cursor": None}})  # fmt: skip
        return super().route(method, path)


@pytest.mark.parametrize("next_state", ["printing", "forbidden"])
def test_an_open_history_hears_a_new_milestone_and_a_pause_without_a_reload(tmp_path, next_state):
    from orca_bamdude.journal import Journal

    farm, host = _LiveFarm(), Host(tmp_path / "data")
    try:
        host.install()
        host.write_base(AGENT, {"server_url": farm.server.url + "/base", "api_key": KEY})
        journal = Journal(str(host.storage_dir), ("server-1", "epoch-1", "actor-1"))
        record = journal.create("part.gcode.3mf", "a" * 64, origin="native", plates=[1])

        def accepted(r):
            r.phase, r.body, r.result = "accepted", {"x": 1}, {"state": "complete"}

        journal.update(record.operation_id, accepted)
        connected(host)
        assert wait_for(lambda: len(host.notifications) > 0)
        host.page_message({"op": "history"})
        assert wait_for(lambda: posts(host, "history"))
        before_history, before_notices = len(posts(host, "history")), len(host.notifications)
        farm.observed_state = next_state
        assert wait_for(lambda: len(host.notifications) > before_notices, timeout=16)
        assert wait_for(lambda: len(posts(host, "history")) > before_history, timeout=3)
        if next_state == "forbidden":  # posts arrive in their own order: one of them carries the pause
            assert wait_for(lambda: any(p.get("paused") for p in posts(host, "history")[before_history:]), timeout=3)
    finally:
        host.close()
        farm.server.close()


def test_the_folders_come_to_the_page_with_the_server_they_belong_to(tmp_path):
    from test_agent_send import FolderFarm

    farm = FolderFarm()
    host = Host(tmp_path / "data-folders")
    host.install()
    host.write_base(AGENT, {"server_url": farm.server.url + "/base", "api_key": KEY})
    try:
        connected(host)
        host.page_message({"op": "folders"})
        assert wait_for(lambda: posts(host, "folders"))
        (answer,) = posts(host, "folders")
        assert answer["supported"] is True and answer["connected"] is True and answer["server_id"] == "server-1"
        assert answer["rows"] == [{"id": 3, "path": "Clients"}, {"id": 4, "path": "Clients / Acme"}]
    finally:
        host.close()
        farm.server.close()


def test_a_server_that_does_not_file_into_folders_is_told_to_the_page(host, farm):
    connected(host)
    host.page_message({"op": "folders"})
    assert wait_for(lambda: posts(host, "folders"))
    answer = posts(host, "folders")[-1]
    assert (answer["supported"], answer["connected"], answer["rows"]) == (False, True, [])
    assert farm.requests("/connector/folders") == []


def test_with_no_connection_the_page_hears_there_are_no_folders(host, farm, monkeypatch):
    connected(host)
    monkeypatch.setattr(adapter().RUNTIME.fleet, "send_context", lambda: None)  # the connection is gone
    monkeypatch.setattr(adapter().RUNTIME.fleet, "connection", lambda: None)
    host.page_message({"op": "folders"})
    assert wait_for(lambda: posts(host, "folders"))
    answer = posts(host, "folders")[-1]
    assert (answer["supported"], answer["connected"], answer["rows"]) == (False, False, [])


def test_the_folders_come_without_a_printer_chosen_or_live_monitoring(tmp_path):
    """OrcaSlicer just started: no BamDude printer connected, live monitoring off, so the fleet has read no
    capabilities yet -- the tab asks the server itself instead of saying there is no connection."""
    from test_agent_send import FolderFarm

    farm = FolderFarm()
    host = Host(tmp_path / "data-folders-cold")
    host.install()
    host.write_base(AGENT, {"server_url": farm.server.url + "/base", "api_key": KEY})
    try:
        assert host.load()
        host.page_message({"op": "ready"})
        assert adapter().RUNTIME.fleet.send_context() is None  # nothing has read the capabilities yet
        host.page_message({"op": "folders"})
        assert wait_for(lambda: posts(host, "folders"))
        answer = posts(host, "folders")[-1]
        assert answer["supported"] is True and answer["connected"] is True and answer["server_id"] == "server-1"
        assert answer["rows"] == [{"id": 3, "path": "Clients"}, {"id": 4, "path": "Clients / Acme"}]
    finally:
        host.close()
        farm.server.close()


def test_a_server_that_cannot_be_reached_gives_the_page_no_folders(host, farm, monkeypatch):
    """No capabilities learnt yet and the server does not answer: the page hears there is no connection (and asks
    again with the next fleet message), never an empty list it would save."""
    assert host.load()
    host.page_message({"op": "ready"})

    def unreachable():
        from orca_bamdude.api import TransportError

        raise TransportError("unreachable")

    monkeypatch.setattr(adapter().RUNTIME.fleet.connection()[0], "capabilities", unreachable)
    host.page_message({"op": "folders"})
    assert wait_for(lambda: posts(host, "folders"))
    answer = posts(host, "folders")[-1]
    assert (answer["supported"], answer["connected"], answer["rows"]) == (False, False, [])


# -- deleting files of the export folder ---------------------------------------------------------------------------


def _listed(host):
    host.page_message({"op": "exports"})
    assert wait_for(lambda: posts(host, "exports"))
    return {row["relative"]: row["token"] for row in posts(host, "exports")[-1]["rows"]}


def test_the_export_folder_is_listed_right_after_orcaslicer_starts(host, farm):
    # No printer chosen and live monitoring off: the folder is the settings', not the fleet's.
    assert host.load()
    host.page_message({"op": "ready"})
    assert "bracket.gcode.3mf" in _listed(host)


def test_a_listed_file_is_deleted_and_the_folder_read_again(host, farm, tmp_path):
    connected(host)
    token = _listed(host)["bracket.gcode.3mf"]
    host.page_message({"op": "export_delete", "tokens": [token]})
    assert wait_for(lambda: posts(host, "export_deleted"))
    assert posts(host, "export_deleted")[-1] == {"kind": "export_deleted", "deleted": 1, "skipped": 0, "refused": None}
    assert not (tmp_path / "exports" / "bracket.gcode.3mf").exists()
    assert wait_for(lambda: len(posts(host, "exports")) == 2 and posts(host, "exports")[-1]["rows"] == [])


def test_clearing_stops_at_the_first_file_orcaslicer_does_not_allow(host, farm, tmp_path, monkeypatch):
    exports_dir = tmp_path / "exports"
    (exports_dir / "a.3mf").write_bytes(b"PK one")
    connected(host)
    listed = _listed(host)
    removed = []

    def asked(path):  # OrcaSlicer's question answered No for the first file
        if path.endswith("a.3mf"):
            raise PermissionError("audit permission required")
        removed.append(path)

    monkeypatch.setattr(sys.modules["orca_bamdude.exports"].os, "remove", asked)
    host.page_message({"op": "export_delete", "tokens": [listed["a.3mf"], listed["bracket.gcode.3mf"]]})
    assert wait_for(lambda: posts(host, "export_deleted"))
    assert posts(host, "export_deleted")[-1] == {
        "kind": "export_deleted",
        "deleted": 0,
        "skipped": 0,
        "refused": "a.3mf",
    }
    assert removed == []


def test_a_file_changed_since_the_list_is_skipped_not_deleted(host, farm, tmp_path):
    exports_dir = tmp_path / "exports"
    (exports_dir / "a.3mf").write_bytes(b"PK one")
    connected(host)
    listed = _listed(host)
    (exports_dir / "a.3mf").write_bytes(b"PK one, sliced again")
    host.page_message({"op": "export_delete", "tokens": [listed["a.3mf"], listed["bracket.gcode.3mf"]]})
    assert wait_for(lambda: posts(host, "export_deleted"))
    assert posts(host, "export_deleted")[-1] == {"kind": "export_deleted", "deleted": 1, "skipped": 1, "refused": None}
    assert (exports_dir / "a.3mf").exists() and not (exports_dir / "bracket.gcode.3mf").exists()


def test_a_delete_names_no_path_the_page_could_send(host, farm, tmp_path):
    connected(host)
    _listed(host)
    target = str(tmp_path / "exports" / "bracket.gcode.3mf")
    host.page_message({"op": "export_delete", "tokens": [target, "bracket.gcode.3mf"]})
    assert wait_for(lambda: posts(host, "export_deleted"))
    assert posts(host, "export_deleted")[-1]["deleted"] == 0
    assert (tmp_path / "exports" / "bracket.gcode.3mf").exists()
