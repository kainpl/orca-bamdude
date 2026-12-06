"""BamDude facts in the shapes OrcaSlicer 2.5.0-rc parses (host spec r2.3.2 §5.1-§5.2).

Every key and its JSON type below is the one the rc parser reads (``MachineObject::parse_json``,
``DevFilaSystemParser::ParseV1_0``, ``MachineObject::parse_vt_tray``, ``DevBed``, ``DevChamber``, ``DevStorage``,
``DevNozzleSystemParser::ParseV1_0``, ``parse_new_info`` with ``ExtderSystemParser::ParseV2_0`` and
``DevNozzleSystemParser::ParseV2_0``, the ``get_version`` branch): a wrong type throws inside the host's parser, so the
tests pin types as well as values. What the server does not know is not sent at all.
"""

import json

import pytest

from orca_bamdude.devices import Binding, Device
from orca_bamdude.dialect import push_status, ssdp, version_reply

BINDING = Binding("https://farm.example:8443/bamdude", "s", "e", "a")
DEVICE = Device("bamdude-0123456789abcdef0123456789abcdef", 7, "identity-7", "X1C left", "BL-P001")


def status(**overrides):
    """One printer of ``GET /api/v1/printers/status/batch``, as BamDude's PrinterStatus serialises it."""
    base = {
        "id": 7,
        "name": "X1C left",
        "connected": True,
        "state": "RUNNING",
        "subtask_name": "bracket_v3",
        "progress": 41.6,
        "remaining_time": 37,
        "layer_num": 12,
        "total_layers": 220,
        "temperatures": {"bed": 55.0, "bed_target": 55.0, "nozzle": 219.6, "nozzle_target": 220.0, "chamber": 31.0},
        # BamDude keeps two nozzle entries for every printer (``PrinterState.nozzles``); one nozzle leaves the second blank.
        "nozzles": [
            {"nozzle_type": "hardened_steel", "nozzle_flow": "standard", "nozzle_diameter": "0.4"},
            {"nozzle_type": "", "nozzle_flow": "", "nozzle_diameter": ""},
        ],
        "ams": [
            {
                "id": 0,
                "humidity": 18,
                "temp": 26.5,
                "is_ams_ht": False,
                "tray": [
                    {
                        "id": 0,
                        "tray_type": "PLA",
                        "tray_color": "FF0000FF",
                        "tray_info_idx": "GFA00",
                        "tray_sub_brands": "PLA Basic",
                        "remain": 80,
                        "nozzle_temp_min": 190,
                        "nozzle_temp_max": 230,
                    },
                    {
                        "id": 1,
                        "tray_type": "PETG",
                        "tray_color": "000000FF",
                        "tray_info_idx": "GFG00",
                        "tray_sub_brands": None,
                        "remain": -1,
                        "nozzle_temp_min": None,
                        "nozzle_temp_max": None,
                    },
                    {"id": 2, "tray_type": None, "tray_color": None, "tray_info_idx": None, "remain": 0, "state": 9},
                    {"id": 3, "tray_type": "", "tray_color": "", "tray_info_idx": "", "remain": 0, "state": 9},
                ],
            }
        ],
        "ams_exists": True,
        "vt_tray": [
            {
                "id": 254,
                "tray_type": "TPU",
                "tray_color": "FFFFFFFF",
                "tray_info_idx": "GFU01",
                "remain": 0,
                "nozzle_temp_min": 200,
                "nozzle_temp_max": 250,
            }
        ],
        "tray_now": 1,
        "sdcard": False,
        "firmware_version": "01.08.02.00",
    }
    base.update(overrides)
    return base


def pushed(**overrides) -> dict:
    return json.loads(push_status(status(**overrides), seq=5))["print"]


# -- the announcement ------------------------------------------------------------------------------------------------


def test_ssdp_has_every_key_the_host_requires_as_a_string():
    payload = json.loads(ssdp(DEVICE, BINDING))
    assert payload == {
        "dev_id": DEVICE.dev_id,
        "dev_name": "X1C left",
        "dev_ip": "farm.example",  # the server's host: Orca shows "name (host)"
        "dev_type": "BL-P001",
        "dev_signal": "0",
        "connect_type": "lan",
        "bind_state": "free",
    }


# -- the version -----------------------------------------------------------------------------------------------------


def test_a_known_firmware_is_the_ota_module():
    reply = json.loads(version_reply("01.08.02.00"))
    assert reply == {
        "info": {"command": "get_version", "result": "success", "module": [{"name": "ota", "sw_ver": "01.08.02.00"}]}
    }


@pytest.mark.parametrize("unknown", [None, "", 5, "   "])
def test_an_unknown_firmware_sends_no_ota_module(unknown):
    # Orca merges the model's per-firmware settings (support_print_all and others) by this version; inventing one would
    # claim features the printer may not have.
    reply = json.loads(version_reply(unknown))
    assert reply["info"]["module"] == []
    assert reply["info"]["result"] == "success"


# -- the status ------------------------------------------------------------------------------------------------------


def test_every_push_is_a_full_status_with_storage_and_send():
    p = pushed()
    assert p["command"] == "push_status" and p["msg"] == 0 and p["sequence_id"] == "5"
    # The plugin's "card" is the server: Orca refuses Print/Send for NO_SDCARD, and a missing key means NO_SDCARD.
    assert p["sdcard"] is True and p["support_send_to_sd"] is True


def test_no_push_claims_a_job_id():
    # A job_id makes Orca's wait_fn wait for a matching id (PRINT_JOB_SENDING_TIMEOUT); BamDude's job is not the
    # printer's.
    assert "job_id" not in pushed()


def test_the_print_task_is_the_servers():
    p = pushed()
    assert p["gcode_state"] == "RUNNING"
    assert p["subtask_name"] == "bracket_v3"
    assert p["mc_percent"] == 42 and isinstance(p["mc_percent"], int)
    assert p["mc_remaining_time"] == 37  # minutes, as the printer reports and Orca multiplies by 60
    assert (p["layer_num"], p["total_layer_num"]) == (12, 220)


@pytest.mark.parametrize("state", ["IDLE", "PREPARE", "RUNNING", "PAUSE", "FINISH", "FAILED", "SLICING"])
def test_known_states_pass_through(state):
    assert pushed(state=state)["gcode_state"] == state


@pytest.mark.parametrize("state", [None, "", "unknown", "OFFLINE", 3])
def test_an_unknown_state_is_not_sent(state):
    assert "gcode_state" not in pushed(state=state)


def test_temperatures_have_the_types_the_host_reads():
    p = pushed()
    assert (p["bed_temper"], p["bed_target_temper"]) == (55.0, 55.0)
    assert (p["nozzle_temper"], p["nozzle_target_temper"]) == (219.6, 220.0)
    assert p["chamber_temper"] == 31.0
    assert all(isinstance(p[k], float) for k in ("bed_temper", "nozzle_temper", "chamber_temper"))
    assert (p["nozzle_diameter"], p["nozzle_type"]) == ("0.4", "hardened_steel")


def test_a_missing_temperature_is_not_sent():
    p = pushed(temperatures={"bed": 55.0})
    assert p["bed_temper"] == 55.0
    for key in ("bed_target_temper", "nozzle_temper", "nozzle_target_temper", "chamber_temper", "ctt"):
        assert key not in p


def test_a_second_nozzle_means_no_nozzle_temperature_at_all():
    # Orca's single-extruder fields name its MAIN (right) extruder; BamDude's nozzle is the left one. Without the facts
    # the two-extruder object needs (here: the active extruder) it is not sent either: ParseV2_0 has no checks.
    two = [
        {"nozzle_type": "hardened_steel", "nozzle_flow": "standard", "nozzle_diameter": "0.4"},
        {"nozzle_type": "stainless_steel", "nozzle_flow": "high_flow", "nozzle_diameter": "0.4"},
    ]
    temps = {"bed": 60.0, "nozzle": 220.0, "nozzle_target": 220.0, "nozzle_2": 30.0, "nozzle_2_target": 0.0}
    p = pushed(nozzles=two, temperatures=temps)
    for key in ("nozzle_temper", "nozzle_target_temper", "nozzle_diameter", "nozzle_type", "device"):
        assert key not in p
    assert p["bed_temper"] == 60.0


def test_a_blank_nozzle_entry_is_no_second_nozzle():
    # A P1S, X1C or A1 as BamDude reports it: the second entry is blank, so the one nozzle is described -- before,
    # OrcaSlicer's Device tab showed the bed's temperature and not the nozzle's.
    blank = {"nozzle_type": "", "nozzle_flow": "", "nozzle_diameter": ""}
    p = pushed(nozzles=[{"nozzle_type": "hardened_steel", "nozzle_diameter": "0.4"}, blank])
    assert (p["nozzle_temper"], p["nozzle_target_temper"], p["nozzle_diameter"]) == (219.6, 220.0, "0.4")
    assert p["vt_tray"]["tray_type"] == "TPU" and "device" not in p
    p = pushed(nozzles=[blank, blank])  # nothing known of the nozzle yet: its temperature still is
    assert p["nozzle_temper"] == 219.6 and "nozzle_diameter" not in p


def test_a_second_nozzle_temperature_alone_also_means_two_nozzles():
    p = pushed(nozzles=[], temperatures={"nozzle": 220.0, "nozzle_2": 30.0})
    assert "nozzle_temper" not in p


def test_progress_is_clamped_and_rounded():
    assert pushed(progress=100.4)["mc_percent"] == 100
    assert pushed(progress=-3)["mc_percent"] == 0
    assert "mc_percent" not in pushed(progress=None)
    assert "mc_percent" not in pushed(progress=True)


@pytest.mark.parametrize("value", [None, -1, "37", 3.5, True])
def test_a_remaining_time_that_is_not_a_whole_number_of_minutes_is_not_sent(value):
    assert "mc_remaining_time" not in pushed(remaining_time=value)


def test_layers_are_sent_only_as_whole_numbers():
    p = pushed(layer_num=None, total_layers="220")
    assert "layer_num" not in p and "total_layer_num" not in p


# -- the AMS ---------------------------------------------------------------------------------------------------------


def test_ams_units_and_trays_are_strings_where_the_host_reads_strings():
    ams = pushed()["ams"]
    (unit,) = ams["ams"]
    assert unit["id"] == "0" and unit["temp"] == "26.5"
    assert unit["humidity_raw"] == "18"  # BamDude's humidity is a percentage: Orca's "humidity" is the 1-5 index
    assert "humidity" not in unit
    first, second, empty, blank = unit["tray"]
    assert first == {
        "id": "0",
        "tray_type": "PLA",
        "tray_color": "FF0000FF",
        "tray_info_idx": "GFA00",
        "tray_sub_brands": "PLA Basic",
        "remain": 80,
        "nozzle_temp_min": "190",
        "nozzle_temp_max": "230",
    }
    assert second == {"id": "1", "tray_type": "PETG", "tray_color": "000000FF", "tray_info_idx": "GFG00"}
    assert empty == {"id": "2"} and blank == {"id": "3"}  # an empty slot is its id alone
    assert ams["tray_now"] == "1"


def test_ams_exist_bits_are_hex_strings_of_the_units_and_loaded_trays():
    ams = pushed()["ams"]
    assert ams["ams_exist_bits"] == "1"
    assert ams["tray_exist_bits"] == "3"  # trays 0 and 1 hold filament


def test_a_second_ams_unit_sets_its_bits():
    unit = {"id": 1, "humidity": None, "temp": None, "tray": [{"id": 2, "tray_type": "PLA", "tray_info_idx": "GFA00"}]}
    ams = pushed(ams=[unit], tray_now=255)["ams"]
    assert ams["ams_exist_bits"] == "2"
    assert ams["tray_exist_bits"] == "40"  # unit 1 tray 2 -> bit 6
    (only,) = ams["ams"]
    assert only == {"id": "1", "tray": [{"id": "2", "tray_type": "PLA", "tray_info_idx": "GFA00"}]}
    assert ams["tray_now"] == "255"


def test_a_tray_without_a_filament_profile_still_names_its_type():
    # Orca takes the type only together with tray_info_idx; an empty profile id keeps the type it can show.
    unit = {"id": 0, "tray": [{"id": 0, "tray_type": "PLA", "tray_info_idx": None, "tray_color": "112233FF"}]}
    (tray,) = pushed(ams=[unit])["ams"]["ams"][0]["tray"]
    assert tray == {"id": "0", "tray_type": "PLA", "tray_info_idx": "", "tray_color": "112233FF"}


def _flag(value, start: int, count: int) -> int:
    """rc ``DevUtil::get_flag_bits``: a string read as hex (the AMS ``info``), an int as it is (``device``)."""
    return ((int(value, 16) if isinstance(value, str) else value) >> start) & ((1 << count) - 1)


@pytest.mark.parametrize("unit_id", [128, 129])
def test_an_ams_ht_is_its_own_type_with_its_own_bits(unit_id):
    # rc DevFilaSystemParser::ParseV1_0: the type is info bits 0-3 (N3S = 4, DevDefs.h); with no info it is 1, a
    # plain AMS. An AMS HT's unit bit is 4 + (id - 128), its tray bit 16 + (id - 128).
    unit = {
        "id": unit_id,
        "is_ams_ht": True,
        "module_type": "n3s",
        "tray": [{"id": 0, "tray_type": "PETG", "tray_info_idx": "GFG00", "exists": True}],
    }
    ams = pushed(ams=[unit], tray_now=255)["ams"]
    (sent,) = ams["ams"]
    assert sent["id"] == str(unit_id)
    assert _flag(sent["info"], 0, 4) == 4 and _flag(sent["info"], 8, 4) == 0  # N3S on the main extruder
    assert int(ams["ams_exist_bits"], 16) == 1 << (4 + unit_id - 128)
    assert int(ams["tray_exist_bits"], 16) == 1 << (16 + unit_id - 128)


def test_an_empty_ams_ht_is_present_with_no_spool():
    unit = {"id": 128, "module_type": "n3s", "tray": [{"id": 0, "tray_type": None, "exists": False, "state": 9}]}
    ams = pushed(ams=[unit], tray_now=255)["ams"]
    assert int(ams["ams_exist_bits"], 16) == 1 << 4 and int(ams["tray_exist_bits"], 16) == 0


def test_a_plain_ams_beside_an_ams_ht_keeps_its_own_bits():
    plain = {"id": 0, "module_type": "ams", "tray": [{"id": 1, "tray_type": "PLA", "tray_info_idx": "GFA00"}]}
    ht = {"id": 128, "module_type": "n3s", "tray": [{"id": 0, "tray_type": "PETG", "tray_info_idx": "GFG00"}]}
    ams = pushed(ams=[plain, ht], tray_now=255)["ams"]
    assert int(ams["ams_exist_bits"], 16) == (1 << 0) | (1 << 4)
    assert int(ams["tray_exist_bits"], 16) == (1 << 1) | (1 << 16)
    assert "info" not in ams["ams"][0]  # a plain AMS keeps Orca's own default (AMS, or AMS Lite on an A1)


def test_an_ams_2_pro_says_so():
    unit = {"id": 0, "module_type": "n3f", "tray": [{"id": 0, "tray_type": "PLA", "tray_info_idx": "GFA00"}]}
    (sent,) = pushed(ams=[unit])["ams"]["ams"]
    assert _flag(sent["info"], 0, 4) == 3 and _flag(sent["info"], 8, 4) == 0


@pytest.mark.parametrize(
    ("tray", "present"),
    [
        ({"id": 0, "tray_type": "PLA", "tray_info_idx": "GFA00", "exists": False, "state": 9}, False),
        ({"id": 0, "tray_type": None, "exists": True, "state": 10}, True),  # a spool Orca cannot identify
        ({"id": 0, "tray_type": "PLA", "tray_info_idx": "GFA00", "exists": True}, True),
        ({"id": 0, "tray_type": None, "exists": None, "state": 9}, False),
        ({"id": 0, "tray_type": "PLA", "tray_info_idx": "GFA00", "exists": None, "state": 10}, True),
        ({"id": 0, "tray_type": "PLA", "tray_info_idx": "GFA00", "exists": None, "state": 11}, True),
        (
            {"id": 0, "tray_type": "PLA", "tray_info_idx": "GFA00"},
            True,
        ),  # no presence bit at all: BamDude's own fallback
        ({"id": 0}, True),  # nothing known: BamDude's UI shows "?", a spool it cannot name
    ],
)
def test_presence_is_the_firmwares_bit_not_the_filament_profile(tray, present):
    # BamDude's ``exists`` is the firmware's tray_exist_bits, what the printer itself would send; only without it does
    # BamDude's own fallback apply, in its UI's order (amsHelpers.getEmptySlotKind): a type is a loaded slot, state 9
    # or 10 an empty one, anything else a spool it cannot name. The profile never overrides the bit.
    ams = pushed(ams=[{"id": 0, "tray": [tray]}])["ams"]
    assert bool(int(ams["tray_exist_bits"], 16) & 1) is present


def test_a_present_spool_without_a_profile_gets_no_invented_material():
    (tray,) = pushed(ams=[{"id": 0, "tray": [{"id": 0, "tray_type": None, "exists": True}]}])["ams"]["ams"][0]["tray"]
    assert tray == {"id": "0"}


TWO_NOZZLES = [
    {"nozzle_type": "hardened_steel", "nozzle_diameter": "0.4"},
    {"nozzle_type": "hardened_steel", "nozzle_diameter": "0.4"},
]


def test_on_two_nozzles_an_ams_carries_the_extruder_the_printer_named():
    # Without info Orca puts every AMS on its main (right) extruder; BamDude's ams_extruder_map holds the printer's
    # own extruder ids (0 = right/main, 1 = left), the ids Orca reads from the same field.
    units = [
        {"id": 0, "module_type": "n3f", "tray": [{"id": 0, "tray_type": "PLA", "tray_info_idx": "GFA00"}]},
        {"id": 1, "module_type": "ams", "tray": [{"id": 0, "tray_type": "PETG", "tray_info_idx": "GFG00"}]},
        {"id": 128, "module_type": "n3s", "tray": [{"id": 0, "tray_type": "TPU", "tray_info_idx": "GFU01"}]},
    ]
    ams = pushed(ams=units, nozzles=TWO_NOZZLES, ams_extruder_map={"0": 1, "1": 0, "128": 1})["ams"]
    sent = {u["id"]: u for u in ams["ams"]}
    assert (_flag(sent["0"]["info"], 0, 4), _flag(sent["0"]["info"], 8, 4)) == (3, 1)
    assert (_flag(sent["1"]["info"], 0, 4), _flag(sent["1"]["info"], 8, 4)) == (1, 0)
    assert (_flag(sent["128"]["info"], 0, 4), _flag(sent["128"]["info"], 8, 4)) == (4, 1)


def test_on_two_nozzles_an_ams_of_unknown_binding_or_type_is_left_out():
    units = [
        {"id": 0, "module_type": "n3f", "tray": [{"id": 0, "tray_type": "PLA"}]},  # no binding (e.g. a track switch)
        {"id": 1, "module_type": "", "tray": [{"id": 0, "tray_type": "PLA"}]},  # bound, type unknown
        {"id": 2, "module_type": "ams", "tray": [{"id": 0, "tray_type": "PLA", "tray_info_idx": "GFA00"}]},
    ]
    ams = pushed(ams=units, nozzles=TWO_NOZZLES, ams_extruder_map={"1": 0, "2": 1})["ams"]
    assert [u["id"] for u in ams["ams"]] == ["2"]
    assert int(ams["ams_exist_bits"], 16) == 1 << 2


def test_no_ams_means_no_ams_object():
    assert "ams" not in pushed(ams=[], ams_exists=False)


def test_a_malformed_unit_or_tray_is_left_out():
    units = [{"id": "x"}, "nope", {"id": 0, "tray": [{"id": None}, "t", {"id": 1, "tray_type": "PLA"}]}]
    ams = pushed(ams=units)["ams"]
    assert ams["ams"] == [{"id": "0", "tray": [{"id": "1", "tray_type": "PLA", "tray_info_idx": ""}]}]


# -- the external spool ----------------------------------------------------------------------------------------------


def test_the_external_spool_is_the_virtual_tray():
    vt = pushed()["vt_tray"]
    assert vt == {
        "id": "254",
        "tray_type": "TPU",
        "tray_color": "FFFFFFFF",
        "tray_info_idx": "GFU01",
        "remain": 0,
        "nozzle_temp_min": "200",
        "nozzle_temp_max": "250",
    }


def test_no_external_spool_means_no_virtual_tray():
    assert "vt_tray" not in pushed(vt_tray=[])
    assert "vt_tray" not in pushed(vt_tray=[{"id": 254, "tray_type": None}])


LEFT = {"id": 254, "tray_type": "PLA", "tray_info_idx": "GFA00", "tray_color": "FF0000FF"}
RIGHT = {"id": 255, "tray_type": "PETG", "tray_info_idx": "GFG00", "tray_color": "0000FFFF"}


@pytest.mark.parametrize(
    "spools", [[LEFT, RIGHT], [RIGHT, LEFT], [dict(LEFT, tray_type=None), RIGHT], [LEFT, dict(RIGHT, tray_type=None)]]
)
def test_on_two_nozzles_no_external_spool_is_moved_to_the_main_holder(spools):
    # rc writes a single vt_tray into its main (right) holder whatever its id; BamDude's 254 is the left holder.
    # Which side a spool is on is not guessed: without the two-extruder object the external spools are not sent.
    p = pushed(nozzles=TWO_NOZZLES, temperatures={"bed": 60.0}, vt_tray=spools)
    assert "vt_tray" not in p and "vir_slot" not in p


def test_two_external_holders_mean_two_nozzles_even_without_nozzle_facts():
    p = pushed(nozzles=[], temperatures={"bed": 60.0}, vt_tray=[LEFT, RIGHT])
    assert "vt_tray" not in p


def test_one_nozzle_and_one_external_spool_is_the_virtual_tray():
    p = pushed(vt_tray=[LEFT])
    assert p["vt_tray"]["tray_type"] == "PLA"


# -- two extruders ---------------------------------------------------------------------------------------------------

EXTRUDER_KEYS = {"id", "filam_bak", "info", "temp", "spre", "snow", "star", "stat", "hnow"}  # rc ParseV2_0, unchecked
NO_SLOT = 0xFFFF


def two_extruders(**overrides) -> dict:
    """An X2D as BamDude reports it: the left extruder (1) is active and fed from AMS 0 slot 0."""
    facts = {
        "nozzles": TWO_NOZZLES,
        "temperatures": {
            "bed": 60.0,
            "bed_target": 60.0,
            "nozzle": 221.4,  # BamDude's nozzle is the left extruder (1), nozzle_2 the right one (0)
            "nozzle_target": 220.0,
            "nozzle_2": 24.0,
            "nozzle_2_target": 0.0,
        },
        "active_extruder": 1,
        "ext_has_filament": {"0": False, "1": True},
        "ext_has_nozzle": {"0": True, "1": True},
        "extruder_slots": {
            "0": {"ams_id": None, "slot_id": None, "has_filament": False},
            "1": {"ams_id": 0, "slot_id": 2, "has_filament": True},
        },
        "nozzle_rack": [
            {"id": 0, "nozzle_type": "HS01", "nozzle_diameter": "0.4", "wear": 0, "stat": 0},
            {"id": 1, "nozzle_type": "HH01", "nozzle_diameter": "0.6", "wear": 0, "stat": 0},
            {"id": 16, "nozzle_type": "HS01", "nozzle_diameter": "0.4"},  # an H2C rack slot
        ],
        "ams": [{"id": 0, "module_type": "n3f", "tray": [{"id": 0, "tray_type": "PETG", "tray_info_idx": "GFG99"}]}],
        "ams_extruder_map": {"0": 1},
        "vt_tray": [LEFT, {"id": 255, "tray_type": None}],
    }
    facts.update(overrides)
    return pushed(**facts)


def _extruder(p: dict, ext_id: int) -> dict:
    (entry,) = [e for e in p["device"]["extruder"]["info"] if e["id"] == ext_id]
    return entry


def test_two_extruders_are_orcas_two_extruder_object_with_every_key_it_reads():
    # Orca reads device.extruder key by key without checks (ExtderSystemParser::ParseV2_0): every key, every int.
    p = two_extruders()
    extruder = p["device"]["extruder"]
    assert [e["id"] for e in extruder["info"]] == [0, 1]
    for entry in extruder["info"]:
        assert set(entry) == EXTRUDER_KEYS
        assert entry["filam_bak"] == []
        assert all(isinstance(entry[k], int) and not isinstance(entry[k], bool) for k in EXTRUDER_KEYS - {"filam_bak"})
    state = extruder["state"]
    # bits 0-3 count, 4-7 current, 8-11 target, 12-14 switching (idle), 15-18 loading extruder, 19 busy loading
    assert (_flag(state, 0, 4), _flag(state, 4, 4), _flag(state, 8, 4)) == (2, 1, 1)
    assert (_flag(state, 12, 3), _flag(state, 15, 4), _flag(state, 19, 1)) == (0, 1, 0)


def test_each_extruder_has_its_own_temperature_filament_and_slot():
    p = two_extruders()
    right, left = _extruder(p, 0), _extruder(p, 1)
    assert (_flag(right["temp"], 0, 16), _flag(right["temp"], 16, 16)) == (24, 0)  # BamDude's nozzle_2
    assert (_flag(left["temp"], 0, 16), _flag(left["temp"], 16, 16)) == (221, 220)  # BamDude's nozzle
    assert (_flag(left["info"], 1, 1), _flag(left["info"], 3, 1)) == (1, 1)  # filament in it, a hotend on it
    assert (_flag(right["info"], 1, 1), _flag(right["info"], 3, 1)) == (0, 1)
    assert left["snow"] == (0 << 8) | 2 and right["snow"] == NO_SLOT  # the slot feeding it: ams << 8 | slot
    assert left["spre"] == left["star"] == right["spre"] == right["star"] == NO_SLOT  # not known per extruder
    assert (left["hnow"], right["hnow"]) == (1, 0)  # each extruder's own hotend
    assert left["stat"] == right["stat"] == 0


def test_a_hotend_is_there_unless_the_printer_said_it_is_not():
    # Bambu Studio's default (m_has_nozzle true: "A/P series does not support nozzle detection").
    p = two_extruders(ext_has_nozzle={"0": False})
    assert _flag(_extruder(p, 0)["info"], 3, 1) == 0
    assert _flag(_extruder(p, 1)["info"], 3, 1) == 1


def test_the_two_extruder_object_comes_with_the_four_keys_orca_reads_it_beside():
    # rc parse_new_info reads device only when cfg, fun, aux and stat are present; empty, their own sections are skipped.
    p = two_extruders()
    assert (p["cfg"], p["fun"], p["aux"], p["stat"]) == ("", "", "", "")


def test_the_extruders_hotends_are_orcas_nozzles_and_a_rack_slot_is_not():
    nozzles = two_extruders()["device"]["nozzle"]
    assert nozzles == {"info": [{"id": 0, "type": "HS01", "diameter": 0.4}, {"id": 1, "type": "HH01", "diameter": 0.6}]}


@pytest.mark.parametrize(
    "rack",
    [
        [
            {"id": 0, "nozzle_type": "", "nozzle_diameter": "0.4"},
            {"id": 1, "nozzle_type": "HS01", "nozzle_diameter": "x"},
        ],
        [{"id": 0, "nozzle_type": "HS01", "nozzle_diameter": None}, {"id": 1, "nozzle_type": None}],
        [],
    ],
)
def test_a_hotend_of_unknown_type_or_diameter_is_not_a_nozzle(rack):
    p = two_extruders(nozzle_rack=rack)
    assert "nozzle" not in p["device"]
    assert "extruder" in p["device"]


def test_on_two_extruders_both_external_spools_keep_their_own_holder():
    p = two_extruders()
    assert "vt_tray" not in p
    assert p["vir_slot"] == [
        {"id": "254", "tray_type": "PLA", "tray_info_idx": "GFA00", "tray_color": "FF0000FF"},
        {"id": "255"},  # an empty holder says so: Orca would otherwise keep the spool it last saw there
    ]


def test_the_ams_on_two_extruders_still_names_its_extruder():
    (unit,) = two_extruders()["ams"]["ams"]
    assert (_flag(unit["info"], 0, 4), _flag(unit["info"], 8, 4)) == (3, 1)


@pytest.mark.parametrize(
    "overrides",
    [
        {"active_extruder": None},
        {"active_extruder": 2},
        {"active_extruder": True},
        {"temperatures": {"nozzle": 221.0, "nozzle_target": 220.0, "nozzle_2_target": 0.0}},
        {"temperatures": {"nozzle": 221.0, "nozzle_target": 220.0, "nozzle_2": 24.0}},
        {"temperatures": {"nozzle": "221", "nozzle_target": 220.0, "nozzle_2": 24.0, "nozzle_2_target": 0.0}},
        {"direct_rack": True},  # one toolhead with a rack is not two extruders
    ],
)
def test_without_every_fact_the_two_extruder_object_needs_none_of_it_is_sent(overrides):
    p = two_extruders(**overrides)
    for key in ("device", "cfg", "fun", "aux", "stat", "vir_slot", "vt_tray", "nozzle_temper"):
        assert key not in p


# -- a printer BamDude cannot reach ----------------------------------------------------------------------------------


def test_a_printer_the_server_cannot_reach_pushes_only_what_is_not_its_state():
    # The plugin's transport is fresh, so the device stays connected in Orca and can still be scheduled; nothing
    # about the machine itself is known, so nothing about it is said -- not IDLE, not a temperature.
    p = json.loads(push_status(status(connected=False), seq=9))["print"]
    assert p == {"command": "push_status", "msg": 0, "sequence_id": "9", "sdcard": True, "support_send_to_sd": True}


@pytest.mark.parametrize("value", [None, "yes", 1])
def test_connected_must_be_true_itself(value):
    p = json.loads(push_status(status(connected=value), seq=1))["print"]
    assert "gcode_state" not in p and "bed_temper" not in p


def test_a_missing_status_pushes_only_what_is_not_its_state():
    p = json.loads(push_status(None, seq=1))["print"]
    assert set(p) == {"command", "msg", "sequence_id", "sdcard", "support_send_to_sd"}


def test_wrongly_typed_fields_are_dropped_not_converted():
    p = pushed(
        subtask_name=5,
        temperatures={"bed": "55", "bed_target": None, "nozzle": True, "chamber": float("nan")},
        nozzles=[{"nozzle_type": 3, "nozzle_diameter": None}],
        tray_now="1",
    )
    for key in ("subtask_name", "bed_temper", "bed_target_temper", "nozzle_temper", "chamber_temper"):
        assert key not in p
    assert "nozzle_type" not in p and "nozzle_diameter" not in p
    assert "tray_now" not in p["ams"]


# -- what the Device tab's buttons show --------------------------------------------------------------------------------


@pytest.mark.parametrize(("on", "mode"), [(True, "on"), (False, "off")])
def test_a_chamber_light_the_printer_reported_is_the_lights_report(on, mode):
    p = pushed(has_chamber_light=True, chamber_light=on)
    assert p["lights_report"] == [{"node": "chamber_light", "mode": mode}]


@pytest.mark.parametrize(
    "overrides",
    [
        {},
        {"has_chamber_light": False, "chamber_light": True},
        {"has_chamber_light": True, "chamber_light": None},
        {"has_chamber_light": 1, "chamber_light": True},
    ],
)
def test_no_light_is_reported_unless_the_printer_reported_one(overrides):
    assert "lights_report" not in pushed(**overrides)


@pytest.mark.parametrize("level", [1, 2, 3, 4])
def test_the_speed_level_is_orcas_level(level):
    assert pushed(speed_level=level)["spd_lvl"] == level


@pytest.mark.parametrize("level", [0, 5, "2", True, None])
def test_an_unknown_speed_level_is_not_sent(level):
    assert "spd_lvl" not in pushed(speed_level=level)


def test_fan_speeds_are_the_printers_gears_as_strings():
    p = pushed(cooling_fan_speed=100, big_fan1_speed=0, big_fan2_speed=60)
    # rc DevFan::ParseV1_0 reads the flat fields as a gear 0-15 in a string; BamDude keeps the percentage.
    assert (p["cooling_fan_speed"], p["big_fan1_speed"], p["big_fan2_speed"]) == ("15", "0", "9")


@pytest.mark.parametrize("value", [None, -1, 101, "50", 50.0, True])
def test_an_unknown_fan_speed_is_not_sent(value):
    assert "cooling_fan_speed" not in pushed(cooling_fan_speed=value)


def test_no_control_state_is_said_for_a_printer_the_server_cannot_reach():
    p = pushed(connected=False, has_chamber_light=True, chamber_light=True, speed_level=2, cooling_fan_speed=50)
    assert not {"lights_report", "spd_lvl", "cooling_fan_speed"} & set(p)
