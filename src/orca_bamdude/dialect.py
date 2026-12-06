"""BamDude facts in the shapes OrcaSlicer 2.5.0-rc reads from a printer (host spec r2.3.2 §5.1-§5.2).

Three messages: the SSDP announcement of a device, the ``get_version`` reply and the ``push_status`` report. Each key
and its JSON type is the one the rc parser reads -- ids, AMS temperatures and the exist bits are strings there, the
temperatures numbers -- because a wrong type throws inside the host's parser and loses the whole report.

What BamDude does not know is not sent: no state, temperature or filament is invented, and a key left out keeps
Orca's previous value or its default. Three keys are always sent because the host needs them to offer Print and
Send at all, and they are true of the plugin rather than of the machine: a full report (``msg: 0``), a card
(``sdcard``; the plugin's card is the server) and sending to it (``support_send_to_sd``). A report never carries a
``job_id``: that would make Orca wait for the printer to echo an id BamDude's queue never gives it.

A printer with two extruders (H2D, X2D, H2C) never gets the single-extruder nozzle fields: they name Orca's main
(right) extruder, BamDude's ``nozzle`` is the left one. It gets the two-extruder object instead (rc
``MachineObject::parse_new_info``): ``device.extruder`` with both extruders, ``device.nozzle`` with their hotends,
the external spools in their own holders (``vir_slot``), and the four strings Orca reads the object only beside
(``cfg``, ``fun``, ``aux``, ``stat``, sent empty so their own sections are skipped). Without it Orca counts one
extruder, maps filament only to the main side and drops an AMS on the left one. ``ParseV2_0`` reads the object key by
key without checks, so it is sent whole or not at all: only when BamDude knows the active extruder and both nozzles'
temperatures. What it does not know per extruder is the printer's own "none" -- no previous or target slot (0xFFFF),
no backup group, an idle AMS -- and a hotend is there unless the printer said it is not, Bambu Studio's default.
Without the object nothing is placed on a side BamDude did not name: an AMS unit is sent only with the extruder the
printer reported for it (``info``), and the external spools not at all -- a single ``vt_tray`` is Orca's main holder.
A direct-connected rack (H3C, P3C) is one toolhead and keeps the single-extruder shape.

The AMS block follows rc ``DevFilaSystemParser::ParseV1_0``. A unit's type is ``info`` bits 0-3 (AMS 1, AMS 2 Pro 3,
AMS HT 4; with no ``info`` Orca keeps its own default, AMS or AMS Lite), its extruder bits 8-11 (0 = main). A plain
unit's presence bit is its id, a slot's ``id * 4 + slot``; an AMS HT's are ``4 + (id - 128)`` and ``16 + (id - 128)``.
A slot is present by the firmware's own bit (BamDude's ``exists``), as the printer would send it; only without it does
BamDude's own fallback decide. A filament profile never decides presence, and a present slot without one gets none.

The Device tab's buttons show what the report says: the chamber light (``lights_report``, only where BamDude saw the
printer report one), the speed level (``spd_lvl`` 1-4) and the fans (the flat ``*_fan_speed`` gears 0-15 as strings,
from BamDude's percentages). On a printer with two extruders Orca reads the speed level from ``cfg`` instead, which is
sent empty, so its speed button shows no level there.
"""

from __future__ import annotations

import json
import math
from urllib.parse import urlsplit

from .devices import Binding, Device

KNOWN_STATES = frozenset({"IDLE", "PREPARE", "RUNNING", "PAUSE", "FINISH", "FAILED", "SLICING"})
PLAIN_UNITS = 4  # four-slot units 0-3: unit bit id, slot bit id * 4 + slot (rc ParseV1_0, type < 4)
HT_FIRST, HT_UNITS = 128, 8  # AMS HT 128-135: unit bit 4 + (id - 128), slot bit 16 + (id - 128)
AMS_TYPES = {"ams": 1, "n3f": 3, "n3s": 4}  # BamDude's module_type -> rc DevAms type (DevDefs.h)
EXTRUDERS = (0, 1)  # the printer's own ids, which BamDude's ams_extruder_map keeps: 0 = right/main, 1 = left
EMPTY_STATES = (9, 10)  # BamDude's fallback without a presence bit (frontend amsHelpers.getEmptySlotKind)
NOZZLE_TEMPS = {0: ("nozzle_2", "nozzle_2_target"), 1: ("nozzle", "nozzle_target")}  # BamDude's keys per extruder id
NO_SLOT = 0xFFFF  # rc DevExtder spre / snow / star: no slot ((255, 255), what BamDude reads as none)
HOLDERS = (254, 255)  # the external spools' own ids: 255 the main (right) holder, 254 the left one (rc DevDefs.h)


def ssdp(device: Device, binding: Binding) -> str:
    """The announcement ``DeviceManager::on_machine_alive`` requires: every key a string."""
    return json.dumps(
        {
            "dev_id": device.dev_id,
            "dev_name": device.name,
            "dev_ip": urlsplit(binding.address).hostname or "",
            "dev_type": device.model_code or "",
            "dev_signal": "0",
            "connect_type": "lan",
            "bind_state": "free",
        }
    )


def version_reply(firmware) -> str:
    """The ``get_version`` answer: the ``ota`` module only with the firmware BamDude actually read from the printer."""
    module = []
    if isinstance(firmware, str) and firmware.strip():
        module.append({"name": "ota", "sw_ver": firmware.strip()})
    return json.dumps({"info": {"command": "get_version", "result": "success", "module": module}})


def _int(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _text(value) -> str | None:
    return value if isinstance(value, str) and value else None


def _put(out: dict, key: str, value) -> None:
    if value is not None:
        out[key] = value


def _tray(entry) -> dict | None:
    """One slot as the AMS and virtual-tray parsers read it; an empty slot is its id alone."""
    if not isinstance(entry, dict):
        return None
    tray_id = _int(entry.get("id"))
    if tray_id is None or tray_id < 0:
        return None
    out: dict = {"id": str(tray_id)}
    kind = _text(entry.get("tray_type"))
    if kind is None:
        return out
    out["tray_type"] = kind
    out["tray_info_idx"] = _text(entry.get("tray_info_idx")) or ""  # Orca reads the type only beside the profile
    _put(out, "tray_color", _text(entry.get("tray_color")))
    _put(out, "tray_sub_brands", _text(entry.get("tray_sub_brands")))
    remain = _int(entry.get("remain"))
    if remain is not None and remain >= 0:
        out["remain"] = remain
    for key in ("nozzle_temp_min", "nozzle_temp_max"):
        value = _int(entry.get(key))
        if value is not None:
            out[key] = str(value)
    return out


def _present(entry: dict) -> bool:
    """A slot holds a spool: the firmware's bit when BamDude has it, else BamDude's own fallback in its UI's order -- a
    type is a loaded slot, state 9 or 10 an empty one, anything else a spool it cannot name ("?")."""
    exists = entry.get("exists")
    if isinstance(exists, bool):
        return exists
    if _text(entry.get("tray_type")) is not None:
        return True
    return _int(entry.get("state")) not in EMPTY_STATES


def _unit_type(entry: dict, unit_id: int) -> int | None:
    if HT_FIRST <= unit_id < HT_FIRST + HT_UNITS:
        return AMS_TYPES["n3s"]
    module = entry.get("module_type")
    return AMS_TYPES.get(module.lower()) if isinstance(module, str) else None


def _ams(units, tray_now, extruders, two_nozzles: bool) -> dict | None:
    found = []
    unit_bits = tray_bits = 0
    for entry in units if isinstance(units, list) else []:
        if not isinstance(entry, dict):
            continue
        unit_id = _int(entry.get("id"))
        if unit_id is None or unit_id < 0:
            continue
        ht = HT_FIRST <= unit_id < HT_FIRST + HT_UNITS
        kind = _unit_type(entry, unit_id)
        unit: dict = {"id": str(unit_id)}
        if two_nozzles:
            extruder = extruders.get(str(unit_id)) if isinstance(extruders, dict) else None
            if kind is None or isinstance(extruder, bool) or extruder not in EXTRUDERS:
                continue  # which extruder it feeds, or what it is, is not known: it is not put on Orca's main one
            unit["info"] = format(kind | (extruder << 8), "x")
        elif kind is not None and kind != AMS_TYPES["ams"]:
            unit["info"] = format(kind, "x")  # on the main extruder; a plain AMS keeps Orca's own default
        temp = _number(entry.get("temp"))
        if temp is not None:
            unit["temp"] = str(temp)
        humidity = _int(entry.get("humidity"))
        if humidity is not None:
            unit["humidity_raw"] = str(humidity)  # a percentage; Orca's "humidity" is the 1-5 index
        slots = [(raw, _tray(raw)) for raw in entry.get("tray") or []]
        slots = [(raw, tray) for raw, tray in slots if tray is not None]
        unit["tray"] = [tray for _raw, tray in slots]
        if ht:
            unit_bits |= 1 << (4 + unit_id - HT_FIRST)
            if any(int(tray["id"]) == 0 and _present(raw) for raw, tray in slots):
                tray_bits |= 1 << (16 + unit_id - HT_FIRST)
        elif unit_id < PLAIN_UNITS:
            unit_bits |= 1 << unit_id
            for raw, tray in slots:
                slot = int(tray["id"])
                if slot < 4 and _present(raw):
                    tray_bits |= 1 << (unit_id * 4 + slot)
        found.append(unit)
    if not found:
        return None
    out = {"ams": found, "ams_exist_bits": format(unit_bits, "x"), "tray_exist_bits": format(tray_bits, "x")}
    now = _int(tray_now)
    if now is not None and now >= 0:
        out["tray_now"] = str(now)
    return out


def _known_nozzle(entry) -> bool:
    return isinstance(entry, dict) and any(
        entry.get(key) not in (None, "") for key in ("nozzle_type", "nozzle_flow", "nozzle_diameter")
    )


def _single_nozzle(status: dict) -> dict | None:
    """The one nozzle's facts, or ``None`` when the printer has two (an empty dict when nothing is known of it).

    BamDude keeps two nozzle entries for every printer (``PrinterState.nozzles``), the second blank on a printer with
    one nozzle: only an entry BamDude knows something about counts. Counting the blank one made every P1, X1 and A1 a
    printer with two nozzles that could not be described, so OrcaSlicer was told of neither its nozzle, AMS nor
    external spool."""
    temps = status.get("temperatures") if isinstance(status.get("temperatures"), dict) else {}
    nozzles = status.get("nozzles") if isinstance(status.get("nozzles"), list) else []
    known = [entry for entry in nozzles if _known_nozzle(entry)]
    if len(known) > 1 or "nozzle_2" in temps or "nozzle_2_target" in temps:
        return None
    return known[0] if known else {}


def _temp_word(current: float, target: float) -> int:
    """rc ``DevExtder`` temperature: the current one in bits 0-15, the target in bits 16-31, whole degrees."""
    return max(0, min(0xFFFF, round(current))) | max(0, min(0xFFFF, round(target))) << 16


def _slot_word(slot) -> int:
    """The slot feeding an extruder as the printer encodes it, ``ams << 8 | slot``; none is 0xFFFF."""
    ams = _int(slot.get("ams_id")) if isinstance(slot, dict) else None
    tray = _int(slot.get("slot_id")) if isinstance(slot, dict) else None
    if ams is None or tray is None or not (0 <= ams <= 0xFF and 0 <= tray <= 0xFF):
        return NO_SLOT
    return ams << 8 | tray


def _extruders(status: dict, temps: dict) -> dict | None:
    """``device.extruder`` (rc ``ExtderSystemParser::ParseV2_0``), or ``None`` when a fact it needs is not known."""
    active = _int(status.get("active_extruder"))
    if active not in EXTRUDERS:
        return None
    slots = status.get("extruder_slots") if isinstance(status.get("extruder_slots"), dict) else {}
    filament = status.get("ext_has_filament") if isinstance(status.get("ext_has_filament"), dict) else {}
    hotend = status.get("ext_has_nozzle") if isinstance(status.get("ext_has_nozzle"), dict) else {}
    info = []
    for ext in EXTRUDERS:
        current, target = (_number(temps.get(key)) for key in NOZZLE_TEMPS[ext])
        if current is None or target is None:
            return None
        flags = (1 << 1 if filament.get(str(ext)) is True else 0) | (0 if hotend.get(str(ext)) is False else 1 << 3)
        info.append(
            {
                "id": ext,
                "filam_bak": [],
                "info": flags,
                "temp": _temp_word(current, target),
                "spre": NO_SLOT,
                "snow": _slot_word(slots.get(str(ext))),
                "star": NO_SLOT,
                "stat": 0,
                "hnow": ext,  # its own hotend, the nozzle id Orca looks up for it
            }
        )
    # bits 0-3 count, 4-7 current, 8-11 target, 12-14 switching (0 idle), 15-18 loading extruder, 19 busy loading
    return {"state": len(EXTRUDERS) | active << 4 | active << 8 | active << 15, "info": info}


def _diameter(value) -> float | None:
    try:
        number = float(value) if isinstance(value, str) else _number(value)
    except ValueError:
        return None
    return number if number is not None and math.isfinite(number) and number > 0 else None


def _hotends(rack) -> dict | None:
    """``device.nozzle``: the extruders' own hotends (rc ``DevNozzleSystemParser::ParseV2_0``), as BamDude keeps the
    printer's nozzle list. A rack slot (id 16 and up) belongs to the rack's own block, which is not sent."""
    found = []
    for entry in rack if isinstance(rack, list) else []:
        if not isinstance(entry, dict) or _int(entry.get("id")) not in EXTRUDERS:
            continue
        kind, diameter = _text(entry.get("nozzle_type")), _diameter(entry.get("nozzle_diameter"))
        if kind is not None and diameter is not None:
            found.append({"id": entry["id"], "type": kind, "diameter": diameter})
    return {"info": found} if found else None


def _two_extruders(status: dict, temps: dict, holders: list) -> dict | None:
    """The keys that tell Orca about both extruders, or ``None`` when BamDude cannot say all of it."""
    if status.get("direct_rack") is True:
        return None
    extruders = _extruders(status, temps)
    if extruders is None:
        return None
    device = {"extruder": extruders}
    _put(device, "nozzle", _hotends(status.get("nozzle_rack")))
    out: dict = {"cfg": "", "fun": "", "aux": "", "stat": "", "device": device}
    spools = [_tray(holder) for holder in holders]
    _put(out, "vir_slot", [spool for spool in spools if spool is not None and int(spool["id"]) in HOLDERS] or None)
    return out


def _sides(status: dict) -> tuple[dict, list, bool]:
    """BamDude's temperatures, external holders and whether the printer has two nozzles (two external holders are
    two extruders' feeds)."""
    temps = status.get("temperatures") if isinstance(status.get("temperatures"), dict) else {}
    holders = status.get("vt_tray") if isinstance(status.get("vt_tray"), list) else []
    return temps, holders, _single_nozzle(status) is None or len(holders) > 1


def external_holders(status) -> dict[int, dict]:
    """The external holders Orca was shown, by the id its dialog names a spool with (rc ``_parse_tray_info``: the
    holder's own id, slot 0), each with BamDude's holder entry. One nozzle: the one ``vt_tray``, always Orca's main
    holder 255; two extruders described whole: each in its own holder; otherwise none."""
    if not isinstance(status, dict):
        return {}
    temps, holders, two = _sides(status)
    if not two:
        return {255: holders[0]} if holders and _tray(holders[0]) is not None else {}
    if _two_extruders(status, temps, holders) is None:
        return {}
    return {holder["id"]: holder for holder in holders if _tray(holder) is not None and holder["id"] in HOLDERS}


def two_extruders(status) -> bool:
    """Whether Orca was told about two extruders (or would be, once BamDude can say all of it)."""
    return isinstance(status, dict) and _sides(status)[2]


def single_nozzle(status) -> dict | None:
    """The one nozzle's facts, or ``None`` on a printer with two (see ``_single_nozzle``)."""
    return _single_nozzle(status) if isinstance(status, dict) else None


def _fan_gear(percent) -> str | None:
    """A fan's speed as the printer's flat field (rc ``DevFan::ParseV1_0``): the gear 0-15 as a string, BamDude's
    percentage being that gear over 15."""
    value = _int(percent)
    if value is None or not 0 <= value <= 100:
        return None
    return str(round(value * 15 / 100))


def _controls(status: dict, p: dict) -> None:
    """What the Device tab's buttons show: the light (rc ``lights_report``, read only for ``chamber_light``), the
    speed level and the fans' flat speeds. A light is reported only where BamDude saw the printer report one."""
    if status.get("has_chamber_light") is True and isinstance(status.get("chamber_light"), bool):
        p["lights_report"] = [{"node": "chamber_light", "mode": "on" if status["chamber_light"] else "off"}]
    level = _int(status.get("speed_level"))
    if level in (1, 2, 3, 4):
        p["spd_lvl"] = level
    for key in ("cooling_fan_speed", "big_fan1_speed", "big_fan2_speed"):
        _put(p, key, _fan_gear(status.get(key)))


def push_status(status, *, seq: int) -> str:
    """One full report of a printer as BamDude's status describes it."""
    p: dict = {"command": "push_status", "msg": 0, "sequence_id": str(seq), "sdcard": True, "support_send_to_sd": True}
    if not isinstance(status, dict) or status.get("connected") is not True:
        return json.dumps({"print": p})  # nothing about the machine is known: nothing about it is said

    state = status.get("state")
    if isinstance(state, str) and state in KNOWN_STATES:
        p["gcode_state"] = state
    _put(p, "subtask_name", status.get("subtask_name") if isinstance(status.get("subtask_name"), str) else None)
    progress = _number(status.get("progress"))
    if progress is not None:
        p["mc_percent"] = max(0, min(100, round(progress)))
    remaining = _int(status.get("remaining_time"))
    if remaining is not None and remaining >= 0:
        p["mc_remaining_time"] = remaining  # minutes, as the printer reports them
    layer, layers = _int(status.get("layer_num")), _int(status.get("total_layers"))
    _put(p, "layer_num", layer if layer is not None and layer >= 0 else None)
    _put(p, "total_layer_num", layers if layers is not None and layers >= 0 else None)
    _controls(status, p)

    temps, holders, two_nozzles = _sides(status)
    _put(p, "bed_temper", _number(temps.get("bed")))
    _put(p, "bed_target_temper", _number(temps.get("bed_target")))
    _put(p, "chamber_temper", _number(temps.get("chamber")))
    _put(p, "ctt", _number(temps.get("chamber_target")))
    nozzle = _single_nozzle(status)
    if nozzle is not None:
        _put(p, "nozzle_temper", _number(temps.get("nozzle")))
        _put(p, "nozzle_target_temper", _number(temps.get("nozzle_target")))
        _put(p, "nozzle_diameter", _text(nozzle.get("nozzle_diameter")))
        _put(p, "nozzle_type", _text(nozzle.get("nozzle_type")))

    _put(p, "ams", _ams(status.get("ams"), status.get("tray_now"), status.get("ams_extruder_map"), two_nozzles))
    if two_nozzles:
        p.update(_two_extruders(status, temps, holders) or {})
    elif holders:
        external = _tray(holders[0])
        _put(p, "vt_tray", external if external is not None and "tray_type" in external else None)
    return json.dumps({"print": p})


__all__ = [
    "KNOWN_STATES",
    "external_holders",
    "push_status",
    "single_nozzle",
    "ssdp",
    "two_extruders",
    "version_reply",
]
