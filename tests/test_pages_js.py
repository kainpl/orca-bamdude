"""The pages' own script run in Node against a small DOM (``page_probe.cjs``, from the H4 review): the config page
with OrcaSlicer's real config bridge (rc ``plugin-config-ui.js``, read from the reference checkout at the release
tag), and the tab's farm view as the person sees it. Skipped where Node or the reference checkout is absent."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from orca_bamdude import i18n, ui
from orca_bamdude.tab import fleet_rows

HERE = Path(__file__).resolve().parent
REFERENCE = Path("D:/Development/bamdude/references/OrcaSlicer")
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")


def probe(payload):
    result = subprocess.run(
        [NODE, str(HERE / "page_probe.cjs")],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=20,
    )
    return json.loads(result.stdout)


def _bridge():
    if not REFERENCE.is_dir():
        pytest.skip("the OrcaSlicer reference checkout is not here")
    shown = subprocess.run(
        ["git", "show", "v2.5.0-rc:resources/web/dialog/js/plugin-config-ui.js"],
        cwd=REFERENCE,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if shown.returncode != 0:
        pytest.skip("the reference checkout has no v2.5.0-rc tag")
    return shown.stdout


@pytest.mark.parametrize("initial_override", [False, True])
def test_the_config_page_follows_the_context_the_bridge_sends_after_save_or_restore(initial_override):
    # H4 review R1: after Save the preset has an override, after Restore it has none; the bridge replaces its context.
    base = {"server_url": "http://127.0.0.1/base"}
    override = {"server_url": "http://127.0.0.2/farm"}
    result = probe(
        {
            "mode": "config",
            "bridge": _bridge(),
            "html": ui.config_ui(lambda k: i18n.say("en", k), held=False),
            "initial": override if initial_override else base,
            "initialOverride": initial_override,
            "next": base if initial_override else override,
        }
    )
    assert result["displayed"]["url"] == ("" if initial_override else override["server_url"])
    assert result["outbound"][-1]["__orca"] == ("restore" if initial_override else "save")
    # The preset's certificate field says when it is needed, as the tab's does.
    assert result["displayed"]["caHint"] == i18n.say("en", "config.ca_hint")


def _cells(age_seconds=0, **changes):
    status = {"connected": True, "state": "RUNNING", "progress": 42, "remaining_time": 120}
    status.update(changes)
    rows = fleet_rows([{"id": 1, "name": "Test", "model_code": "C12"}], {1: status})
    page = ui.render(lambda k: i18n.say("en", k))
    return probe({"mode": "fleet", "html": page, "rows": rows, "ageSeconds": age_seconds})["cells"]


def test_the_remaining_time_is_minutes_already():
    # H4 review R2: the server's remaining_time is the printer's mc_remaining_time, in minutes.
    assert _cells()[4] == i18n.say("en", "tab.minutes").replace("{n}", "120")


@pytest.mark.parametrize("mode", ["printer_disconnected", "farm_silent_for_an_hour"])
def test_a_printer_that_is_not_known_now_shows_no_state_and_no_numbers(mode):
    # H4 review R3: a disconnected printer's cached RUNNING, or a view nobody refreshed for an hour, is not current.
    cells = _cells(connected=False) if mode == "printer_disconnected" else _cells(age_seconds=3600)
    assert cells[2] == i18n.say("en", "tab.unknown")
    assert cells[3:5] == ["", ""]


def _page(steps, read, lang="en"):
    page = ui.render(lambda k: i18n.say(lang, k))
    return probe({"mode": "page", "html": page, "steps": steps, "read": read})


def _say(key, lang="en"):
    return i18n.say(lang, key)


@pytest.mark.parametrize("previous, shown", [("completed", False), ("unfinished", True), (None, False)])
def test_only_an_unfinished_previous_start_is_called_unfinished(previous, shown):
    # H7 A3, E2, U1: after every ordinary restart the tab said the previous start "did not finish its permission
    # request" -- the notice took any previous load for an unfinished one.
    state = {"kind": "state", "previous_load": previous, "held": [], "settings": {"server_url": "http://127.0.0.1"}}
    texts = _page([{"message": state}], ["notices"])["read"]["notices"]["texts"]
    assert (_say("tab.previous_load") in texts) is shown


@pytest.mark.parametrize("lang", ["en", "uk"])
@pytest.mark.parametrize(
    "step, code, sentence",
    [
        ("reach", "tls", "tab.check_code.tls"),
        ("reach", "incomplete", "tab.check_code.incomplete"),
        ("reach", "html_answer", "tab.check_code.html_answer"),
        ("protocol", "not_bamdude", "tab.check_code.not_bamdude"),
        ("key", "unauthorized", "tab.check_code.unauthorized"),
        ("permission", "missing", "tab.blocked.missing"),
    ],
)
def test_a_failed_check_step_says_why_in_a_sentence(lang, step, code, sentence):
    # H7 D3/D6: "Server reachable: Not done: tls" -- a code where spec r2 §8.1 asks for a separate answer per case.
    steps = [{"step": "permission", "ok": True}, {"step": step, "ok": False, "code": code}]
    texts = _page([{"message": {"kind": "test", "steps": steps}}], ["steps"], lang)["read"]["steps"]["texts"]
    line = texts[-1]
    assert line == _say(f"tab.step.{step}", lang) + ": " + _say(sentence, lang)
    assert _say("tab.error", lang).split("{code}")[0] not in line  # no "Not done: <code>" frame


@pytest.mark.parametrize("lang", ["en", "uk"])
@pytest.mark.parametrize(
    "missing,controls,sentences",
    [
        ([], [], ["no_missing"]),
        ([], ["printer_control", "kprofiles_write"], ["no_missing_send", "controls_missing"]),
        ([], None, ["no_missing_send", "controls_no_server"]),
        (["submissions"], [], ["missing_rights"]),
        (["submissions"], ["printer_control", "kprofiles_write"], ["missing_rights", "controls_missing"]),
    ],
)
def test_the_rights_step_says_everything_is_allowed_only_when_the_buttons_are_too(lang, missing, controls, sentences):
    steps = [{"step": "features", "ok": True, "missing": missing, "controls_missing": controls}]
    texts = _page([{"message": {"kind": "test", "steps": steps}}], ["steps"], lang)["read"]["steps"]["texts"]
    rights = {
        "missing_rights": "queue:create + library:read_all",
        "controls_missing": "printers:control; kprofiles:update + kprofiles:delete",
    }
    said = [i18n.say(lang, f"tab.{key}").replace("{rights}", rights.get(key, "")) for key in sentences]
    assert texts == [i18n.say(lang, "tab.step.features") + ": " + ". ".join(said)]


def test_a_code_without_a_sentence_still_names_itself():
    steps = [{"step": "reach", "ok": False, "code": "http_418"}]
    texts = _page([{"message": {"kind": "test", "steps": steps}}], ["steps"])["read"]["steps"]["texts"]
    assert texts[-1] == _say("tab.step.reach") + ": " + _say("tab.error").replace("{code}", "http_418")


@pytest.mark.parametrize("connected, key", [(False, "tab.history_offline"), (True, "tab.no_history")])
def test_the_history_says_nothing_was_sent_only_when_it_could_read_the_history(connected, key):
    # H7 D6: with no answer from the server yet, the tab said "Nothing sent yet." above a journal of sends.
    message = {"kind": "history", "rows": [], "connected": connected}
    texts = _page([{"message": message}], ["history"])["read"]["history"]["texts"]
    assert texts == [_say(key)]


def test_listing_the_files_asks_for_the_farm_before_any_farm_view():
    # H7 B6: a send goes with the server's capabilities, which only a farm read brings after a restart.
    result = _page([{"click": "list-files"}], [])
    assert {"op": "exports"} in result["outbound"] and {"op": "refresh"} in result["outbound"]


def test_listing_the_files_does_not_read_the_farm_again_once_it_has_one():
    rows = fleet_rows([{"id": 1, "name": "Test", "model_code": "C12"}], {1: {"connected": True}})
    fleet = {"kind": "fleet", "rows": rows, "read_at": 0}
    result = _page([{"message": fleet}, {"click": "list-files"}], [])
    assert {"op": "refresh"} not in result["outbound"]


def test_a_file_of_the_export_folder_is_sent_by_its_token_alone():
    # Owner, 2026-12-06: the export folder's send does one thing, the AutoQueue, and the server reads the model from
    # the file -- the page offers no target and no model, and names the file by its token only.
    files = {"kind": "exports", "rows": [{"token": "tok-1", "relative": "bracket.gcode.3mf", "size": 2048}]}
    steps = [{"message": files}, {"press": {"in": "files", "text": _say("tab.send")}}]
    result = _page(steps, ["target", "aq-model"])
    assert {"op": "send", "token": "tok-1"} in result["outbound"]
    assert result["read"]["target"]["values"] == [] and result["read"]["aq-model"]["placeholder"] == ""


def test_the_export_folder_is_saved_by_its_own_button_and_the_connections_save_leaves_it():
    steps = [
        {"message": _state(export_dir="C:\\exports")},
        {"set": "export", "value": "D:\\sliced"},
        {"click": "export-save"},
        {"click": "save"},
    ]
    result = _page(steps, [])
    saves = [m["edit"] for m in result["outbound"] if m.get("op") == "save_settings"]
    assert saves[0] == {"export_dir": "D:\\sliced"}
    assert "export_dir" not in saves[1]


@pytest.mark.parametrize("lang", ["en", "uk"])
def test_the_export_block_says_what_it_is_for(lang):
    read = _page([], ["exports-hint", "export-hint", "h-exports"], lang)["read"]
    assert read["exports-hint"]["texts"] == [_say("tab.exports_hint", lang)]
    assert read["export-hint"]["texts"] == [_say("tab.export_dir_hint", lang)]
    assert read["h-exports"]["texts"] == [_say("tab.exports", lang)]


def test_the_folders_save_is_said_beside_it_and_the_connections_beside_its_own():
    steps = [
        {"message": _state()},
        {"click": "export-save"},
        {"message": {**_state(), "saved": True, "recorded": True}},
    ]
    read = _page(steps, ["export-saved", "saved"])["read"]
    assert read["export-saved"]["hidden"] is False and read["export-saved"]["texts"] == [_say("tab.export_saved")]
    assert read["saved"]["texts"] == []


# -- the connection form: the key is a field, the certificate is explained ------------------------------------------


def _state(**settings):
    base = {"server_url": "http://127.0.0.1:8000", "api_key_set": False, "ca_pem": "", "headers": []}
    base.update(settings)
    return {"kind": "state", "held": [], "settings": base}


def _saved_edit(outbound):
    saves = [m for m in outbound if m.get("op") == "save_settings"]
    assert len(saves) == 1
    return saves[0]["edit"]


def test_the_key_field_is_always_there_and_says_what_pasting_does():
    # A person who found "A key is saved" could not see how to change it: the field hid behind a select's
    # "Keep the saved key". The field is shown, and its hint says that pasting replaces the saved key.
    read = _page([{"message": _state(api_key_set=True)}], ["key", "key-state", "key-remove"])["read"]
    assert read["key"]["hidden"] is False
    assert read["key"]["placeholder"] == _say("tab.api_key_placeholder_set")
    assert read["key-state"]["texts"] == [_say("tab.api_key_set")]
    assert read["key-remove"]["hidden"] is False


def test_with_no_key_saved_there_is_nothing_to_remove():
    read = _page([{"message": _state()}], ["key", "key-state", "key-remove"])["read"]
    assert read["key"]["placeholder"] == _say("tab.api_key_placeholder_unset")
    assert read["key-state"]["texts"] == [_say("tab.api_key_unset")]
    assert read["key-remove"]["hidden"] is True


def test_a_pasted_key_replaces_the_saved_one():
    steps = [{"message": _state(api_key_set=True)}, {"set": "key", "value": " bd_test_key "}, {"click": "save"}]
    result = _page(steps, ["key"])
    assert _saved_edit(result["outbound"])["api_key"] == {"action": "replace", "value": "bd_test_key"}
    assert result["read"]["key"]["value"] == ""  # the key does not stay in the page


def test_saving_with_the_field_empty_keeps_the_saved_key():
    steps = [{"message": _state(api_key_set=True)}, {"click": "save"}]
    assert _saved_edit(_page(steps, [])["outbound"])["api_key"] == {"action": "keep"}


def test_remove_then_save_clears_the_key_and_keep_it_undoes_the_remove():
    removed = _page(
        [{"message": _state(api_key_set=True)}, {"click": "key-remove"}, {"click": "save"}], ["key-state", "key-remove"]
    )
    assert _saved_edit(removed["outbound"])["api_key"] == {"action": "clear"}
    undone = _page(
        [{"message": _state(api_key_set=True)}, {"click": "key-remove"}, {"click": "key-remove"}, {"click": "save"}],
        ["key-state"],
    )
    assert _saved_edit(undone["outbound"])["api_key"] == {"action": "keep"}
    assert undone["read"]["key-state"]["texts"] == [_say("tab.api_key_set")]


def test_the_remove_is_announced_before_it_is_saved():
    read = _page([{"message": _state(api_key_set=True)}, {"click": "key-remove"}], ["key-state", "key-remove"])["read"]
    assert read["key-state"]["texts"] == [_say("tab.api_key_removing")]
    assert read["key-remove"]["texts"] == [_say("tab.key_keep")]


@pytest.mark.parametrize(
    "settings, shown",
    [({}, False), ({"ca_pem": "-----BEGIN CERTIFICATE-----"}, True), ({"headers": [{"name": "X-A"}]}, True)],
)
def test_the_advanced_settings_open_only_when_something_is_set_in_them(settings, shown):
    # The certificate field puzzled a person with a plain http server: it now sits under "Advanced", with its hint.
    read = _page([{"message": _state(**settings)}], ["advanced", "ca-hint"])["read"]
    assert read["advanced"]["open"] is shown
    assert read["ca-hint"]["texts"] == [_say("tab.ca_hint")]


@pytest.mark.parametrize(
    "url, ca, warned",
    [
        ("http://127.0.0.1:8000", "-----BEGIN CERTIFICATE-----", True),
        ("HTTP://127.0.0.1", "-----BEGIN CERTIFICATE-----", True),
        ("https://farm.example", "-----BEGIN CERTIFICATE-----", False),
        ("http://127.0.0.1:8000", "", False),
    ],
)
def test_a_certificate_beside_an_http_address_is_explained(url, ca, warned):
    read = _page([{"message": _state(server_url=url, ca_pem=ca)}], ["ca-http"])["read"]
    assert read["ca-http"]["hidden"] is (not warned)
    assert read["ca-http"]["texts"] == [_say("tab.ca_http")]


def test_the_certificate_note_follows_what_is_typed():
    steps = [{"message": _state(server_url="https://farm.example", ca_pem="-----BEGIN CERTIFICATE-----")}]
    assert _page(steps, ["ca-http"])["read"]["ca-http"]["hidden"] is True
    typed = steps + [{"set": "url", "value": "http://127.0.0.1:8000"}]
    assert _page(typed, ["ca-http"])["read"]["ca-http"]["hidden"] is False
    cleared = typed + [{"set": "ca", "value": ""}]
    assert _page(cleared, ["ca-http"])["read"]["ca-http"]["hidden"] is True


# -- the library folder and Send without the window ---------------------------------------------------------------

ROWS = [{"id": 3, "path": "Clients"}, {"id": 4, "path": "Clients / Acme"}]


def _folders(supported=True, connected=True, rows=ROWS):
    return {"kind": "folders", "supported": supported, "connected": connected, "server_id": "srv-1", "rows": rows}


def test_the_tab_asks_for_the_folders_with_its_state():
    outbound = _page([{"message": _state()}], [])["outbound"]
    assert {"op": "folders"} in outbound


def test_the_folder_list_has_the_root_and_this_servers_folder_chosen():
    steps = [{"message": _state(library_folders={"srv-1": 4, "other": 3})}, {"message": _folders()}]
    read = _page(steps, ["library-folder", "folder-note"])["read"]
    assert read["library-folder"]["values"] == ["", "3", "4"]
    assert read["library-folder"]["texts"] == [_say("tab.folder_root"), "Clients", "Clients / Acme"]
    assert read["library-folder"]["value"] == "4"
    assert read["library-folder"]["hidden"] is False and read["folder-note"]["hidden"] is True


def test_a_saved_folder_the_server_no_longer_lists_shows_the_root():
    steps = [{"message": _state(library_folders={"srv-1": 77})}, {"message": _folders()}]
    assert _page(steps, ["library-folder"])["read"]["library-folder"]["value"] == ""


@pytest.mark.parametrize(
    "message, note",
    [
        (_folders(supported=False), "tab.folder_unsupported"),
        (_folders(supported=False, connected=False), "tab.folder_offline"),
    ],
)
def test_without_folders_the_tab_says_why_and_hides_the_list(message, note):
    read = _page([{"message": _state()}, {"message": message}], ["library-folder", "folder-note"])["read"]
    assert read["library-folder"]["hidden"] is True
    assert read["folder-note"]["hidden"] is False and read["folder-note"]["texts"] == [_say(note)]


def test_the_send_switch_shows_what_is_saved():
    assert _page([{"message": _state(send_direct=True)}], ["send-direct"])["read"]["send-direct"]["checked"] is True
    assert _page([{"message": _state()}], ["send-direct"])["read"]["send-direct"]["checked"] is False


def _preferences(outbound):
    return [{k: v for k, v in m.items() if k != "op"} for m in outbound if m.get("op") == "preference"]


def test_the_switch_and_this_servers_folder_are_saved_the_moment_they_change():
    # The owner ticked the switch, did not press Save, and the window opened anyway (2026-12-05).
    steps = [
        {"message": _state(library_folders={"srv-1": 4})},
        {"message": _folders()},
        {"set": "library-folder", "value": "3"},
        {"tick": "send-direct", "value": True},
    ]
    assert _preferences(_page(steps, [])["outbound"]) == [
        {"library_folder": {"server_id": "srv-1", "folder_id": 3}},
        {"send_direct": True},
    ]


def test_the_root_is_saved_as_no_folder():
    steps = [
        {"message": _state(library_folders={"srv-1": 4})},
        {"message": _folders()},
        {"set": "library-folder", "value": ""},
    ]
    assert _preferences(_page(steps, [])["outbound"]) == [{"library_folder": {"server_id": "srv-1", "folder_id": None}}]


def test_save_carries_the_connection_fields_only():
    steps = [{"message": _state()}, {"message": _folders()}, {"tick": "send-direct", "value": True}, {"click": "save"}]
    edit = _saved_edit(_page(steps, [])["outbound"])
    assert "library_folder" not in edit and "send_direct" not in edit


def test_a_saved_preference_is_said_and_a_refused_one_goes_back_to_what_is_stored():
    saved = [
        {"message": _state()},
        {"tick": "send-direct", "value": True},
        {"message": {"kind": "preference", "saved": True, "send_direct": True, "library_folders": {}}},
    ]
    read = _page(saved, ["send-direct", "preference-note"])["read"]
    assert read["send-direct"]["checked"] is True
    assert read["preference-note"]["hidden"] is False and read["preference-note"]["texts"] == [
        _say("tab.preference_saved")
    ]
    refused = [
        {"message": _state(library_folders={"srv-1": 4})},
        {"message": _folders()},
        {"set": "library-folder", "value": "3"},
        {"message": {"kind": "preference", "saved": False, "send_direct": False, "library_folders": {"srv-1": 4}}},
    ]
    read = _page(refused, ["library-folder", "preference-note"])["read"]
    assert read["library-folder"]["value"] == "4"
    assert read["preference-note"]["texts"] == [_say("tab.preference_failed")]


# -- deleting files of the export folder ---------------------------------------------------------------------------

FILES = [
    {"token": "tok-a", "relative": "a.3mf", "size": 2048, "modified": 0},
    {"token": "tok-b", "relative": "b.3mf", "size": 4096, "modified": 0},
]


def _exports(rows=FILES):
    return {"kind": "exports", "rows": rows}


def _deletes(outbound):
    return [m for m in outbound if m.get("op") == "export_delete"]


def test_a_file_is_deleted_only_after_the_second_click():
    asked = _page([{"message": _exports()}, {"press": {"in": "files", "text": _say("tab.delete"), "nth": 1}}], [])
    assert _deletes(asked["outbound"]) == []  # the first click only asks
    steps = [
        {"message": _exports()},
        {"press": {"in": "files", "text": _say("tab.delete"), "nth": 1}},
        {"press": {"in": "files", "text": _say("tab.delete_yes")}},
    ]
    assert _deletes(_page(steps, [])["outbound"]) == [{"op": "export_delete", "tokens": ["tok-b"]}]


def test_no_puts_the_delete_button_back_and_deletes_nothing():
    steps = [
        {"message": _exports()},
        {"press": {"in": "files", "text": _say("tab.delete")}},
        {"press": {"in": "files", "text": _say("tab.delete_no")}},
    ]
    result = _page(steps, ["files"])
    assert _deletes(result["outbound"]) == []
    shown = result["read"]["files"]["shown"]
    assert shown.count(_say("tab.delete")) == 2 and _say("tab.delete_yes") not in shown


def test_clearing_asks_once_with_the_count_then_deletes_every_listed_file():
    asked = _page([{"message": _exports()}, {"click": "clear-files"}], ["clear-ask", "clear-q"])
    assert asked["read"]["clear-ask"]["hidden"] is False
    assert asked["read"]["clear-q"]["texts"] == [_say("tab.clear_confirm").replace("{count}", "2")]
    assert _deletes(asked["outbound"]) == []
    done = _page([{"message": _exports()}, {"click": "clear-files"}, {"click": "clear-yes"}], ["clear-ask"])
    assert _deletes(done["outbound"]) == [{"op": "export_delete", "tokens": ["tok-a", "tok-b"]}]
    assert done["read"]["clear-ask"]["hidden"] is True


def test_clearing_is_offered_with_its_hint_only_when_there_are_files():
    shown = _page([{"message": _exports()}], ["clear-files", "delete-hint"])["read"]
    assert shown["clear-files"]["hidden"] is False and shown["delete-hint"]["hidden"] is False
    assert shown["delete-hint"]["texts"] == [_say("tab.delete_hint")]
    empty = _page([{"message": _exports([])}], ["clear-files", "delete-hint"])["read"]
    assert empty["clear-files"]["hidden"] is True and empty["delete-hint"]["hidden"] is True


@pytest.mark.parametrize(
    "answer, lines",
    [
        ({"deleted": 2, "skipped": 0, "refused": None}, [("tab.deleted", {"count": "2"})]),
        (
            {"deleted": 1, "skipped": 1, "refused": None},
            [("tab.deleted", {"count": "1"}), ("tab.delete_skipped", {"count": "1"})],
        ),
        (
            {"deleted": 0, "skipped": 0, "refused": "a.3mf"},
            [("tab.deleted", {"count": "0"}), ("tab.delete_refused", {"file": "a.3mf"})],
        ),
    ],
)
def test_the_outcome_of_a_delete_is_told(answer, lines):
    read = _page([{"message": _exports()}, {"message": {"kind": "export_deleted", **answer}}], ["files-note"])["read"]
    expected = []
    for key, values in lines:
        sentence = _say(key)
        for name, value in values.items():
            sentence = sentence.replace("{" + name + "}", value)
        expected.append(sentence)
    assert read["files-note"]["hidden"] is False
    assert read["files-note"]["texts"] == [" ".join(expected)]
