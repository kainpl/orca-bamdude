"""The only module that imports ``orca``: registration, the permission request, the two capabilities.

Host spec r2.3.2 §4–§5. Everything here is a thin delegation to host-independent modules; a decision lives there.

Import and ``register_capabilities()`` run without the plugin's audit context, so this module reads its install
facts, the stored base and its own state from disk at import (run 1), writes the load marker (§4.1 ⟨R23-B2⟩) and
builds the one permission request. ``on_load`` is audited: storage is taken there and the marker completed. Names
follow what the probe proved on the real host (RF-1): the agent capability is ``BamDudePrinter`` and ``AgentInfo.id``
equals it, so a preset's ``printer_agent`` finds it; the tab is a separate capability named ``BamDude``.
"""

from __future__ import annotations

import base64
import encodings.cp437  # noqa: F401 -- lazy stdlib codecs are imported at load, not under audit later (§4.3)
import encodings.idna  # noqa: F401
import json
import os
import subprocess
import sys
import threading
import uuid
from pathlib import PurePath

import orca

from . import __version__, choice_window, control, exports, jobs, locking, permits, recovery, submit, tab, ui
from .config import ConfigError
from .journal import Journal
from .service import Runtime
from .settings import apply_edit, dashboard_url, effective, parse_base, user_targets
from .transport import HttpError, TransportError

AGENT_CAPABILITY = "BamDudePrinter"
AGENT_NAME = "BamDude"
PAGE_CAPABILITY = "BamDude"
RELAY_ORIGIN = "http://127.0.0.1"
WHEEL_KEY = "orca_bamdude_any"  # a local install's key: the fixed wheel name (tools/build_wheel.py)
PACKAGE = __name__.split(".")[0]
OK, ERR, ERR_NOT_SUPPORTED = 0, -1, -7010
NOTIFICATION_LEVELS = {"Regular": "RegularNotificationLevel", "Warning": "WarningNotificationLevel"}


def install_facts(module_file: str) -> dict:
    """Where OrcaSlicer unpacked us. A local wheel: ``<data_dir>/orca_plugins/<key>.whl/__whl_extracted__/<package>/``,
    the key being the install folder without ``.whl``. One installed from Orca Cloud's Plugin Hub:
    ``<data_dir>/orca_plugins/_subscribed/<user>/<uuid>/__whl_extracted__/<package>/``, the key being the UUID
    (v2.5.3 ``plugin_loader::install_plugin``). An unexpected layout leaves them unknown, never guessed.
    """
    parts = PurePath(os.path.abspath(module_file)).parts
    facts = {"data_dir": None, "plugin_key": None, "cloud_user": None}
    if "__whl_extracted__" not in parts:
        return facts
    index = len(parts) - 1 - parts[::-1].index("__whl_extracted__")
    if index >= 5 and parts[index - 3] == "_subscribed" and parts[index - 4] == "orca_plugins":
        facts["data_dir"] = str(PurePath(*parts[: index - 4]))
        facts["plugin_key"], facts["cloud_user"] = parts[index - 1], parts[index - 2]
        return facts
    if index < 3 or parts[index - 2] != "orca_plugins":
        return facts
    folder = parts[index - 1]
    facts["data_dir"] = str(PurePath(*parts[: index - 2]))
    facts["plugin_key"] = folder[:-4] if folder.lower().endswith(".whl") else folder
    return facts


def storage_path(facts: dict) -> str | None:
    """The folder ``PluginManager::get_storage_dir`` gives this installation."""
    if not facts["data_dir"] or not facts["plugin_key"]:
        return None
    data = os.path.join(facts["data_dir"], "orca_plugins", "plugin_data")
    if facts.get("cloud_user"):
        return os.path.join(data, "_subscribed", facts["cloud_user"], facts["plugin_key"])
    return os.path.join(data, facts["plugin_key"])


def other_installations(facts: dict) -> frozenset:
    """The keys of this plugin's other installations: the wheel's fixed key, and each Plugin Hub install whose
    folder holds this package. Read at import, outside the audit; an entry another plugin saved under our
    capability's name is none of them (commit security review, 2026-12-05).
    """
    if not facts["data_dir"] or not facts["plugin_key"]:
        return frozenset()
    keys = {WHEEL_KEY}
    subscribed = os.path.join(facts["data_dir"], "orca_plugins", "_subscribed")
    try:
        for user in os.listdir(subscribed):
            for key in os.listdir(os.path.join(subscribed, user)):
                if os.path.isdir(os.path.join(subscribed, user, key, "__whl_extracted__", PACKAGE)):
                    keys.add(key)
    except OSError:
        pass
    return frozenset(keys - {facts["plugin_key"]})


def _agent_entries(facts: dict) -> list:
    """The agent's entries in ``orca_plugins/config.json``, read as a file (no API exists before ``on_load``)."""
    if not facts["data_dir"] or not facts["plugin_key"]:
        return []
    try:
        # OrcaSlicer (or a second one closing down) may be replacing the file: a sharing violation is waited out.
        root = json.loads(locking.read_text(os.path.join(facts["data_dir"], "orca_plugins", "config.json")))
    except (OSError, ValueError):
        return []
    entries = root.get("config") if isinstance(root, dict) else None
    return [
        entry
        for entry in (entries if isinstance(entries, list) else [])
        if isinstance(entry, dict) and entry.get("capability") == AGENT_CAPABILITY
    ]


def read_base(facts: dict) -> dict | None:
    """This installation's own base entry, or ``None``."""
    for entry in _agent_entries(facts):
        if entry.get("plugin_key") == facts["plugin_key"]:
            return _object(entry.get("cap_config"))
    return None


def offered_base(facts: dict) -> tuple:
    """Another installation's settings offered to this one while its own name no server: ``(config, key)``, or
    ``(None, None)``. A local wheel and a Plugin Hub install have different keys, so switching between them would
    otherwise start with no settings. Only this plugin's installations (``OTHER_INSTALLS``), the one saved last of
    those that name a server; nothing of theirs applies until the person uses them in the tab (owner, 2026-12-05).
    """
    own = read_base(facts)
    if isinstance(own, dict) and own.get("server_url") or own == "not_an_object":
        return None, None
    for entry in reversed(_agent_entries(facts)):
        config = _object(entry.get("cap_config"))
        if entry.get("plugin_key") in OTHER_INSTALLS and isinstance(config, dict) and config.get("server_url"):
            return config, entry["plugin_key"]
    return None, None


def _object(stored):
    """A config value stored as an object or as a JSON string; anything else is not an object."""
    if isinstance(stored, str):
        try:
            stored = json.loads(stored) if stored.strip() else {}
        except ValueError:
            return "not_an_object"
    return stored


def temp_model_tree() -> str:
    """OrcaSlicer's per-user temp model tree (``per_user_temp_dir`` + ``orcaslicer_model``), as P0 confirmed."""
    names, fallback = ("TMP", "TEMP", "USERPROFILE"), os.environ.get("WINDIR", "C:\\Windows")
    if os.name != "nt":
        names, fallback = ("TMPDIR", "TMP", "TEMP"), "/tmp"
    root = next((os.environ[n] for n in names if os.environ.get(n)), fallback).rstrip("/\\")
    if os.name != "nt":
        root = os.path.join(root, f"orcaslicer_{os.getuid()}")
    return os.path.join(root, "orcaslicer_model")


def permission_request(user: set[str]) -> dict:
    """The one request: the fixed targets, always, plus the user targets this load may ask for."""
    network = {RELAY_ORIGIN} | {t.split(":", 1)[1] for t in user if t.startswith("network:")}
    fs_read = [os.path.join(temp_model_tree(), "*")]
    fs_read += sorted(os.path.join(t.split(":", 1)[1], "*") for t in user if t.startswith("fs_read:"))
    process = sorted(t.split(":", 1)[1] for t in user if t.startswith("process:"))
    return {"threading": True, "fs_read": fs_read, "network": sorted(network), "process": process}


def _begin(facts: dict, storage: str | None, load_id: str) -> tuple[set[str], dict]:
    base = parse_base(read_base(facts) or {})
    current = user_targets(base, effective(base, None))
    if storage is None:
        return current, {"previous_load": None, "held_now": []}
    out: dict = {}

    def change(state):
        state, out["requested"], out["decision"] = permits.begin_load(state, load_id, current)
        return state

    try:
        # The one deliberate repair of an unreadable state: its holds are lost, so at worst one refusal repeats; every
        # later write refuses such a state instead (H1 fix3 review F1-R2).
        permits.update_state(storage, change, repair=True, on_repair=lambda: out.update(repaired=True))
    except OSError:
        return current, {"previous_load": None, "held_now": [], "state_error": True}
    if out.get("repaired"):
        out["decision"]["state_repaired"] = True
    return out["requested"], out["decision"]


def _push(level, text, hyper_text, on_click):
    ui = orca.host.ui
    value = getattr(ui.NotificationLevel, NOTIFICATION_LEVELS.get(level, level))
    ui.push_notification(value, text, hyper_text, on_click)


INSTALL = install_facts(__file__)
OTHER_INSTALLS = other_installations(INSTALL)
LOAD_ID = uuid.uuid4().hex
_STORAGE = storage_path(INSTALL)
_REQUESTED, _DECISION = _begin(INSTALL, _STORAGE, LOAD_ID)
REQUEST = permission_request(_REQUESTED)
RUNTIME = Runtime(_push, _STORAGE, LOAD_ID, requested=_REQUESTED, decision=_DECISION)
_capabilities: dict = {}


def _preset_override():
    """The edited printer preset's override for our agent: ``(override, preset name, error)``.

    Three states, never confused (H1 review R1): no override (``None`` with no error) -- base applies; an override
    read; or an override that could not be read -- an unreadable or malformed envelope, a preset that cannot be read,
    an entry of ours whose config is not an object. The last refuses the connection: falling back to base could send
    the key to the global server when the preset meant another one. Called on the UI thread only (R3): the preset
    bundle is OrcaSlicer's live object.
    """
    try:
        preset = orca.host.preset_bundle().printers.get_edited_preset()
        raw = preset.config_value("printer_plugin_config_overrides")
        name = getattr(preset, "name", None)
    except Exception:  # noqa: BLE001 -- we cannot tell whether an override exists
        return None, None, "unreadable"
    if raw is None or raw == "":
        return None, name, None
    if not isinstance(raw, str):
        return None, name, "unreadable"
    try:
        entries = json.loads(raw)
    except ValueError:
        return None, name, "unreadable"
    if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
        return None, name, "unreadable"
    ours = [entry for entry in entries if entry.get("capability") == AGENT_CAPABILITY]
    for entry in ours:
        if entry.get("plugin_key") == INSTALL["plugin_key"]:
            config = _object(entry.get("cap_config"))
            if not isinstance(config, dict):
                return None, name, "not_an_object"
            return config, name, None
    # None of this installation's own: the last one another installation of this plugin saved for the preset, if it
    # names a server (a local wheel and a Plugin Hub install have different keys; the preset names the agent, not
    # the key) -- falling back to base there could send the key to the global server. Never another plugin's.
    for entry in reversed(ours):
        config = _object(entry.get("cap_config"))
        if entry.get("plugin_key") in OTHER_INSTALLS and isinstance(config, dict) and config.get("server_url"):
            return config, name, None
    return None, name, None


def refresh_settings():
    """Read base, the preset's override and the UI language, and freeze them. UI thread only (§4.3, H1 review R3)."""
    try:
        info = orca.host.app_info()
        RUNTIME.set_language(info.get("language"))
        RUNTIME.set_host_version(info.get("version"))
    except Exception:  # noqa: BLE001 -- English is said instead, and nothing is sent
        pass
    _say_offer()
    override, preset_name, error = _preset_override()
    return RUNTIME.apply_settings(read_base(INSTALL) or {}, override, preset_name, override_error=error)


_OFFER = {"said": False, "declined": False}  # this start's: an offer is said once and comes back at the next start


def _offer() -> dict | None:
    """The settings offered now (``offered_base``), unless the person declined them at this start."""
    config = offered_base(INSTALL)[0]
    return None if _OFFER["declined"] else config


def _say_offer() -> None:
    """Point the person at the tab once a start when another installation's settings are offered there."""
    config = None if _OFFER["said"] else _offer()
    if config is not None:
        _OFFER["said"] = True
        RUNTIME.notify("Regular", RUNTIME.say("config.offered").replace("{server}", str(config["server_url"])))


def _view() -> dict:
    """What the tab is told: the runtime's view, plus the server of the settings offered -- never their key."""
    config = _offer()
    return {**RUNTIME.view(), **({"offer": {"server_url": config["server_url"]}} if config is not None else {})}


def _reason(outcome: submit.Outcome) -> str:
    """The refusal in words: the server's own sentence when it gave one, else the plugin's for the code."""
    if outcome.message:
        return outcome.message
    text = RUNTIME.say(f"reason.{outcome.code}")
    return text if text != f"reason.{outcome.code}" else RUNTIME.say("reason.generic").replace("{code}", outcome.code)


def announce(outcome: submit.Outcome, name: str, target_name: str) -> None:
    """The send's own notification (§6.2 step 11, §9.4): Orca's dialog says nothing true about a farm."""
    folder = None
    if outcome.result == "accepted" and outcome.code == "library":
        key, folder = submit.library_notice(outcome.answer)
        level = "Warning" if key == "send.library_fallback" else "Regular"
    elif outcome.result == "accepted" and outcome.code == "queued":
        key, level = "send.queued", "Regular"
    elif outcome.result == "accepted":
        key, level = "send.partial", "Warning"
    elif outcome.result == "cancelled":
        key, level = "send.cancelled", "Regular"
    elif outcome.result == "unknown":
        key, level = "send.unknown", "Warning"
    else:
        key, level = "send.refused", "Warning"
    fields = {"result": outcome.result, "code": outcome.code, "file": name, "printer": target_name or None}
    # Why a local step failed (the journal, the copy): the log's own fields, never shown and never a message.
    fields.update((key, value) for key, value in (outcome.failure or {}).items() if key not in fields)
    RUNTIME.log.write("send", **fields)
    text = RUNTIME.say(key).replace("{file}", name).replace("{target}", target_name)
    text = text.replace("{folder}", folder or RUNTIME.say("send.root"))
    RUNTIME.notify(level, text.replace("{reason}", _reason(outcome)))
    if outcome.result in ("accepted", "unknown"):
        RUNTIME.track()  # its milestones are followed from now on (§9)


def _library_folders(client, capabilities):
    """The folders the window offers: ``(id, path)`` pairs, or ``None`` for a server that files into none. A list the
    server did not give is the root alone -- the person can still send."""
    if not capabilities.allows("library_folders"):
        return None
    try:
        return _folder_pairs(client.folders())
    except (HttpError, TransportError):
        return ()


def _folder_pairs(rows) -> tuple:
    """The server's folder rows as ``(id, path)``; a row without a number is not offered."""
    return tuple(
        (row["id"], str(row.get("path") or row.get("name") or row["id"]))
        for row in rows
        if isinstance(row.get("id"), int) and not isinstance(row.get("id"), bool)
    )


def _chooser(kind: str, client, capabilities, cancel, target_name: str):
    """How a send's choice is made (plugin thread): Orca's Send with the tab's switch on puts the file in the library
    without the window; everything else asks the person in it. The library folder is this server's default."""
    snapshot = RUNTIME.snapshot
    base = snapshot.base if snapshot is not None else None
    default = base.library_folders.get(capabilities.server_id) if base is not None else None
    if not capabilities.allows("library_folders"):
        default = None

    def choose(offer):
        if kind == "send" and base is not None and base.send_direct:
            return submit.Choice("library_only", (), folder_id=default)
        return choice_window.ask(
            offer,
            orca.host.ui.create_window,
            orca.host.ui.WINDOW_MODAL,
            RUNTIME,
            RUNTIME.say,
            cancel,
            target_name=target_name,
            folders=_library_folders(client, capabilities),
            default_folder=default,
        )

    return choose


def send_job(kind: str, params, update_fn, cancel_fn) -> int:
    """One of Orca's Print or Send, on the host's job thread: everything that reads, copies or asks the farm runs on
    a plugin thread (``jobs``); this thread decides only what is known now and polls (spec r2 §4.3, §6.2)."""
    name = str(getattr(params, "project_name", "") or "plate")
    token = RUNTIME.admit("send")
    if token is None:
        return ERR  # the plugin is unloading
    context = RUNTIME.fleet.job_context(str(getattr(params, "dev_id", "")))
    refusal = None
    if isinstance(context, str):
        refusal = submit.Outcome("refused", context)
    elif RUNTIME.storage is None:
        refusal = submit.Outcome("refused", "disk_error")
    options, warnings = {}, ()
    if refusal is None and kind == "print":
        try:
            options, warnings = submit.options_from_params(params)
        except submit.OptionError as exc:
            message = RUNTIME.say("reason.option").replace("{option}", RUNTIME.say(f"option.{exc.option}"))
            refusal = submit.Outcome("refused", "option", message)
    if refusal is not None:
        RUNTIME.release(token)
        announce(refusal, name, "")
        return jobs.FAILED
    device, client, capabilities, status = context
    target = submit.Target.printer(device.printer_id, device.identity)
    source, plate_index = str(getattr(params, "filename", "")), int(getattr(params, "plate_index", 0) or 0)
    if kind == "print":
        try:
            pins = submit.pinned_mapping(params, status)
        except submit.FilamentError:
            pins, warnings = None, (*warnings, "filament_unconfirmed")  # offered as BamDude's choice, and said so
        request = submit.Request.native_print(
            source, name, target, plate_index=plate_index, options=options, warnings=warnings, pins=pins
        )
    else:
        request = submit.Request.native_send(source, name, target, plate_index=plate_index)
    storage = RUNTIME.storage

    def work(cancel, report):
        try:
            outcome = submit.send(
                request,
                client=client,
                capabilities=capabilities,
                journal=Journal(storage, capabilities.namespace),
                staging_dir=os.path.join(storage, "staging"),
                gate=RUNTIME.upload_gate,
                cancel=cancel,
                choose=_chooser(kind, client, capabilities, cancel, device.name),
                host_writable=RUNTIME.host_writable,
                progress=report,
            )
            announce(outcome, name, device.name)
            return outcome
        except Exception as exc:
            RUNTIME.log.failure("send_broke", exc, file=name, printer=device.name)
            raise
        finally:
            RUNTIME.release(token)

    return jobs.run_for_host(jobs.Job(work), update_fn, cancel_fn, RUNTIME.say)


def list_exports() -> list:
    """The export folder's plates with their one-time tokens (spec r2 §8.4). It reads the folder: a plugin thread's
    call, never the UI thread's. The folder is the settings', so it is listed before any read has learnt the server's
    capabilities."""
    connection = RUNTIME.fleet.connection()
    if connection is None:
        return []
    snapshot = connection[1]
    root = snapshot.base.export_dir
    return RUNTIME.exports.list(root, generation=snapshot.generation) if root else []


def manual_send(token: str, target: submit.Target, target_name: str) -> bool:
    """The tab's send of one export-folder file (spec r2 §8.4), from the UI thread: it decides what is known now and
    returns at once; the token, the copy, the window and the farm are a plugin thread's."""
    context = RUNTIME.fleet.send_context()
    if context is None:
        announce(submit.Outcome("refused", "setup"), "", target_name)
        return False
    client, capabilities, snapshot = context
    root, storage = snapshot.base.export_dir or "", RUNTIME.storage
    admitted = RUNTIME.admit("send")
    if admitted is None:
        return False

    def work(cancel, report):
        name = ""
        try:
            try:
                path = RUNTIME.exports.resolve(token, root, snapshot.generation)
            except exports.ExportError as exc:
                name = os.path.basename(exc.relative or "")
                outcome = submit.Outcome("refused", f"export_{exc.code}")
            else:
                name = os.path.basename(path)
                outcome = submit.send(
                    submit.Request.manual(path, name, target),
                    client=client,
                    capabilities=capabilities,
                    journal=Journal(storage, capabilities.namespace),
                    staging_dir=os.path.join(storage, "staging"),
                    gate=RUNTIME.upload_gate,
                    cancel=cancel,
                    choose=_chooser("manual", client, capabilities, cancel, target_name),
                    host_writable=RUNTIME.host_writable,
                    progress=report,
                )
            announce(outcome, name or RUNTIME.say("export.file"), target_name)
            return outcome
        except Exception as exc:
            RUNTIME.log.failure("send_broke", exc, file=name or None, printer=target_name)
            raise
        finally:
            RUNTIME.release(admitted)

    jobs.Job(work, name="bamdude-manual-send").start()
    return True


def _ui_entry():
    """A UI entry of the agent: the snapshot is taken here and the fleet's thread starts at the first one."""
    refresh_settings()
    RUNTIME.start_fleet()


def _take_storage() -> None:
    """``on_load`` is audited: the host's storage folder is taken once here (RF-8)."""
    try:
        storage = orca.host.plugin.storage()
    except Exception:  # noqa: BLE001 -- without storage the plugin keeps no state, it does not stop
        return
    RUNTIME.adopt_storage(storage)


class BamDudeAgent(orca.printer_agent.PrinterAgentBase):
    """The printer agent: discovery, connection, reports and the camera through the Runtime's fleet (§5); jobs come
    in H3. Every method returns at once on the UI thread -- what needs the farm is answered by the fleet's thread
    through the callbacks the host handed over."""

    def __init__(self):
        super().__init__()
        self._selected = ""

    def get_name(self):
        return AGENT_CAPABILITY

    def get_agent_info(self):
        return orca.printer_agent.AgentInfo(AGENT_CAPABILITY, AGENT_NAME, __version__, "Send plates to a BamDude farm")

    def get_default_config(self):
        return {}

    def has_config_ui(self):
        return True

    def get_config_ui(self):
        """One page for the Plugins dialog and a preset's Capabilities (§8.1 ⟨R23-A1⟩), in OrcaSlicer's language."""
        return ui.config_ui(RUNTIME.say, held=bool(RUNTIME.held()))

    def on_load(self):
        # OrcaSlicer's load thread, not the UI thread: no preset is read here; the first UI entry takes the snapshot,
        # and until then there is no connection (H1 review R3).
        _capabilities["agent"] = self
        RUNTIME.attach("agent")
        _take_storage()
        RUNTIME.loaded()

    def on_unload(self):
        _capabilities.pop("agent", None)
        RUNTIME.detach("agent")

    def on_lifecycle_event(self, event, ctx):
        if str(getattr(event, "name", event)).endswith(("PresetSelected", "PresetSaved")):
            refresh_settings()

    # -- devices (§5.1-§5.3) ---------------------------------------------------------------------------------------
    def connect_printer(self, params):
        """UI thread (``DeviceManager::set_selected_machine``): the answer follows as ``local_connect``."""
        _ui_entry()
        return RUNTIME.fleet.connect(getattr(params, "dev_id", "") or "", getattr(params, "password", "") or "")

    def disconnect_printer(self):
        return RUNTIME.fleet.disconnect()

    def send_message(self, dev_id, json_str, qos, flag):
        return RUNTIME.fleet.command(dev_id, json_str)

    def send_message_to_printer(self, dev_id, json_str, qos, flag):
        return RUNTIME.fleet.command(dev_id, json_str)

    # -- the Device tab's controls that are the agent's own (rc IPrinterAgent.hpp, overridable through the
    # trampoline's ORCA_PY_AGENT_OVERRIDE_DEFAULT): the default builds gcode and sends it through send_message; an
    # override gets the values and asks BamDude's door. The rest keep the default: xyz_abs and auto_leveling build
    # gcode no door takes (and no StatusPanel button binds them), select_tray and start_camera refuse.
    def command_go_home(self, dev_id, is_printing, supports_mqtt_homing, sequence_id, lan_mode):
        return RUNTIME.fleet.control(dev_id, control.go_home())

    def command_set_bed(self, dev_id, temp, supports_mqtt_bed_ctrl, sequence_id, lan_mode):
        return RUNTIME.fleet.control(dev_id, control.set_bed(temp))

    def command_set_nozzle(self, dev_id, temp, sequence_id, lan_mode):
        return RUNTIME.fleet.control(dev_id, control.set_nozzle(temp))

    def command_axis_control(
        self, dev_id, axis, unit, input_val, speed, is_core_xy, supports_mqtt_axis_control, sequence_id, lan_mode
    ):
        request = control.axis_control(axis, unit, input_val)
        return RUNTIME.fleet.control(dev_id, request) if request is not None else ERR_NOT_SUPPORTED

    def command_ams_refresh_rfid(self, dev_id, ams_id, slot_id, sequence_id, lan_mode):
        return RUNTIME.fleet.control(dev_id, control.refresh_rfid(ams_id, slot_id))

    def command_ams_calibrate(self, dev_id, ams_id, sequence_id, lan_mode):
        return RUNTIME.fleet.control(dev_id, control.ams_calibrate(ams_id))

    def start_discovery(self, start, sending):
        if start:  # UI thread, after an agent switch: the first point a snapshot may be taken
            _ui_entry()
            RUNTIME.fleet.discover()
        return True

    def get_camera_stream_mode(self):
        return orca.printer_agent.CameraStreamMode.HTTP

    def get_camera_url(self):
        return RUNTIME.fleet.camera_url()

    def bind_detect(self, dev_ip, sec_link, detect):
        return ERR_NOT_SUPPORTED

    def get_user_selected_machine(self):
        return self._selected

    def set_user_selected_machine(self, dev_id):
        if dev_id:  # the host also calls it with "" every few seconds; that is not a deselect (P0)
            self._selected = dev_id
        return OK

    def start_send_gcode_to_sdcard(self, params, update_fn, cancel_fn, wait_fn):
        if getattr(params, "project_name", "") == "verify_job":  # the access-code check: no I/O (§6.1)
            return OK
        return send_job("send", params, update_fn, cancel_fn)

    def start_local_print(self, params, update_fn, cancel_fn):
        """Orca's Print to a LAN printer (rc PrintJob::process, after verify_job) -- the path BamDude's devices take."""
        return send_job("print", params, update_fn, cancel_fn)

    def start_print(self, params, update_fn, cancel_fn, wait_fn):
        return ERR

    def start_local_print_with_record(self, params, update_fn, cancel_fn, wait_fn):
        return ERR

    def start_sdcard_print(self, params, update_fn, cancel_fn):
        return ERR_NOT_SUPPORTED

    def check_cert(self):
        return OK

    def ping_bind(self, ping_code):
        return ERR_NOT_SUPPORTED

    def bind(self, dev_ip, dev_id, dev_model, sec_link, timezone, improved, update_fn):
        return ERR_NOT_SUPPORTED

    def unbind(self, dev_id):
        return ERR_NOT_SUPPORTED

    # -- the host's callbacks: kept, called by the fleet from its thread (the host re-posts each) ---------------------
    def set_server_callback(self, fn):
        RUNTIME.callbacks.set("server_error", fn)
        return OK

    def set_on_ssdp_msg_fn(self, fn):
        RUNTIME.callbacks.set("ssdp", fn)
        return OK

    def set_on_printer_connected_fn(self, fn):
        RUNTIME.callbacks.set("printer_connected", fn)
        return OK

    def set_on_subscribe_failure_fn(self, fn):
        RUNTIME.callbacks.set("subscribe_failure", fn)
        return OK

    def set_on_message_fn(self, fn):
        RUNTIME.callbacks.set("message", fn)
        return OK

    def set_on_user_message_fn(self, fn):
        RUNTIME.callbacks.set("user_message", fn)
        return OK

    def set_on_local_connect_fn(self, fn):
        RUNTIME.callbacks.set("local_connect", fn)
        return OK

    def set_on_local_message_fn(self, fn):
        RUNTIME.callbacks.set("local_message", fn)
        return OK

    def set_queue_on_main_fn(self, fn):
        RUNTIME.callbacks.set("queue_on_main", fn)
        return OK


class BamDudePage(orca.pages.PagesPluginCapabilityBase):
    """The tab (§8). ``on_message`` runs on the UI thread and answers at once (§4.3); its page is ``ui.render``."""

    def get_name(self):
        return PAGE_CAPABILITY

    def get_icon(self):
        """The tab's icon: an absolute path, which rc's ``Slic3r::var`` takes as it is when the file exists; the
        extension is dropped and the SVG loaded at 20 px (``PluginPages.cpp``). The mark carries its own dark tile,
        so it reads on both themes."""
        return os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "bamdude.svg")

    def get_ui(self):
        """The tab's page in OrcaSlicer's language (UI thread, at every (re)load)."""
        refresh_settings()
        return ui.render(RUNTIME.say)

    def get_default_config(self):
        return {}

    def has_config_ui(self):
        return False

    def on_load(self):
        _capabilities["page"] = self
        RUNTIME.fleet.on_view = lambda view: self._post("fleet", **view)
        RUNTIME.on_tracking_change = self._history  # read on a plugin thread, posted to the page
        RUNTIME.attach("page")

    def on_unload(self):
        _capabilities.pop("page", None)
        RUNTIME.fleet.on_view = None
        RUNTIME.on_tracking_change = None
        RUNTIME.detach("page")

    def _post(self, kind: str, **data):
        try:
            self.post_message({"kind": kind, **data})
        except Exception:  # noqa: BLE001 -- a page that is gone loses the message (§4.3)
            pass

    def on_message(self, data):
        """UI thread: read, decide, queue -- never wait for the state file (H1 review R4). An explicit retry is
        reported as recorded only once the state writer has written it."""
        op = data.get("op") if isinstance(data, dict) else None
        handler = self._HANDLERS.get(op)
        if handler is not None:
            handler(self, data)

    # -- the handlers: the UI thread decides and queues; reads and the farm are a plugin thread's (§4.3) ------------

    def _state(self, data=None):
        refresh_settings()
        self._post("state", **_view())

    def _ready(self, data):
        _ui_entry()
        self._post("state", **_view())
        self._post("live", on=RUNTIME.live.on)

    def _live(self, data):
        """The person's switch: kept for the next start (a write of a few bytes into the plugin's own storage)."""
        RUNTIME.live.switch(bool(data.get("on")))
        self._post("live", on=RUNTIME.live.on)

    def _visibility(self, data):
        RUNTIME.live.visibility(hidden=bool(data.get("hidden")))

    def _refresh(self, data):
        _ui_entry()
        RUNTIME.fleet.refresh_view()

    def _test(self, data):
        refresh_settings()
        snapshot = RUNTIME.snapshot
        connection = snapshot.connection if snapshot is not None else None
        blocked = snapshot.blocked if snapshot is not None else "missing"
        _background("test", lambda: self._post("test", steps=tab.check_connection(connection, blocked=blocked)))

    def _history(self, data=None):
        context, storage = RUNTIME.fleet.send_context(), RUNTIME.storage
        if context is None or storage is None:
            self._post("history", rows=[], connected=False)
            return
        namespace = context[1].namespace

        writable = RUNTIME.host_writable

        def run():
            rows = tab.history_rows(Journal(storage, namespace), storage, writable=writable)
            self._post("history", rows=rows, connected=True, writable=writable, paused=RUNTIME.tracker.paused)

        _background("history", run)

    def _history_action(self, data):
        context, storage = RUNTIME.fleet.send_context(), RUNTIME.storage
        action, operation_id = data.get("action"), str(data.get("operation_id") or "")
        if context is None or storage is None or action not in ("reconcile", "resume", "cancel", "send_as_new"):
            self._post("error", op="history_action", code="setup" if context is None else "action")
            return
        if action in tab.WRITERS and not RUNTIME.host_writable:
            self._post("error", op="history_action", code="host_version")  # spec r2 §10 (H4 review R4)
            return
        client, capabilities, _snapshot = context
        confirmed = data.get("confirmed") is True
        writable = RUNTIME.host_writable

        def run():
            journal = Journal(storage, capabilities.namespace)
            record = next((r for r in journal.records() if r.operation_id == operation_id), None)
            if record is None:
                self._post("error", op="history_action", code="record_unknown")
                return
            if action == "send_as_new":
                outcome = recovery.send_as_new(record, client, capabilities, journal, confirmed=confirmed)
            else:
                outcome = getattr(recovery, action)(record, client, capabilities, journal)
            announce(outcome, record.filename, "")
            rows = tab.history_rows(journal, storage, writable=writable)
            self._post("history", rows=rows, connected=True, writable=writable, paused=RUNTIME.tracker.paused)

        _background("history", run)

    def _exports(self, data):
        def run():
            rows = [
                {"token": item.token, "relative": item.relative, "size": item.size, "modified": item.modified}
                for item in list_exports()
            ]
            self._post("exports", rows=rows)

        _background("exports", run)

    def _export_delete(self, data):
        """Deletes listed export-folder files by their tokens -- never a path the page names. On the UI thread on
        purpose: OrcaSlicer asks before each delete outside its own folders, a question it can put only from there
        (off it the delete is just refused), and an answer it never remembers. A No stops the rest; a file changed or
        gone since the list is skipped. The folder is read again after."""
        tokens = data.get("tokens") if isinstance(data.get("tokens"), list) else []
        tokens = [token for token in tokens if isinstance(token, str)][: exports.MAX_FILES]
        connection = RUNTIME.fleet.connection()
        deleted, skipped, refused = 0, 0, None
        if connection is not None:
            snapshot = connection[1]
            root = snapshot.base.export_dir or ""
            for token in tokens:
                try:
                    RUNTIME.exports.remove(token, root, snapshot.generation)
                except exports.ExportError as exc:
                    if exc.code != "delete_refused":
                        skipped += 1
                        continue
                    refused = exc.relative or ""
                    break
                deleted += 1
        self._post("export_deleted", deleted=deleted, skipped=skipped, refused=refused)
        self._exports(None)

    def _folders(self, data=None):
        """The library folders of the connected server, for the tab's default folder (a plugin thread reads them). No
        connection, an older server or a failed read is no list: the page then leaves the saved folders alone. Right
        after OrcaSlicer starts nothing has read the server's capabilities yet (no printer chosen, live monitoring
        off), so they are read here."""
        context, connection = RUNTIME.fleet.send_context(), RUNTIME.fleet.connection()
        client = context[0] if context is not None else (connection[0] if connection is not None else None)
        known = context[1] if context is not None else None
        if client is None:
            self._post("folders", supported=False, connected=False, server_id=None, rows=[])
            return

        def run():
            try:
                capabilities = known if known is not None else client.capabilities()
                if not capabilities.allows("library_folders"):
                    self._post("folders", supported=False, connected=True, server_id=capabilities.server_id, rows=[])
                    return
                pairs = _folder_pairs(client.folders())
            except (HttpError, TransportError) as exc:
                self._post("error", op="folders", code=exc.code if isinstance(exc, HttpError) else exc.kind)
                self._post("folders", supported=False, connected=False, server_id=None, rows=[])
                return
            rows = [{"id": number, "path": path} for number, path in pairs]
            self._post("folders", supported=True, connected=True, server_id=capabilities.server_id, rows=rows)

        _background("folders", run)

    def _send(self, data):
        target = data.get("target") if isinstance(data.get("target"), dict) else {}
        token = str(data.get("token") or "")
        if target.get("kind") == "auto" and isinstance(target.get("model"), str) and target["model"]:
            location = target.get("location_id")
            location = location if isinstance(location, int) and not isinstance(location, bool) else None
            chosen, name = submit.Target.auto(target["model"], location), RUNTIME.say("target.auto")
        else:
            device = _device(target.get("printer_id"))
            if device is None:
                self._post("error", op="send", code="printer_unknown")
                return
            chosen, name = submit.Target.printer(device.printer_id, device.identity), device.name
        if not manual_send(token, chosen, name):
            self._post("error", op="send", code="not_started")

    def _snapshot(self, data):
        context = RUNTIME.fleet.send_context()
        device = _device(data.get("printer_id"))
        if context is None or device is None or not context[1].allows("camera_snapshot"):
            self._post("error", op="snapshot", code="not_permitted" if context is not None else "setup")
            return
        client = context[0]

        def run():
            try:
                content_type, picture = client.camera_snapshot(device.printer_id, device.identity)
            except (HttpError, TransportError) as exc:
                code = exc.code if isinstance(exc, HttpError) else exc.kind
                self._post("error", op="snapshot", code=code)
                return
            kind = content_type.split(";")[0].strip().lower()
            if kind not in ("image/jpeg", "image/png"):
                self._post("error", op="snapshot", code="not_a_picture")
                return
            data_url = "data:" + kind + ";base64," + base64.b64encode(picture).decode("ascii")
            self._post("snapshot", printer_id=device.printer_id, data_url=data_url)

        _background("snapshot", run)

    def _open_bamdude(self, data):
        """§8.5: only the exact string declared as the process target is opened; anything else waits for a start."""
        snapshot = RUNTIME.snapshot
        url = dashboard_url(snapshot.effective.server_url) if snapshot is not None else None
        if not url or url not in REQUEST.get("process", []):
            self._post("notice", code="dashboard_needs_restart")
            return
        try:
            _launch(url)
        except Exception:  # noqa: BLE001 -- refused by OrcaSlicer or the system: the page says so
            self._post("notice", code="dashboard_refused")

    def _ask_again(self, saved: bool, targets=None) -> None:
        def recorded(ok: bool) -> None:  # the state writer's thread; posting to the page is safe from any thread
            self._post("state", **_view(), saved=saved, recorded=ok)

        if targets is None:
            if RUNTIME.holds_everything():
                # Everything is held: only the current settings come back, through the bounded release list; every
                # other refusal stays held, pending or not (H1 fix review F2). Clearing every hold at once would
                # need its own agreed action.
                refresh_settings()
                snapshot = RUNTIME.snapshot
                targets = sorted(set(snapshot.slots.values())) if snapshot is not None else []
            else:
                targets = sorted(RUNTIME.held())
        accepted = RUNTIME.ask_again(targets, done=recorded)
        if not accepted:
            self._post("error", op="ask_again", code="stopping")

    def _save_settings(self, edit) -> None:
        agent = _capabilities.get("agent")
        try:
            stored = read_base(INSTALL) or {}
            new = apply_edit(stored if isinstance(stored, dict) else {}, edit)
        except ConfigError as exc:
            self._post("error", op="save_settings", code=exc.code)
            return
        if agent is None or not agent.save_config(json.dumps(new)):
            self._post("error", op="save_settings", code="save_failed")
            return
        # Saving in the tab is an explicit action: the targets of the saved base are asked for at the next start
        # even if an unfinished load held them (§4.1 ⟨R23.1-A2⟩).
        base = parse_base(new)
        refresh_settings()
        self._ask_again(saved=True, targets=sorted(user_targets(base, effective(base, None))))

    def _adopt_settings(self, data) -> None:
        """The settings of another installation offered in the tab: used -- saved as this installation's own and
        asked for at the next start, as a save in the tab -- or declined until the next start (owner, 2026-12-05).
        The offer is read again here: one gone meanwhile saves nothing."""
        if not (isinstance(data, dict) and data.get("use") is True):
            _OFFER["declined"] = True
            self._post("state", **_view())
            return
        config, key = offered_base(INSTALL)
        if config is None or _OFFER["declined"]:
            self._post("error", op="adopt_settings", code="no_offer")
            return
        agent = _capabilities.get("agent")
        if agent is None or not agent.save_config(json.dumps(config)):
            self._post("error", op="adopt_settings", code="save_failed")
            return
        RUNTIME.log.write("settings_taken_over", source=key)
        base = parse_base(config)
        refresh_settings()
        self._ask_again(saved=True, targets=sorted(user_targets(base, effective(base, None))))

    def _preference(self, data) -> None:
        """The send switch and this server's library folder take effect when changed (owner, 2026-12-05): saved at
        once and alone, with the stored base -- no connection field changes, so nothing is asked again and no
        unsaved edit of the form is touched. The page hears the saved values back, or why not."""
        edit = {k: data[k] for k in ("send_direct", "library_folder") if isinstance(data, dict) and k in data}
        agent = _capabilities.get("agent")
        try:
            if len(edit) != 1:
                raise ConfigError("edit_field")
            stored = read_base(INSTALL) or {}
            new = apply_edit(stored if isinstance(stored, dict) else {}, edit)
        except ConfigError as exc:
            self._post("error", op="preference", code=exc.code)
            self._post("preference", saved=False, **_preferences(read_base(INSTALL)))
            return
        if agent is None or not agent.save_config(json.dumps(new)):
            self._post("error", op="preference", code="save_failed")
            self._post("preference", saved=False, **_preferences(read_base(INSTALL)))
            return
        refresh_settings()
        self._post("preference", saved=True, **_preferences(new))

    _HANDLERS = {
        "state": _state,
        "ready": _ready,
        "ask_again": lambda self, _data: self._ask_again(saved=False),
        "save_settings": lambda self, data: self._save_settings(data.get("edit")),
        "preference": _preference,
        "adopt_settings": _adopt_settings,
        "live": _live,
        "visibility": _visibility,
        "refresh": _refresh,
        "test": _test,
        "history": _history,
        "history_action": _history_action,
        "exports": _exports,
        "export_delete": _export_delete,
        "folders": _folders,
        "send": _send,
        "snapshot": _snapshot,
        "open_bamdude": _open_bamdude,
        "track_again": lambda self, _data: (RUNTIME.track_again(), self._history()),
    }


def _preferences(stored) -> dict:
    """The send switch and the folder map as the stored base holds them, for the page."""
    base = parse_base(stored if isinstance(stored, dict) else {})
    return {"send_direct": base.send_direct, "library_folders": dict(base.library_folders)}


def _device(printer_id):
    """A printer of the current list, by its BamDude number."""
    if isinstance(printer_id, bool) or not isinstance(printer_id, int):
        return None
    devices = RUNTIME.fleet.devices
    return next((d for d in devices.devices if d.printer_id == printer_id), None) if devices is not None else None


def _background(name: str, fn) -> bool:
    """A plugin thread for one of the tab's reads, admitted like any operation so shutdown accounts for it."""
    token = RUNTIME.admit(name)
    if token is None:
        return False

    def run():
        try:
            fn()
        except Exception:  # noqa: BLE001 -- the page hears nothing more; the next ask tries again
            pass
        finally:
            RUNTIME.release(token)

    threading.Thread(target=run, name=f"bamdude-{name}", daemon=True).start()
    return True


def _launch(url: str) -> None:
    """The system's browser for the dashboard (§8.5): Windows' own opener -- whose audit target is the URL itself --
    else ``open`` / ``xdg-open`` with an argument list, never a shell."""
    if os.name == "nt":
        os.startfile(url)  # noqa: S606 -- the declared process target, byte for byte
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", url])  # noqa: S603


@orca.plugin
class BamDudePlugin(orca.base):
    def register_capabilities(self):
        orca.request_permissions(**REQUEST)
        orca.register_capability(BamDudeAgent)
        orca.register_capability(BamDudePage)
