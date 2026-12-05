"""The host adapter on the fake OrcaSlicer (tests/fake_orca.py): registration, the one permission request, the
capability names, storage, the settings snapshot, a refused prompt and the next start, re-activation (host spec
r2.3.2 §4.1-§4.5, §5), and the H1 review's R1, R3 and R4."""

import json
import os
import sys
import threading
import time
import types

import pytest
from fake_orca import Host, storage_files

from orca_bamdude.locking import FileLock
from orca_bamdude.permits import MAX_HELD, begin_load

AGENT = "BamDudePrinter"
PAGE = "BamDude"
KEY = "bd_secret_key_SENTINEL"
BASE = {"server_url": "https://farm.example", "api_key": KEY}


@pytest.fixture
def host(tmp_path):
    host = Host(tmp_path / "data")
    host.install()
    yield host
    host.close()


def adapter(host):
    return sys.modules["orca_bamdude.orca_adapter"]


def ui_entry(host):
    """A first UI entry, as OrcaSlicer makes after an agent switch: the snapshot is taken here, never in on_load."""
    host.agent_call("start_discovery", True, False)
    return adapter(host).RUNTIME.snapshot


def wait_for(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def test_the_plugin_registers_two_capabilities_with_the_proven_names(host):
    assert host.load()
    assert set(host.loaded["capabilities"]) == {AGENT, PAGE}
    info = host.ui.call(host.capability(AGENT).get_agent_info)
    assert (info.id, info.name) == (AGENT, "BamDude")  # id == capability name: the preset finds it (RF-1)


def test_a_first_load_asks_once_for_the_fixed_targets_and_the_base(host):
    host.write_base(AGENT, BASE)
    assert host.load()
    assert len(host.requests) == 1
    request = host.requests[0]
    assert request["threading"] is True
    assert set(request["network"]) == {"http://127.0.0.1", "https://farm.example"}
    assert request["process"] == ["https://farm.example/"]
    assert len(request["fs_read"]) == 1 and request["fs_read"][0].endswith("orcaslicer_model" + os.sep + "*")


def test_a_base_stored_as_a_json_string_is_read_the_same(host):
    host.write_base(AGENT, BASE, as_string=True)
    assert host.load()
    assert "https://farm.example" in host.requests[0]["network"]


def test_the_base_read_while_orca_saves_its_config_is_still_the_base(host, monkeypatch):
    # OrcaSlicer (or a second one closing down) may replace orca_plugins/config.json while it is read; on Windows that
    # read fails with a sharing violation, which must not look like "no settings" (H2 review, same class as d18e919).
    host.write_base(AGENT, BASE)
    assert host.load()
    locking = sys.modules["orca_bamdude.locking"]
    real_open, calls = open, []

    def flaky(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise PermissionError(13, "The process cannot access the file")
        return real_open(*args, **kwargs)

    for module in (locking, adapter(host)):  # whichever reads the file meets the violation first
        monkeypatch.setattr(module, "open", flaky, raising=False)
    monkeypatch.setattr(locking.time, "sleep", lambda s: None)
    assert adapter(host).read_base(adapter(host).INSTALL)["server_url"] == "https://farm.example"


def test_storage_is_the_derived_folder_and_on_load_completes_the_marker(host):
    host.write_base(AGENT, BASE)
    assert host.load()
    module = adapter(host)
    assert module.RUNTIME.storage == str(host.storage_dir)
    state = json.loads(storage_files(host)["state.json"])
    assert state["load_marker"]["completed"] is True
    assert state["load_marker"]["id"] == module.RUNTIME.load_id


# -- an installation from Orca Cloud's Plugin Hub ----------------------------------------------------------------------

CLOUD_KEY = "11111111-2222-3333-4444-555555555555"
LOCAL_KEY = "orca_bamdude_any"
OTHER = {"server_url": "https://other.example", "api_key": "bd_other_SENTINEL"}


@pytest.fixture
def cloud(tmp_path):
    host = Host(tmp_path / "data", key=CLOUD_KEY, cloud_user="42")
    host.install()
    yield host
    host.close()


def test_install_facts_know_a_local_wheel_and_a_plugin_hub_install(host):
    assert host.load()
    module, root = adapter(host), os.path.abspath(os.path.join(os.sep, "Orca"))
    local = os.path.join(root, "orca_plugins", "orca_bamdude_any.whl", "__whl_extracted__", "orca_bamdude", "x.py")
    hub = os.path.join(
        root, "orca_plugins", "_subscribed", "42", CLOUD_KEY, "__whl_extracted__", "orca_bamdude", "x.py"
    )
    stray = os.path.join(root, "elsewhere", "_subscribed", "42", CLOUD_KEY, "__whl_extracted__", "orca_bamdude", "x.py")
    assert module.install_facts(local) == {"data_dir": root, "plugin_key": "orca_bamdude_any", "cloud_user": None}
    assert module.install_facts(hub) == {"data_dir": root, "plugin_key": CLOUD_KEY, "cloud_user": "42"}
    assert module.install_facts(stray) == {"data_dir": None, "plugin_key": None, "cloud_user": None}
    facts = module.install_facts(hub)
    assert module.storage_path(facts) == os.path.join(
        root, "orca_plugins", "plugin_data", "_subscribed", "42", CLOUD_KEY
    )


def test_a_plugin_hub_install_reads_its_settings_and_keeps_its_state_in_its_storage(cloud):
    cloud.write_base(AGENT, BASE)
    assert cloud.load()
    assert "https://farm.example" in cloud.requests[0]["network"]
    assert adapter(cloud).RUNTIME.storage == str(cloud.storage_dir)
    assert "state.json" in storage_files(cloud)
    assert ui_entry(cloud).connection.base_url == "https://farm.example"


def posts(host, kind):
    return [p for p in host.page_posts if p.get("kind") == kind]


def test_an_install_without_settings_is_offered_the_other_installations_and_takes_nothing_unasked(cloud):
    # Another installation's settings are the person's to accept: nothing is saved, asked for or used until they do
    # (owner, 2026-12-05).
    cloud.write_base(AGENT, BASE, key=LOCAL_KEY)
    assert cloud.load()
    assert "https://farm.example" not in cloud.requests[0]["network"]
    assert ui_entry(cloud).connection is None
    assert cloud.read_base(AGENT) is None
    assert wait_for(lambda: cloud.notifications)
    assert len(cloud.notifications) == 1 and "BamDude tab" in cloud.notifications[0]["text"]
    ui_entry(cloud)
    time.sleep(0.1)
    assert len(cloud.notifications) == 1  # said once a start
    cloud.page_message({"op": "state"})
    assert posts(cloud, "state")[-1]["offer"] == {"server_url": "https://farm.example"}
    assert KEY not in json.dumps(cloud.page_posts)


def test_using_the_offer_saves_the_other_installations_settings_as_this_ones(cloud):
    cloud.write_base(AGENT, BASE, key=LOCAL_KEY)
    assert cloud.load()
    cloud.page_message({"op": "adopt_settings", "use": True})
    assert wait_for(lambda: cloud.read_base(AGENT) == BASE)
    assert wait_for(lambda: posts(cloud, "state") and posts(cloud, "state")[-1].get("saved") is True)
    assert "offer" not in posts(cloud, "state")[-1]
    snap = ui_entry(cloud)  # the address is asked for at the next start, as after a save in the tab
    assert snap.effective.server_url == "https://farm.example" and snap.blocked == "needs_restart"
    assert cloud.read_base(AGENT, key=LOCAL_KEY) == BASE  # the other installation's are left as they are


def test_declining_the_offer_saves_nothing_and_hides_it_until_the_next_start(cloud):
    cloud.write_base(AGENT, BASE, key=LOCAL_KEY)
    assert cloud.load()
    cloud.page_message({"op": "adopt_settings", "use": False})
    assert wait_for(lambda: posts(cloud, "state"))
    assert "offer" not in posts(cloud, "state")[-1]
    assert cloud.read_base(AGENT) is None and ui_entry(cloud).connection is None


def test_an_offer_gone_by_the_time_it_is_used_saves_nothing(cloud):
    cloud.write_base(AGENT, BASE, key=LOCAL_KEY)
    assert cloud.load()
    cloud.write_base(AGENT, OTHER)  # saved meanwhile as this installation's own
    cloud.page_message({"op": "adopt_settings", "use": True})
    assert wait_for(lambda: posts(cloud, "error"))
    assert posts(cloud, "error")[-1] == {"kind": "error", "op": "adopt_settings", "code": "no_offer"}
    assert cloud.read_base(AGENT) == OTHER


def test_own_settings_naming_no_server_are_offered_the_other_installations(cloud):
    cloud.write_base(AGENT, {"send_direct": True})
    cloud.write_base(AGENT, BASE, key=LOCAL_KEY)
    assert cloud.load()
    cloud.page_message({"op": "state"})
    assert posts(cloud, "state")[-1]["offer"] == {"server_url": "https://farm.example"}


def test_its_own_settings_win_over_the_other_installations(cloud):
    cloud.write_base(AGENT, OTHER, key=LOCAL_KEY, version="9.0.0")
    cloud.write_base(AGENT, BASE)
    assert cloud.load()
    assert ui_entry(cloud).connection.base_url == "https://farm.example"
    cloud.page_message({"op": "state"})
    assert "offer" not in posts(cloud, "state")[-1]
    assert cloud.read_base(AGENT, key=LOCAL_KEY) == OTHER and not cloud.notifications


def test_a_foreign_entry_naming_this_plugins_capability_is_never_offered(cloud):
    # Another plugin may save an entry under our capability's name: only this plugin's own installations count, and the
    # plugin_version an entry reports decides nothing (commit security review, 2026-12-05).
    cloud.write_base(AGENT, OTHER, key="someone_else", version="99.0.0")
    assert cloud.load()
    ui_entry(cloud)
    cloud.page_message({"op": "state"})
    assert "offer" not in posts(cloud, "state")[-1]
    cloud.page_message({"op": "adopt_settings", "use": True})
    assert wait_for(lambda: posts(cloud, "error"))
    assert cloud.read_base(AGENT) is None and not cloud.notifications


def test_a_foreign_preset_override_naming_this_plugins_capability_is_never_taken(cloud):
    cloud.write_base(AGENT, BASE)
    cloud.set_override(AGENT, {"server_url": "https://other.example"}, key="someone_else")
    assert cloud.load()
    assert ui_entry(cloud).source == "base"


def _hub_install(host, user="42", key=CLOUD_KEY):
    (host.plugins_dir / "_subscribed" / user / key / "__whl_extracted__" / "orca_bamdude").mkdir(parents=True)


def test_a_wheel_install_is_offered_a_plugin_hub_installs_settings(host):
    _hub_install(host)
    host.write_base(AGENT, BASE, key=CLOUD_KEY)
    assert host.load()
    host.page_message({"op": "adopt_settings", "use": True})
    assert wait_for(lambda: host.read_base(AGENT) == BASE)
    assert ui_entry(host).effective.server_url == "https://farm.example"


def test_a_plugin_hub_key_without_this_plugin_in_its_folder_is_not_offered(host):
    _hub_install(host, key="22222222-3333-4444-5555-666666666666")  # another Plugin Hub install, not this key
    host.write_base(AGENT, BASE, key=CLOUD_KEY)
    assert host.load()
    ui_entry(host)
    host.page_message({"op": "state"})
    assert "offer" not in posts(host, "state")[-1]
    assert host.read_base(AGENT) is None and not host.notifications


def test_another_installations_entry_without_an_address_is_not_taken(cloud):
    cloud.write_base(AGENT, {"api_key": KEY}, key=LOCAL_KEY)
    assert cloud.load()
    ui_entry(cloud)
    assert cloud.read_base(AGENT) is None and not cloud.notifications


def test_a_preset_override_saved_by_the_other_installation_still_applies(cloud):
    cloud.write_base(AGENT, BASE)
    cloud.set_override(AGENT, {"server_url": "https://farm.example:8443/lan"}, key=LOCAL_KEY)
    assert cloud.load()
    snap = ui_entry(cloud)
    assert snap.source == "preset" and snap.effective.server_url == "https://farm.example:8443/lan"


def test_this_installations_preset_override_wins_over_the_other_ones(cloud):
    cloud.write_base(AGENT, BASE)
    cloud.set_override(AGENT, {"server_url": "https://other.example"}, key=LOCAL_KEY)
    cloud.set_override(AGENT, {"server_url": "https://farm.example:8443/lan"})
    assert cloud.load()
    assert ui_entry(cloud).effective.server_url == "https://farm.example:8443/lan"


def test_on_load_reads_no_preset_and_the_first_ui_entry_takes_the_snapshot(host):
    # H1 review R3: on_load runs on OrcaSlicer's load thread; the live preset bundle is read on the UI thread only.
    host.write_base(AGENT, BASE)
    assert host.load()
    assert adapter(host).RUNTIME.snapshot is None
    assert host.preset_reads == []
    snap = ui_entry(host)
    assert snap.source == "base" and snap.connection.base_url == "https://farm.example"
    assert snap.blocked is None
    assert host.preset_reads and all(on_ui for on_ui in host.preset_reads)


def test_get_agent_info_stays_trivial(host):
    host.write_base(AGENT, BASE)
    assert host.load()
    host.ui.call(host.capability(AGENT).get_agent_info)
    assert adapter(host).RUNTIME.snapshot is None  # called thousands of times: no reading there


def test_a_preset_override_takes_the_address_and_keeps_the_base_key(host):
    host.write_base(AGENT, BASE)
    host.set_override(AGENT, {"server_url": "https://farm.example:8443/lan", "api_key": "bd_typed"})
    assert host.load()
    snap = ui_entry(host)
    assert snap.source == "preset" and snap.preset_name == host.preset_name
    assert snap.effective.server_url == "https://farm.example:8443/lan"
    assert snap.effective.connection.api_key == KEY
    assert snap.effective.ignored == ("api_key",)


@pytest.mark.parametrize("kind", ["malformed_envelope", "not_a_list", "null_config", "accessor_raises"])
def test_an_override_that_cannot_be_read_never_falls_back_to_base(host, kind):
    # H1 review R1: absent, read, and unreadable are three states; only "absent" means base.
    host.write_base(AGENT, BASE)
    assert host.load()
    raw = {
        "malformed_envelope": "{broken",
        "not_a_list": json.dumps({"capability": AGENT}),
        "null_config": json.dumps([{"capability": AGENT, "plugin_key": host.plugin_key, "cap_config": None}]),
    }.get(kind)
    if kind == "accessor_raises":
        host.preset_error = RuntimeError("no preset")
    else:
        host.preset_raw = raw
    snap = ui_entry(host)
    assert snap.connection is None and snap.blocked == "problem"


def test_an_empty_envelope_and_an_entry_naming_no_server_are_no_override(host):
    host.write_base(AGENT, BASE)
    assert host.load()
    host.preset_raw = json.dumps([{"capability": AGENT, "plugin_key": "someone_else", "cap_config": {}}])
    assert ui_entry(host).source == "base"
    host.preset_raw = ""
    host.lifecycle("PresetSelected")
    assert adapter(host).RUNTIME.snapshot.source == "base"


def test_a_preset_switch_refreshes_the_snapshot(host):
    host.write_base(AGENT, BASE)
    assert host.load()
    before = ui_entry(host).generation
    host.set_override(AGENT, {"server_url": "http://192.168.1.5:8000"})
    host.lifecycle("PresetSelected")
    snap = adapter(host).RUNTIME.snapshot
    assert snap.generation == before + 1
    assert snap.blocked == "needs_restart"  # this load never asked for 192.168.1.5


def test_a_refused_prompt_disables_the_plugin_and_the_next_load_holds_the_base(host):
    host.write_base(AGENT, BASE)
    host.prompt_answer = False
    assert host.load() is False
    assert host.enabled is False
    assert host.load() is False  # disabled: not imported at all until Activate
    host.prompt_answer = True
    assert host.activate()
    request = host.requests[-1]
    assert "https://farm.example" not in request["network"]  # held, base included
    assert request["process"] == []
    assert host.prompts[-1]["network"] == {"http://127.0.0.1"}  # the refusal granted nothing, so the fixed ones
    snap = ui_entry(host)
    assert snap.blocked == "held" and snap.connection is None
    assert adapter(host).RUNTIME.view()["previous_load"] == "unfinished"


def test_asking_again_from_the_tab_brings_the_base_back_at_the_next_start(host):
    host.write_base(AGENT, BASE)
    host.prompt_answer = False
    host.load()
    host.prompt_answer = True
    host.activate()
    host.page_message({"op": "ask_again"})
    assert wait_for(lambda: any(p.get("recorded") is True for p in host.page_posts))
    host.unload()
    assert host.load()
    assert "https://farm.example" in host.requests[-1]["network"]
    assert ui_entry(host).blocked is None


def test_a_restart_after_recovery_keeps_the_hold(host):
    host.write_base(AGENT, BASE)
    host.prompt_answer = False
    host.load()
    host.prompt_answer = True
    host.activate()
    ui_entry(host)
    host.unload()
    assert host.load()
    assert "https://farm.example" not in host.requests[-1]["network"]


def test_unload_raises_the_fence_and_reactivation_imports_a_new_module_and_runtime(host):
    host.write_base(AGENT, BASE)
    assert host.load()
    first_module, first_runtime = adapter(host), adapter(host).RUNTIME
    host.unload()
    assert first_runtime.context.closed and first_runtime.stopping
    assert host.activate()
    second = adapter(host)
    assert second is not first_module and second.RUNTIME is not first_runtime
    assert second.RUNTIME.context.closed is False


def test_the_page_state_carries_no_secret(host):
    host.write_base(AGENT, {**BASE, "headers": [["CF-Access-Client-Secret", "hdr_SENTINEL"]]})
    assert host.load()
    host.page_message({"op": "state"})
    text = json.dumps(host.page_posts)
    assert host.page_posts and KEY not in text and "hdr_SENTINEL" not in text


def test_the_page_never_waits_for_the_state_file_lock(host):
    # H1 review R4: another OrcaSlicer process holding state.lock must not stall the UI thread.
    host.write_base(AGENT, BASE)
    assert host.load()
    held, release = threading.Event(), threading.Event()

    def hold():
        with FileLock(str(host.storage_dir / "state.lock"), 5):
            held.set()
            release.wait(5)

    holder = threading.Thread(target=hold)
    holder.start()
    try:
        assert held.wait(5)
        host.set_override(AGENT, {"server_url": "https://farm.example/changed"})
        for op in ({"op": "state"}, {"op": "ask_again"}):
            started = time.monotonic()
            host.page_message(op)
            assert time.monotonic() - started < 0.3, op
        assert not any(p.get("recorded") is True for p in host.page_posts)  # not shown as saved before it is
    finally:
        release.set()
        holder.join(5)
    assert wait_for(lambda: any(p.get("recorded") is True for p in host.page_posts))


def test_under_hold_everything_the_tab_asks_again_only_for_the_current_settings(host):
    # H1 fix review F2: an older refused address that is no current setting stays held, even while pending.
    host.write_base(AGENT, BASE)
    assert host.load()
    farm, other = "network:https://farm.example", "network:https://other.example"
    holds = [other] + [f"network:https://h{i}.example" for i in range(MAX_HELD - 1)]

    def overflow(state):
        state = {
            **state,
            "held_targets": holds,
            "pending_targets": [other],
            "load_marker": {"id": "refused", "targets": [farm], "completed": False},
        }
        return begin_load(state, "recovered", {farm})[0]

    adapter(host).RUNTIME.update_state(overflow)
    host.page_message({"op": "ask_again"})
    assert wait_for(lambda: any(p.get("recorded") is True for p in host.page_posts))
    host.unload()
    assert host.load()
    network = host.requests[-1]["network"]
    assert "https://farm.example" in network and "https://other.example" not in network


def test_the_import_repairs_an_unreadable_state_and_the_tab_says_so(host):
    # The import is the one deliberate repair (H1 fix3 review F1-R2); every later write refuses an unreadable state.
    host.write_base(AGENT, BASE)
    host.storage_dir.mkdir(parents=True, exist_ok=True)
    (host.storage_dir / "state.json").write_text("{not json", encoding="utf-8")
    assert host.load()
    assert json.loads((host.storage_dir / "state.json").read_text(encoding="utf-8"))["load_marker"]["completed"]
    assert adapter(host).RUNTIME.view()["state_repaired"] is True


def test_saving_the_base_in_the_tab_writes_it_and_is_an_explicit_retry(host):
    host.write_base(AGENT, BASE)
    host.prompt_answer = False
    host.load()
    host.prompt_answer = True
    host.activate()
    host.page_message({"op": "save_settings", "edit": {"server_url": "https://farm.example"}})
    assert host.read_base(AGENT)["server_url"] == "https://farm.example"
    assert host.read_base(AGENT)["api_key"] == KEY  # kept, never sent back by the page
    assert wait_for(lambda: any(p.get("saved") and p.get("recorded") for p in host.page_posts))
    host.unload()
    assert host.load()
    assert "https://farm.example" in host.requests[-1]["network"]


def test_a_refused_edit_is_reported_by_code_and_writes_nothing(host):
    host.write_base(AGENT, BASE)
    assert host.load()
    host.page_message({"op": "save_settings", "edit": {"server_url": "ftp://farm.example"}})
    assert host.read_base(AGENT) == BASE
    assert host.page_posts[-1] == {"kind": "error", "op": "save_settings", "code": "url_scheme"}


def test_the_config_ui_never_hands_the_stock_editor_a_secret(host):
    host.write_base(AGENT, BASE)
    assert host.load()
    agent = host.capability(AGENT)
    assert agent.has_config_ui() is True  # the stock JSON editor would show the key (§8.1 ⟨R23-A1⟩)
    html = agent.get_config_ui()
    assert "getContext" in html and KEY not in html


def test_a_notification_click_after_unload_does_nothing(host):
    host.write_base(AGENT, BASE)
    assert host.load()
    runtime = adapter(host).RUNTIME
    clicks = []
    runtime.notify("Warning", "refused", on_click=lambda: clicks.append(1) or True, hyper_text="Open")
    assert wait_for(lambda: host.notifications)
    record = host.notifications[0]
    host.unload()
    record["active"] = True  # as if it registered after the host's teardown (⟨R23.1-A1⟩)
    assert record["on_click"]() is True and clicks == []


def test_the_agent_answers_verify_job_without_io(host):
    host.write_base(AGENT, BASE)
    assert host.load()
    params = types.SimpleNamespace(project_name="verify_job", dev_id="x")
    assert host.agent_call("start_send_gcode_to_sdcard", params, None, None, None) == 0


def test_saving_in_the_tab_changes_the_base_and_never_the_presets_override(host):
    # spec r2 §8.1 ⟨R23-A1⟩: the tab saves base; the override belongs to the preset's own editor.
    host.write_base(AGENT, BASE)
    override = {"server_url": "https://farm.example:8443/lan"}
    host.set_override(AGENT, override)
    assert host.load()
    ui_entry(host)
    host.page_message({"op": "save_settings", "edit": {"export_dir": str(host.storage_dir)}})
    assert wait_for(lambda: (host.read_base(AGENT) or {}).get("export_dir") == str(host.storage_dir))
    (entry,) = [e for e in host.preset_overrides if e["capability"] == AGENT]
    assert entry["cap_config"] == override


def test_the_tabs_icon_is_a_file_of_the_plugin(host):
    import os

    assert host.load()
    icon = host.capability("BamDude").get_icon()
    assert os.path.isabs(icon) and os.path.isfile(icon) and icon.endswith("bamdude.svg")
