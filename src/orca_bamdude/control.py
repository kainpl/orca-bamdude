"""What OrcaSlicer's Device tab asks of a farm printer, said to BamDude's doors (vault spec
orca-bamdude-device-controls r1, owner's decisions 2026-12-06).

Orca hands a control to the printer agent in one of two ways (OrcaSlicer v2.5.3, ``DeviceManager.cpp``): most as the
printer's own MQTT message through ``send_message[_to_printer]`` -- ``MachineObject::publish_json`` is the funnel --
and ten as the agent's ``command_*`` methods (``IPrinterAgent.hpp``), which the adapter overrides so the arguments
arrive as values rather than as the gcode the default would build. Each is translated here into one request to the
BamDude door that does the same thing, as it is: a message is never merged with the next one or guessed at, and a
message with no door, or whose meaning is not in it, has no translation -- Orca then says "not supported"
(``ORCA_NETWORK_ERR_CMD_NOT_SUPPORTED``, shown by the funnel itself).

BamDude, not the plugin, decides whether a command may run: every door keeps its own rules (the one stop door, the
drying rules, a direct rack's slot actions, the slot written as we wrote it), and its refusal is shown as the
server's sentence. The plugin only checks that the key is told it may (``features``), so a key without the right is
told "this printer lacks it" (``ORCA_NETWORK_ERR_CAP_NOT_AVAILABLE``) before anything is sent.

A request runs on the controller's own thread, never on OrcaSlicer's UI thread, which gets 0 at once; the result
shows in the next status report. Requests run one at a time in order; a request waiting with the same key as a newer
one is replaced by it (a light switched twice, a temperature typed twice), so only the newest is sent.
"""

from __future__ import annotations

import collections
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

NOT_SUPPORTED = -7010  # rc IPrinterAgent.hpp ORCA_NETWORK_ERR_CMD_NOT_SUPPORTED: no translation exists
NOT_AVAILABLE = -7020  # ORCA_NETWORK_ERR_CAP_NOT_AVAILABLE: a translation exists, this key may not use it
QUEUE_LIMIT = 32
JOIN_SECONDS = 5.0

CONTROL, RFID, OPTIONS = "printer_control", "ams_rfid", "printer_options"
K_READ, K_WRITE = "kprofiles_read", "kprofiles_write"
DEVICE_TAB = (CONTROL, RFID, OPTIONS, K_READ, K_WRITE)  # all a button asks for; the tab's check names what is lacking
K_TABLE = "kprofiles"  # a request whose answer Orca waits for as the printer's extrusion_cali_get reply

HOLDER_MAIN = 255  # rc DevDefs.h VIRTUAL_TRAY_MAIN_ID: the external spool on a single nozzle, Ext-R on two
HOLDER_DEPUTY = 254  # VIRTUAL_TRAY_DEPUTY_ID; BamDude's id of the single nozzle's external spool too
# rc StatusPanel / FanControl: only these gcode lines are a control -- anything else is raw gcode and has no door.
_FAN_GCODE = re.compile(r"M106 P(\d+) S(\d+) \n")
# BamDude's settings action for each print_option key Orca sends (rc DevPrintOptions.cpp / DeviceManager.cpp).
_PRINT_OPTION_BOOL = {
    "auto_recovery": "auto_recovery",
    "sound_enable": "sound",
    "filament_tangle_detect": "filament_tangle",
    "nozzle_blob_detect": "nozzle_blob",
}
_PRINT_OPTION_INT = {"air_purification": "purify_air", "nozzle_blob_detect_v2": "nozzle_blob_v2"}
_AMS_OPTIONS = {"auto_switch_filament": "auto_switch_filament", "air_print_detect": "air_print_detect"}
# The printer's module name -> BamDude's (the reverse of ``BambuMQTTClient.xcam_control_for_settings``).
_XCAM_MODULES = {
    "first_layer_inspector": "first_layer_inspector",
    "spaghetti_detector": "spaghetti_detector",
    "pileup_detector": "purgechutepileup_detector",
    "clump_detector": "nozzleclumping_detector",
    "airprint_detector": "airprinting_detector",
    "fod_check": "fod_check",
    "model_movement_check": "displacement_detection",
    "printing_monitor": "ai_monitoring",
}
# Modules BamDude files as plain options (``print_option_plate_*``): the same wire message, another door.
_XCAM_PLATE = {"buildplate_marker_detector": "plate_mark", "plate_offset_switch": "plate_align"}
_SENSITIVITIES = ("low", "medium", "high")


@dataclass(frozen=True)
class Request:
    """One call of a BamDude door for the printer, under ``/api/v1/printers/{id}``."""

    feature: str  # the capability the key must be told it has
    key: str  # a newer request with the same key replaces this one while it waits
    command: str  # what the log names it by: Orca's command
    method: str
    path: str
    query: tuple = ()
    body: object = None
    reply: str | None = None  # an answer Orca waits for (``K_TABLE``)
    reply_args: dict = field(default_factory=dict, compare=False)


def _int(value) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return None
    return None


def _bool(value) -> bool | None:
    return value if isinstance(value, bool) else None


def _text(value) -> str | None:
    return value if isinstance(value, str) else None


def _diameter(value) -> str | None:
    """A nozzle diameter as BamDude names it ("0.4"), from Orca's string or number."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return f"{number:g}" if number > 0 else None


def _request(feature, key, command, method, path, *query, body=None, reply=None, **reply_args) -> Request:
    return Request(feature, key, command, method, path, tuple(query), body, reply, reply_args)


def _two_extruders(status) -> bool:
    from .dialect import two_extruders  # the dialect decides what Orca was told about the printer

    return two_extruders(status)


def _global_tray(ams_id: int, slot_id: int) -> int:
    """BamDude's tray number of an AMS slot -- the ``target`` Orca computes for a load (rc
    ``command_ams_change_filament``): ``ams * 4 + slot`` below 16, the unit id itself above (AMS HT)."""
    return ams_id * 4 + slot_id if ams_id < 16 else ams_id


def _slot_nozzle(status, ams_id: int) -> str | None:
    """The diameter of the nozzle a slot feeds, as BamDude's status says it; ``None`` when it does not."""
    if not isinstance(status, dict):
        return None
    if not _two_extruders(status):
        from .dialect import single_nozzle

        nozzle = single_nozzle(status) or {}
        return _diameter(nozzle.get("nozzle_diameter"))
    if ams_id in (HOLDER_MAIN, HOLDER_DEPUTY):
        extruder = 0 if ams_id == HOLDER_MAIN else 1
    else:
        mapping = status.get("ams_extruder_map") if isinstance(status.get("ams_extruder_map"), dict) else {}
        extruder = _int(mapping.get(str(ams_id)))
    for entry in status.get("nozzle_rack") or []:
        if isinstance(entry, dict) and _int(entry.get("id")) == extruder:
            return _diameter(entry.get("nozzle_diameter"))
    return None


# -- the agent's own command methods (orca_adapter overrides them) -----------------------------------------------------


def go_home() -> Request:
    """``command_go_home``: BamDude always runs the printer's full homing (``home-axes``)."""
    return _request(CONTROL, "home", "go_home", "POST", "home-axes")


def set_bed(temp: int) -> Request:
    return _request(CONTROL, "temp:bed", "set_bed", "POST", "temperature", ("part", "bed"), ("target", int(temp)))


def set_nozzle(temp: int, extruder: int = 0) -> Request:
    return _request(
        CONTROL,
        f"temp:nozzle:{extruder}",
        "set_nozzle",
        "POST",
        "temperature",
        ("part", "nozzle"),
        ("target", int(temp)),
        ("extruder_index", int(extruder)),
    )


def axis_control(axis: str, unit: float, value: float) -> Request | None:
    """``command_axis_control``: Orca's arrow value, unflipped -- BamDude's ``jog`` takes Bambu Studio's arrow
    convention and flips Y/Z on a bed-slinger itself (``move_axis``), as the default implementation would."""
    name = axis.lower() if isinstance(axis, str) else ""
    if name not in ("x", "y", "z", "e"):
        return None
    distance = round(float(unit) * float(value), 3)
    return _request(CONTROL, f"jog:{name}", "axis_control", "POST", "jog", ("axis", name), ("distance", distance))


def refresh_rfid(ams_id: int, slot_id: int) -> Request:
    return _request(
        RFID, f"rfid:{ams_id}:{slot_id}", "ams_refresh_rfid", "POST", f"ams/{int(ams_id)}/slot/{int(slot_id)}/refresh"
    )


def ams_calibrate(ams_id: int) -> Request:
    body = {"action": "calibrate", "ams_id": int(ams_id)}
    return _request(OPTIONS, f"ams_calibrate:{ams_id}", "ams_calibrate", "POST", "ams/settings", body=body)


# -- the printer's own messages (send_message[_to_printer]) -------------------------------------------------------------


def _ledctrl(p: dict, _status) -> Request | None:
    # rc DevLamp::CtrlSetChamberLight: chamber_light and chamber_light2 for one switch; BamDude's door sets both, so
    # the two share a key and one request goes out.
    if p.get("led_node") not in ("chamber_light", "chamber_light2") or p.get("led_mode") not in ("on", "off"):
        return None  # "flashing" has no door
    return _request(CONTROL, "light", "ledctrl", "POST", "chamber-light", ("on", p["led_mode"] == "on"))


def _print_state(p: dict, _status) -> Request | None:
    command = p.get("command")
    if p.get("err") or p.get("param") not in ("", None):
        return None  # an error dialog's action (rc command_hms_*): BamDude's HMS door is addressed differently
    return _request(CONTROL, f"print:{command}", command, "POST", f"print/{command}")


def _print_speed(p: dict, _status) -> Request | None:
    mode = _int(p.get("param"))
    if mode not in (1, 2, 3, 4):
        return None
    return _request(CONTROL, "speed", "print_speed", "POST", "print-speed", ("mode", mode))


def _set_nozzle_temp(p: dict, _status) -> Request | None:
    extruder, target = _int(p.get("extruder_index")), _int(p.get("target_temp"))
    if extruder not in (0, 1) or target is None or target < 0:
        return None
    request = set_nozzle(target, extruder)
    return Request(**{**request.__dict__, "command": "set_nozzle_temp"})


def _set_ctt(p: dict, _status) -> Request | None:
    target = _int(p.get("ctt_val"))
    if target is None or target < 0:
        return None
    return _request(CONTROL, "temp:chamber", "set_ctt", "POST", "temperature", ("part", "chamber"), ("target", target))


def _set_fan(p: dict, _status) -> Request | None:
    # rc FanControlNew::command_control_fan: new protocol, 0-100 in tens. Orca asked "Change Anyway" itself while
    # printing (check_printing_state), so the person has confirmed.
    part, speed = _int(p.get("fan_index")), _int(p.get("speed"))
    if part is None or speed is None or not 0 <= speed <= 100:
        return None
    return _fan(part, speed, "set_fan")


def _fan(part: int, percent: int, command: str) -> Request:
    return _request(
        CONTROL,
        f"fan:{part}",
        command,
        "POST",
        "fan-speed",
        ("part_id", part),
        ("percent", percent),
        ("confirm", True),
    )


def _set_airduct(p: dict, _status) -> Request | None:
    # rc FanControlPopupNew::command_control_air_duct: the callback it registers by sequence_id ignores the reply.
    mode, submode = _int(p.get("modeId")), _int(p.get("submode"))
    if mode is None:
        return None
    query = [("mode_id", mode), ("confirm", True)]
    if submode is not None:
        query.insert(1, ("submode", submode))
    return _request(CONTROL, "airduct", "set_airduct", "POST", "airduct-mode", *query)


def _gcode_line(p: dict, _status) -> Request | None:
    # Only the old fan protocol's line (rc DevFan::command_control_fan: "M106 P%1% S%2% \n", 0-255) is a control.
    match = _FAN_GCODE.fullmatch(p.get("param") or "")
    if match is None:
        return None
    part, value = int(match.group(1)), int(match.group(2))
    if value > 255:
        return None
    return _fan(part, round(value * 100 / 255), "gcode_line")


def _set_extrusion_length(p: dict, _status) -> Request | None:
    extruder, length = _int(p.get("extruder_index")), _int(p.get("length"))
    if extruder not in (0, 1) or length is None:
        return None
    return _request(
        CONTROL,
        f"jog:e:{extruder}",
        "set_extrusion_length",
        "POST",
        "jog",
        ("axis", "e"),
        ("distance", length),
        ("extruder_index", extruder),
    )


def _ams_change_filament(p: dict, status) -> Request | None:
    ams_id, slot_id, target = _int(p.get("ams_id")), _int(p.get("slot_id")), _int(p.get("target"))
    if ams_id is None or slot_id is None or target is None:
        return None
    if slot_id == 255 and target == 255:  # rc: the new protocol's unload
        return _unload(ams_id, status)
    if ams_id == HOLDER_MAIN:
        # rc's "Orca hack" sends both holders as 255: on a printer with two extruders it no longer says which one.
        if _two_extruders(status):
            return None
        tray = HOLDER_DEPUTY  # BamDude's id of the single nozzle's external spool
    else:
        tray = _global_tray(ams_id, slot_id)
        if tray != target:
            return None
    query = [("tray_id", tray)]
    extruder = _int(p.get("extruder_id"))  # only with a Filament Track Switch (rc), which BamDude asks for then
    if extruder is not None:
        query.append(("extruder_id", extruder))
    return _request(CONTROL, "filament", "ams_change_filament", "POST", "ams/load", *query)


def _unload(ams_id: int, status) -> Request | None:
    if not _two_extruders(status):
        return _request(CONTROL, "filament", "ams_change_filament", "POST", "ams/unload")
    # Two extruders: BamDude needs the slot that names the hotend; Orca sent the unit only (rc on_ams_unload, sent
    # for the extruder whose current slot is on it). The status says which slot that is, unless it is a holder.
    slots = status.get("extruder_slots") if isinstance(status, dict) else None
    found = []
    for slot in (slots or {}).values() if isinstance(slots, dict) else []:
        if isinstance(slot, dict) and _int(slot.get("ams_id")) == ams_id and ams_id < HOLDER_DEPUTY:
            found.append(_global_tray(ams_id, _int(slot.get("slot_id")) or 0))
    if len(found) != 1:
        return None
    return _request(CONTROL, "filament", "ams_change_filament", "POST", "ams/unload", ("tray_id", found[0]))


def _ams_control(p: dict, _status) -> Request | None:
    # BamDude's door is a direct rack's Retry / Stop (Bambu Studio's two buttons): resume and abort only. It refuses
    # every other printer with its own sentence.
    action = {"resume": "retry", "abort": "stop"}.get(p.get("param"))
    if action is None:
        return None
    return _request(CONTROL, "filament_change", "ams_control", "POST", f"ams/filament-change/{action}")


def _ams_filament_drying(p: dict, _status) -> Request | None:
    ams_id, mode = _int(p.get("ams_id")), _int(p.get("mode"))
    if ams_id is None:
        return None
    if mode == 0:  # rc DevAms::DryCtrlMode::Off
        return _request(CONTROL, f"drying:{ams_id}", "ams_filament_drying", "POST", "drying/stop", ("ams_id", ams_id))
    temp, hours = _int(p.get("temp")), _int(p.get("duration"))
    if mode != 1 or temp is None or hours is None:  # OnTime only; OnHumidity has no door
        return None
    query = [("ams_id", ams_id), ("temp", temp), ("duration", hours)]
    if _text(p.get("filament")):
        query.append(("filament", p["filament"]))
    if _bool(p.get("rotate_tray")) is not None:
        query.append(("rotate_tray", p["rotate_tray"]))
    return _request(CONTROL, f"drying:{ams_id}", "ams_filament_drying", "POST", "drying/start", *query)


_CALIBRATION_BITS = (
    "lidar",
    "bed_leveling",
    "vibration",
    "motor_noise",
    "nozzle_offset",
    "high_temp_heatbed",
    "clump_pos",
)  # rc command_start_calibration: bit 0 xcam .. bit 6 clump position


def _calibration(p: dict, _status) -> Request | None:
    option = _int(p.get("option"))
    if option is None or option <= 0 or option >> len(_CALIBRATION_BITS):
        return None
    query = [(name, True) for bit, name in enumerate(_CALIBRATION_BITS) if option >> bit & 1]
    return _request(CONTROL, "calibration", "calibration", "POST", "calibration", *query)


def _skip_objects(p: dict, _status) -> Request | None:
    objects = p.get("obj_list")
    if not isinstance(objects, list) or not objects or any(_int(o) is None for o in objects):
        return None
    return _request(
        CONTROL, "skip_objects", "skip_objects", "POST", "print/skip-objects", body=[_int(o) for o in objects]
    )


def _clean_print_error(p: dict, _status) -> Request | None:
    # rc: closing the print-error dialog sends clean_print_error and a uiop "close"; BamDude's one door does it.
    return _request(CONTROL, "hms_clear", p.get("command") or "clean_print_error", "POST", "hms/clear")


def _uiop(p: dict, status) -> Request | None:
    if p.get("name") != "print_error" or p.get("action") != "close":
        return None
    return _clean_print_error(p, status)


def _ams_filament_setting(p: dict, status) -> Request | None:
    ams_id, slot_id = _int(p.get("ams_id")), _int(p.get("slot_id"))
    tray_type, color = _text(p.get("tray_type")), _text(p.get("tray_color"))
    low, high = _int(p.get("nozzle_temp_min")), _int(p.get("nozzle_temp_max"))
    if None in (ams_id, slot_id, tray_type, color, low, high):
        return None
    query = [
        ("tray_info_idx", _text(p.get("tray_info_idx")) or ""),
        ("tray_type", tray_type),
        ("tray_color", color),
        ("nozzle_temp_min", low),
        ("nozzle_temp_max", high),
    ]
    if _text(p.get("setting_id")):
        query.append(("setting_id", p["setting_id"]))
    diameter = _slot_nozzle(status, ams_id)
    if diameter is not None:
        query.append(("nozzle_diameter", diameter))
    return _request(
        CONTROL,
        f"slot:{ams_id}:{slot_id}",
        "ams_filament_setting",
        "POST",
        f"slots/{ams_id}/{slot_id}/filament",
        *query,
    )


def _extrusion_cali_sel(p: dict, _status) -> Request | None:
    ams_id, slot_id, cali_idx = _int(p.get("ams_id")), _int(p.get("slot_id")), _int(p.get("cali_idx"))
    if ams_id is None or slot_id is None or cali_idx is None:
        return None
    query = [("cali_idx", cali_idx), ("filament_id", _text(p.get("filament_id")) or "")]
    diameter = _diameter(p.get("nozzle_diameter"))
    if diameter is not None:
        query.append(("nozzle_diameter", diameter))
    return _request(
        CONTROL,
        f"slot_k:{ams_id}:{slot_id}",
        "extrusion_cali_sel",
        "POST",
        f"slots/{ams_id}/{slot_id}/k-profile",
        *query,
    )


def _extrusion_cali_get(p: dict, _status) -> Request | None:
    diameter = _diameter(p.get("nozzle_diameter"))
    if diameter is None:
        return None
    return _request(
        K_READ,
        "k_table",
        "extrusion_cali_get",
        "GET",
        "kprofiles/",
        ("nozzle_diameter", diameter),
        reply=K_TABLE,
        nozzle_diameter=p.get("nozzle_diameter"),
        filament_id=_text(p.get("filament_id")) or "",
        extruder_id=_int(p.get("extruder_id")),
    )


def _k_profile(entry: dict, diameter: str) -> dict | None:
    """One row of ``extrusion_cali_set`` as BamDude's ``KProfileCreate``."""
    k_value, filament, name = _text(entry.get("k_value")), _text(entry.get("filament_id")), _text(entry.get("name"))
    nozzle_id = _text(entry.get("nozzle_id"))
    if k_value is None or filament is None or name is None or nozzle_id is None:
        return None
    row = {
        "slot_id": max(0, _int(entry.get("cali_idx")) or 0),
        "extruder_id": _int(entry.get("extruder_id")) or 0,
        "nozzle_id": nozzle_id,
        "nozzle_diameter": _diameter(entry.get("nozzle_diameter")) or diameter,
        "filament_id": filament,
        "name": name,
        "k_value": k_value,
        "n_coef": _text(entry.get("n_coef")) or "0.000000",
        "ams_id": _int(entry.get("ams_id")) or 0,
        "tray_id": _int(entry.get("tray_id")) if _int(entry.get("tray_id")) is not None else -1,
    }
    if _text(entry.get("setting_id")):
        row["setting_id"] = entry["setting_id"]
    if _int(entry.get("nozzle_pos")) is not None:
        row["nozzle_pos"] = _int(entry["nozzle_pos"])
        row["nozzle_sn"] = _text(entry.get("nozzle_sn")) or ""
    return row


def _extrusion_cali_set(p: dict, _status) -> Request | None:
    diameter = _diameter(p.get("nozzle_diameter"))
    entries = p.get("filaments")
    if diameter is None or not isinstance(entries, list) or not entries:
        return None
    rows = [_k_profile(entry, diameter) if isinstance(entry, dict) else None for entry in entries]
    if any(row is None for row in rows):
        return None
    if len(rows) == 1:
        return _request(
            K_WRITE, f"k_set:{rows[0]['slot_id']}", "extrusion_cali_set", "POST", "kprofiles/", body=rows[0]
        )
    return _request(K_WRITE, "k_set_batch", "extrusion_cali_set", "POST", "kprofiles/batch", body=rows)


def _extrusion_cali_del(p: dict, _status) -> Request | None:
    cali_idx, filament = _int(p.get("cali_idx")), _text(p.get("filament_id"))
    nozzle_id, diameter = _text(p.get("nozzle_id")), _diameter(p.get("nozzle_diameter"))
    if cali_idx is None or filament is None or nozzle_id is None or diameter is None:
        return None
    body = {
        "slot_id": cali_idx,
        "extruder_id": _int(p.get("extruder_id")) or 0,
        "nozzle_id": nozzle_id,
        "nozzle_diameter": diameter,
        "filament_id": filament,
    }
    if _int(p.get("nozzle_pos")) is not None:
        body["nozzle_pos"] = _int(p["nozzle_pos"])
        body["nozzle_sn"] = _text(p.get("nozzle_sn")) or ""
    return _request(K_WRITE, f"k_del:{cali_idx}", "extrusion_cali_del", "DELETE", "kprofiles/", body=body)


def _settings(action: dict, command: str, key: str) -> Request:
    return _request(OPTIONS, f"option:{key}", command, "POST", "settings", body=action)


def _ams_settings(action: dict, command: str, key: str) -> Request:
    return _request(OPTIONS, f"ams_option:{key}", command, "POST", "ams/settings", body=action)


def _print_option(p: dict, _status) -> Request | None:
    # rc sends one option per message (with the old "option" bitmask beside auto_recovery).
    found = [name for name in (*_PRINT_OPTION_BOOL, *_PRINT_OPTION_INT, *_AMS_OPTIONS) if name in p]
    if len(found) != 1:
        return None
    name, value = found[0], p[found[0]]
    if name in _PRINT_OPTION_BOOL and _bool(value) is not None:
        key = _PRINT_OPTION_BOOL[name]
        return _settings({"action": "print_option_bool", "key": key, "enabled": value}, "print_option", key)
    if name in _PRINT_OPTION_INT and _int(value) is not None:
        key = _PRINT_OPTION_INT[name]
        return _settings({"action": "print_option_int", "key": key, "value": _int(value)}, "print_option", key)
    if name in _AMS_OPTIONS and _bool(value) is not None:
        action = _AMS_OPTIONS[name]
        return _ams_settings({"action": action, "enabled": value}, "print_option", action)
    return None


def _xcam_control_set(p: dict, _status) -> Request | None:
    module, enabled = _text(p.get("module_name")), _bool(p.get("control"))
    if module is None or enabled is None:
        return None
    if module in _XCAM_PLATE:
        key = _XCAM_PLATE[module]
        return _settings({"action": "print_option_bool", "key": key, "enabled": enabled}, "xcam_control_set", key)
    if module not in _XCAM_MODULES:
        return None
    action = {"action": "xcam_control", "module": _XCAM_MODULES[module], "enabled": enabled}
    sensitivity = p.get("halt_print_sensitivity")
    if sensitivity is not None:
        if sensitivity not in _SENSITIVITIES:
            return None  # "never_halt" and the like have no door
        action["sensitivity"] = sensitivity
    return _settings(action, "xcam_control_set", f"xcam:{module}")


def _camera_snapshot(p: dict, _status) -> Request | None:
    if p.get("control") not in ("enable", "disable"):
        return None
    action = {"action": "camera_snapshot", "enabled": p["control"] == "enable"}
    return _settings(action, "ipcam_cap_pic_set", "camera_snapshot")


def _set_door_stat(p: dict, _status) -> Request | None:
    value = _int(p.get("config"))
    if value not in (0, 1, 2):
        return None
    return _settings({"action": "safety_open_door", "value": value}, "set_door_stat", "open_door")


def _idle_heating(p: dict, _status) -> Request | None:
    enabled = _bool(p.get("enable"))
    if enabled is None:
        return None
    action = {"action": "safety_idle_heating", "enabled": enabled}
    return _settings(action, "set_against_continued_heating_mode", "idle_heating")


def _print_cache_set(p: dict, _status) -> Request | None:
    save = _bool(p.get("config"))
    if save is None:
        return None
    action = {"action": "print_option_int", "key": "save_remote_to_storage", "value": int(save)}
    return _settings(action, "print_cache_set", "save_remote_to_storage")


def _ams_user_setting(p: dict, _status) -> Request | None:
    flags = [_bool(p.get(name)) for name in ("startup_read_option", "tray_read_option", "calibrate_remain_flag")]
    if any(flag is None for flag in flags) or _int(p.get("ams_id")) != -1:
        return None
    action = {
        "action": "user_setting",
        "startup_read_option": flags[0],
        "tray_read_option": flags[1],
        "calibrate_remain_flag": flags[2],
    }
    return _ams_settings(action, "ams_user_setting", "user_setting")


def _ams_reset(_p: dict, _status) -> Request | None:
    return _ams_settings({"action": "reorder"}, "ams_reset", "reorder")


_MESSAGES: dict[tuple[str, str], Callable] = {
    ("system", "ledctrl"): _ledctrl,
    ("print", "pause"): _print_state,
    ("print", "resume"): _print_state,
    ("print", "stop"): _print_state,
    ("print", "print_speed"): _print_speed,
    ("print", "set_nozzle_temp"): _set_nozzle_temp,
    ("print", "set_ctt"): _set_ctt,
    ("print", "set_fan"): _set_fan,
    ("print", "set_airduct"): _set_airduct,
    ("print", "gcode_line"): _gcode_line,
    ("print", "set_extrusion_length"): _set_extrusion_length,
    ("print", "ams_change_filament"): _ams_change_filament,
    ("print", "ams_control"): _ams_control,
    ("print", "ams_filament_drying"): _ams_filament_drying,
    ("print", "calibration"): _calibration,
    ("print", "skip_objects"): _skip_objects,
    ("print", "clean_print_error"): _clean_print_error,
    ("system", "uiop"): _uiop,
    ("print", "ams_filament_setting"): _ams_filament_setting,
    ("print", "extrusion_cali_sel"): _extrusion_cali_sel,
    ("print", "extrusion_cali_get"): _extrusion_cali_get,
    ("print", "extrusion_cali_set"): _extrusion_cali_set,
    ("print", "extrusion_cali_del"): _extrusion_cali_del,
    ("print", "print_option"): _print_option,
    ("xcam", "xcam_control_set"): _xcam_control_set,
    ("camera", "ipcam_cap_pic_set"): _camera_snapshot,
    ("system", "set_door_stat"): _set_door_stat,
    ("print", "set_against_continued_heating_mode"): _idle_heating,
    ("system", "print_cache_set"): _print_cache_set,
    ("print", "ams_user_setting"): _ams_user_setting,
    ("print", "ams_reset"): _ams_reset,
}


def translate(section: str, payload: dict, status) -> Request | None:
    """The door for one message Orca sent the printer, or ``None`` when it has none."""
    handler = _MESSAGES.get((section, payload.get("command") if isinstance(payload, dict) else None))
    if handler is None:
        return None
    try:
        return handler(payload, status)
    except (TypeError, ValueError, OverflowError):
        return None  # a shape the rc builders never send


def k_table_reply(answer, args: dict) -> dict:
    """BamDude's K table as the printer's ``extrusion_cali_get`` reply (rc ``MachineObject::parse_json``: the
    ``filaments`` rows with ``cali_idx``, ``filament_id``, ``name``, ``k_value``, ``n_coef`` and the nozzle; the
    request's ``nozzle_diameter`` beside them). Orca filters the rows by filament and extruder itself
    (``AMSMaterialsSetting``); the rows are narrowed the same way when the request named them."""
    profiles = answer.get("profiles") if isinstance(answer, dict) else None
    rows = []
    for profile in profiles if isinstance(profiles, list) else []:
        if not isinstance(profile, dict):
            continue
        if args.get("filament_id") and profile.get("filament_id") != args["filament_id"]:
            continue
        if args.get("extruder_id") is not None and profile.get("extruder_id") != args["extruder_id"]:
            continue
        row = {
            "cali_idx": profile.get("slot_id"),
            "filament_id": profile.get("filament_id") or "",
            "setting_id": profile.get("setting_id") or "",
            "name": profile.get("name") or "",
            "k_value": profile.get("k_value") or "0",
            "n_coef": profile.get("n_coef") or "0",
            "extruder_id": profile.get("extruder_id") or 0,
            "nozzle_id": profile.get("nozzle_id") or "",
        }
        if isinstance(profile.get("nozzle_pos"), int) and profile["nozzle_pos"] >= 0:
            row["nozzle_pos"] = profile["nozzle_pos"]
            row["nozzle_sn"] = profile.get("nozzle_sn") or ""
        if isinstance(row["cali_idx"], int):
            rows.append(row)
    diameter = args.get("nozzle_diameter")
    return {
        "print": {
            "command": "extrusion_cali_get",
            "result": "success",
            "nozzle_diameter": diameter if isinstance(diameter, str) else _diameter(diameter) or "",
            "filaments": rows,
        }
    }


# -- the controller ----------------------------------------------------------------------------------------------------


@dataclass
class Job:
    request: Request
    client: object  # the ConnectorClient of the generation that admitted it
    printer_id: int
    identity: str
    device: str  # the dev_id it is for
    admitted: Callable[[], bool]  # still the connected device of that generation: asked before it is sent
    done: Callable[[Request, object], None]  # after a success, with the answer


class Controller:
    """One thread sends the plugin's commands to BamDude, in order, one at a time; the newest of equal keys wins."""

    def __init__(self, *, log: Callable[..., None], refused: Callable[[str, str], None]):
        self._log = log
        self._refused = refused  # (command, the server's sentence or "") -- a notification
        self._lock = threading.Lock()
        self._wake = threading.Condition(self._lock)
        self._waiting: collections.OrderedDict[str, Job] = collections.OrderedDict()
        self._thread: threading.Thread | None = None
        self._closed = False

    def submit(self, job: Job) -> bool:
        """Queue ``job``; ``False`` when the queue is full or closed."""
        with self._lock:
            if self._closed:
                return False
            key = f"{job.device}|{job.request.key}"
            self._waiting.pop(key, None)
            if len(self._waiting) >= QUEUE_LIMIT:
                return False
            self._waiting[key] = job
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="bamdude-control", daemon=True)
                self._thread.start()
            self._wake.notify()
            return True

    def drop(self, device: str | None = None) -> None:
        """Forget what waits (for ``device``, or all): a disconnect or a new generation sends none of it."""
        with self._lock:
            for key in [k for k, job in self._waiting.items() if device is None or job.device == device]:
                del self._waiting[key]

    def stop(self, timeout: float = JOIN_SECONDS) -> bool:
        with self._lock:
            self._closed = True
            self._waiting.clear()
            self._wake.notify()
            thread = self._thread
        if thread is not None:
            thread.join(timeout)
            return not thread.is_alive()
        return True

    def _run(self) -> None:
        while True:
            with self._lock:
                while not self._waiting and not self._closed:
                    self._wake.wait()
                if self._closed:
                    return
                _key, job = self._waiting.popitem(last=False)
            self._send(job)

    def _send(self, job: Job) -> None:
        request = job.request
        try:
            if not job.admitted():
                self._log("control_dropped", command=request.command)
                return
            answer = job.client.printer_request(
                job.printer_id, job.identity, request.method, request.path, query=request.query, body=request.body
            )
        except Exception as exc:  # noqa: BLE001 -- every failure is said and logged; the thread goes on
            from .plugin_log import error_fields

            fields = error_fields(exc)
            self._log("control_refused", command=request.command, **fields)
            message = getattr(exc, "message", "") if isinstance(getattr(exc, "status", None), int) else ""
            try:
                self._refused(request.command, message if isinstance(message, str) else "")
            except Exception:  # noqa: BLE001 -- a notification that cannot be shown is only logged
                pass
            return
        self._log("control_sent", command=request.command)
        try:
            job.done(request, answer)
        except Exception:  # noqa: BLE001 -- a reply that cannot be handed over is not the server's failure
            pass


__all__ = [
    "Controller",
    "Job",
    "K_TABLE",
    "NOT_AVAILABLE",
    "NOT_SUPPORTED",
    "Request",
    "axis_control",
    "ams_calibrate",
    "go_home",
    "k_table_reply",
    "refresh_rfid",
    "set_bed",
    "set_nozzle",
    "translate",
]
