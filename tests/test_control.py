"""The Device tab's controls said to BamDude's doors (vault spec orca-bamdude-device-controls r1): each message Orca
v2.5.3 builds (``DeviceManager.cpp``, ``DeviceCore/*``) translates into one door call, as it is, or into none."""

import threading

import pytest

from orca_bamdude import control
from orca_bamdude.control import CONTROL, K_READ, K_WRITE, OPTIONS, RFID, Controller, Job, translate
from orca_bamdude.transport import HttpError, TransportError

SINGLE = {"connected": True, "nozzles": [{"nozzle_type": "hardened_steel", "nozzle_diameter": "0.6"}, {}]}
TWO = {
    "connected": True,
    "temperatures": {"nozzle": 30.0, "nozzle_target": 0.0, "nozzle_2": 31.0, "nozzle_2_target": 0.0},
    "nozzles": [{"nozzle_diameter": "0.4"}, {"nozzle_diameter": "0.6"}],
    "nozzle_rack": [{"id": 0, "nozzle_diameter": "0.4"}, {"id": 1, "nozzle_diameter": "0.6"}],
    "vt_tray": [{"id": 254}, {"id": 255}],
    "ams_extruder_map": {"0": 1, "1": 0},
    "extruder_slots": {"0": {"ams_id": 1, "slot_id": 2}, "1": {"ams_id": 0, "slot_id": 3}},
}


def door(section, payload, status=SINGLE):
    request = translate(section, payload, status)
    assert request is not None, payload
    return request


def query(request):
    return dict(request.query)


# -- the printer's own messages ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("node", ["chamber_light", "chamber_light2"])
def test_both_light_nodes_are_one_switch(node):
    request = door("system", {"command": "ledctrl", "led_node": node, "led_mode": "on", "led_on_time": 500})
    assert (request.feature, request.key, request.method, request.path) == (CONTROL, "light", "POST", "chamber-light")
    assert query(request) == {"on": True}
    assert query(door("system", {"command": "ledctrl", "led_node": node, "led_mode": "off"})) == {"on": False}


def test_a_flashing_light_has_no_door():
    assert (
        translate("system", {"command": "ledctrl", "led_node": "chamber_light", "led_mode": "flashing"}, SINGLE) is None
    )


@pytest.mark.parametrize("command", ["pause", "resume", "stop"])
def test_pause_resume_and_stop_take_the_print_doors(command):
    request = door("print", {"command": command, "param": "", "sequence_id": "7"})
    assert (request.method, request.path) == ("POST", f"print/{command}")


def test_an_error_dialogs_action_is_not_a_print_command():
    assert (
        translate("print", {"command": "stop", "err": "0300-8000", "param": "reserve", "job_id": "1"}, SINGLE) is None
    )
    assert translate("print", {"command": "resume", "err": "0300-8000", "param": "reserve"}, SINGLE) is None


def test_print_speed():
    assert query(door("print", {"command": "print_speed", "param": "3"})) == {"mode": 3}
    assert translate("print", {"command": "print_speed", "param": "9"}, SINGLE) is None


def test_temperatures():
    nozzle = door("print", {"command": "set_nozzle_temp", "extruder_index": 1, "target_temp": 220})
    assert nozzle.path == "temperature" and nozzle.key == "temp:nozzle:1"
    assert query(nozzle) == {"part": "nozzle", "target": 220, "extruder_index": 1}
    chamber = door("print", {"command": "set_ctt", "ctt_val": 45})
    assert query(chamber) == {"part": "chamber", "target": 45}
    assert query(control.set_bed(60)) == {"part": "bed", "target": 60}
    assert query(control.set_nozzle(215)) == {"part": "nozzle", "target": 215, "extruder_index": 0}


def test_fans_new_and_old_protocol_reach_the_same_door_confirmed():
    new = door("print", {"command": "set_fan", "fan_index": 2, "speed": 60})
    assert (new.path, query(new)) == ("fan-speed", {"part_id": 2, "percent": 60, "confirm": True})
    old = door("print", {"command": "gcode_line", "param": "M106 P1 S255 \n"})
    assert (old.path, query(old)) == ("fan-speed", {"part_id": 1, "percent": 100, "confirm": True})
    assert query(door("print", {"command": "gcode_line", "param": "M106 P3 S127 \n"}))["percent"] == 50


@pytest.mark.parametrize("line", ["G28 \n", "M106 P1 S255", "M106 P1 S300 \n", "M106 P1 S255 \nG28\n", ""])
def test_other_gcode_has_no_door(line):
    assert translate("print", {"command": "gcode_line", "param": line}, SINGLE) is None


def test_the_air_duct():
    request = door("print", {"command": "set_airduct", "modeId": 1, "submode": 0})
    assert (request.path, query(request)) == ("airduct-mode", {"mode_id": 1, "submode": 0, "confirm": True})


def test_axes_home_and_extrusion():
    assert control.go_home().path == "home-axes"
    jog = control.axis_control("Y", 1.0, -10.0)
    assert (jog.path, query(jog)) == ("jog", {"axis": "y", "distance": -10.0})
    assert control.axis_control("Q", 1.0, 1.0) is None
    extrude = door("print", {"command": "set_extrusion_length", "extruder_index": 1, "length": -10})
    assert query(extrude) == {"axis": "e", "distance": -10, "extruder_index": 1}


def test_a_load_names_bamdudes_tray():
    load = door("print", {"command": "ams_change_filament", "ams_id": 1, "slot_id": 2, "target": 6})
    assert (load.path, query(load)) == ("ams/load", {"tray_id": 6})
    ht = door("print", {"command": "ams_change_filament", "ams_id": 128, "slot_id": 0, "target": 128})
    assert query(ht) == {"tray_id": 128}
    first = door("print", {"command": "ams_change_filament", "ams_id": 0, "slot_id": 0, "target": 0, "extruder_id": 1})
    assert query(first) == {"tray_id": 0, "extruder_id": 1}
    assert (
        translate("print", {"command": "ams_change_filament", "ams_id": 1, "slot_id": 2, "target": 7}, SINGLE) is None
    )


def test_the_external_spool_is_bamdudes_254_on_one_nozzle_and_ambiguous_on_two():
    # rc's "Orca hack" sends both holders as 255
    message = {"command": "ams_change_filament", "ams_id": 255, "slot_id": 0, "target": 255}
    assert query(door("print", message)) == {"tray_id": 254}
    assert translate("print", message, TWO) is None


def test_an_unload():
    message = {"command": "ams_change_filament", "ams_id": 1, "slot_id": 255, "target": 255}
    single = door("print", message)
    assert (single.path, query(single)) == ("ams/unload", {})
    two = door("print", message, TWO)
    assert query(two) == {"tray_id": 6}  # AMS 1 slot 2, the slot the extruder fed from it holds
    assert translate("print", {**message, "ams_id": 255}, TWO) is None


def test_a_direct_racks_filament_change():
    assert door("print", {"command": "ams_control", "param": "resume"}).path == "ams/filament-change/retry"
    assert door("print", {"command": "ams_control", "param": "abort"}).path == "ams/filament-change/stop"
    assert translate("print", {"command": "ams_control", "param": "done"}, SINGLE) is None


def test_drying():
    start = door(
        "print",
        {
            "command": "ams_filament_drying",
            "ams_id": 128,
            "mode": 1,
            "filament": "PLA",
            "temp": 55,
            "duration": 8,
            "humidity": 0,
            "rotate_tray": True,
            "cooling_temp": 40,
            "close_power_conflict": False,
        },
    )
    assert (start.path, query(start)) == (
        "drying/start",
        {"ams_id": 128, "temp": 55, "duration": 8, "filament": "PLA", "rotate_tray": True},
    )
    stop = door("print", {"command": "ams_filament_drying", "ams_id": 128, "mode": 0, "filament": "", "temp": 0})
    assert (stop.path, query(stop)) == ("drying/stop", {"ams_id": 128})
    assert translate("print", {"command": "ams_filament_drying", "ams_id": 1, "mode": 2}, SINGLE) is None


def test_device_calibration_bits():
    request = door("print", {"command": "calibration", "option": 0b0100110})
    assert (request.path, query(request)) == (
        "calibration",
        {"bed_leveling": True, "vibration": True, "high_temp_heatbed": True},
    )
    assert translate("print", {"command": "calibration", "option": 0}, SINGLE) is None
    assert translate("print", {"command": "calibration", "option": 1 << 7}, SINGLE) is None


def test_skip_objects_and_the_error_dialogs_close():
    skip = door("print", {"command": "skip_objects", "obj_list": [3, 5]})
    assert (skip.path, skip.body) == ("print/skip-objects", [3, 5])
    clear = door("print", {"command": "clean_print_error", "subtask_id": "1", "print_error": 1})
    close = door("system", {"command": "uiop", "name": "print_error", "action": "close", "type": "dialog"})
    assert clear.path == close.path == "hms/clear" and clear.key == close.key


def test_a_slots_filament_names_its_nozzle_as_the_status_does():
    message = {
        "command": "ams_filament_setting",
        "ams_id": 1,
        "slot_id": 2,
        "tray_id": 2,
        "tray_info_idx": "GFA00",
        "setting_id": "GFSA00",
        "tray_color": "FF0000FF",
        "nozzle_temp_min": 190,
        "nozzle_temp_max": 230,
        "tray_type": "PLA",
    }
    single = door("print", message)
    assert single.path == "slots/1/2/filament" and single.key == "slot:1:2"
    assert query(single) == {
        "tray_info_idx": "GFA00",
        "tray_type": "PLA",
        "tray_color": "FF0000FF",
        "nozzle_temp_min": 190,
        "nozzle_temp_max": 230,
        "setting_id": "GFSA00",
        "nozzle_diameter": "0.6",
    }
    assert query(door("print", message, TWO))["nozzle_diameter"] == "0.4"  # AMS 1 feeds extruder 0
    assert "nozzle_diameter" not in query(door("print", message, {"connected": True}))


def test_a_slots_k_profile_is_its_own_door():
    request = door(
        "print",
        {
            "command": "extrusion_cali_sel",
            "tray_id": 2,
            "ams_id": 1,
            "slot_id": 2,
            "cali_idx": 7,
            "filament_id": "GFA00",
            "nozzle_diameter": "0.40",
        },
    )
    assert (request.feature, request.path) == (CONTROL, "slots/1/2/k-profile")
    assert query(request) == {"cali_idx": 7, "filament_id": "GFA00", "nozzle_diameter": "0.4"}


# -- K-profiles --------------------------------------------------------------------------------------------------------


def test_the_k_table_is_read_and_answered_as_the_printer_would():
    request = door("print", {"command": "extrusion_cali_get", "filament_id": "", "nozzle_diameter": "0.4"})
    assert (request.feature, request.method, request.path, request.reply) == (
        K_READ,
        "GET",
        "kprofiles/",
        control.K_TABLE,
    )
    answer = {
        "profiles": [
            {
                "slot_id": 3,
                "filament_id": "GFA00",
                "name": "PLA fast",
                "k_value": "0.020",
                "n_coef": "0.0",
                "extruder_id": 0,
                "nozzle_id": "HS00-0.4",
                "setting_id": "S1",
                "nozzle_pos": -1,
            },
            {
                "slot_id": 4,
                "filament_id": "GFB00",
                "name": "ABS",
                "k_value": "0.030",
                "n_coef": "0.0",
                "extruder_id": 1,
                "nozzle_id": "HS00-0.4",
            },
        ]
    }
    reply = control.k_table_reply(answer, request.reply_args)["print"]
    assert reply["command"] == "extrusion_cali_get" and reply["nozzle_diameter"] == "0.4"
    assert [row["cali_idx"] for row in reply["filaments"]] == [3, 4]
    assert reply["filaments"][0] == {
        "cali_idx": 3,
        "filament_id": "GFA00",
        "setting_id": "S1",
        "name": "PLA fast",
        "k_value": "0.020",
        "n_coef": "0.0",
        "extruder_id": 0,
        "nozzle_id": "HS00-0.4",
    }
    narrowed = door(
        "print", {"command": "extrusion_cali_get", "filament_id": "GFB00", "nozzle_diameter": "0.4", "extruder_id": 1}
    )
    assert [r["cali_idx"] for r in control.k_table_reply(answer, narrowed.reply_args)["print"]["filaments"]] == [4]


def test_k_profiles_are_written_and_deleted():
    row = {
        "tray_id": -1,
        "extruder_id": 0,
        "nozzle_id": "HS00-0.4",
        "nozzle_diameter": "0.4",
        "ams_id": 0,
        "slot_id": 0,
        "filament_id": "GFA00",
        "setting_id": "",
        "name": "PLA",
        "k_value": "0.021000",
        "n_coef": "0.0",
    }
    one = door("print", {"command": "extrusion_cali_set", "nozzle_diameter": "0.4", "filaments": [row]})
    assert (one.feature, one.path) == (K_WRITE, "kprofiles/")
    assert one.body["slot_id"] == 0 and one.body["k_value"] == "0.021000" and "setting_id" not in one.body
    edit = door(
        "print", {"command": "extrusion_cali_set", "nozzle_diameter": "0.4", "filaments": [{**row, "cali_idx": 5}]}
    )
    assert edit.body["slot_id"] == 5
    two = door(
        "print",
        {"command": "extrusion_cali_set", "nozzle_diameter": "0.4", "filaments": [row, {**row, "extruder_id": 1}]},
    )
    assert two.path == "kprofiles/batch" and isinstance(two.body, list) and len(two.body) == 2
    delete = door(
        "print",
        {
            "command": "extrusion_cali_del",
            "extruder_id": 0,
            "nozzle_id": "HS00-0.4",
            "filament_id": "GFA00",
            "cali_idx": 5,
            "nozzle_diameter": "0.4",
        },
    )
    assert (delete.method, delete.path, delete.body["slot_id"]) == ("DELETE", "kprofiles/", 5)


# -- the printer's options ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("payload", "path", "body"),
    [
        (
            {"auto_recovery": True, "option": 1},
            "settings",
            {"action": "print_option_bool", "key": "auto_recovery", "enabled": True},
        ),
        ({"sound_enable": False}, "settings", {"action": "print_option_bool", "key": "sound", "enabled": False}),
        ({"air_purification": 2}, "settings", {"action": "print_option_int", "key": "purify_air", "value": 2}),
        ({"nozzle_blob_detect_v2": 1}, "settings", {"action": "print_option_int", "key": "nozzle_blob_v2", "value": 1}),
        ({"auto_switch_filament": True}, "ams/settings", {"action": "auto_switch_filament", "enabled": True}),
        ({"air_print_detect": False}, "ams/settings", {"action": "air_print_detect", "enabled": False}),
    ],
)
def test_print_options(payload, path, body):
    request = door("print", {"command": "print_option", **payload})
    assert (request.feature, request.path, request.body) == (OPTIONS, path, body)


def test_detectors_by_the_printers_module_name():
    spaghetti = door(
        "xcam",
        {
            "command": "xcam_control_set",
            "module_name": "spaghetti_detector",
            "control": True,
            "enable": True,
            "print_halt": True,
            "halt_print_sensitivity": "medium",
        },
    )
    assert spaghetti.body == {
        "action": "xcam_control",
        "module": "spaghetti_detector",
        "enabled": True,
        "sensitivity": "medium",
    }
    clump = door("xcam", {"command": "xcam_control_set", "module_name": "clump_detector", "control": False})
    assert clump.body["module"] == "nozzleclumping_detector"
    plate = door("xcam", {"command": "xcam_control_set", "module_name": "buildplate_marker_detector", "control": True})
    assert plate.body == {"action": "print_option_bool", "key": "plate_mark", "enabled": True}
    never = {
        "command": "xcam_control_set",
        "module_name": "printing_monitor",
        "control": True,
        "halt_print_sensitivity": "never_halt",
    }
    assert translate("xcam", never, SINGLE) is None


def test_camera_door_cache_heating_and_ams_settings():
    assert door("camera", {"command": "ipcam_cap_pic_set", "control": "enable"}).body == {
        "action": "camera_snapshot",
        "enabled": True,
    }
    assert door("system", {"command": "set_door_stat", "config": 2}).body == {"action": "safety_open_door", "value": 2}
    assert door("print", {"command": "set_against_continued_heating_mode", "enable": False}).body == {
        "action": "safety_idle_heating",
        "enabled": False,
    }
    assert door("system", {"command": "print_cache_set", "config": True}).body == {
        "action": "print_option_int",
        "key": "save_remote_to_storage",
        "value": 1,
    }
    user = door(
        "print",
        {
            "command": "ams_user_setting",
            "ams_id": -1,
            "startup_read_option": True,
            "tray_read_option": False,
            "calibrate_remain_flag": True,
        },
    )
    assert (user.path, user.body["action"], user.body["tray_read_option"]) == ("ams/settings", "user_setting", False)
    assert door("print", {"command": "ams_reset"}).body == {"action": "reorder"}
    assert control.ams_calibrate(1).body == {"action": "calibrate", "ams_id": 1}
    assert control.refresh_rfid(0, 2).feature == RFID


@pytest.mark.parametrize(
    ("section", "payload"),
    [
        ("print", {"command": "gcode_file", "param": "/usr/etc/print/auto_cali_for_user.gcode"}),
        ("print", {"command": "extrusion_cali", "filaments": []}),
        ("print", {"command": "buzzer_ctrl", "mode": 0}),
        ("upgrade", {"command": "start"}),
        ("camera", {"command": "ipcam_record_set", "control": "enable"}),
        ("print", {"command": "nozzle_holder_ctrl"}),
        ("print", {"command": "print_speed", "param": None}),
        ("print", "not a dict"),
    ],
)
def test_what_has_no_door_is_not_translated(section, payload):
    assert translate(section, payload, SINGLE) is None


# -- the controller ----------------------------------------------------------------------------------------------------


class Client:
    def __init__(self, gate=None, fail=None):
        self.calls, self.gate, self.fail = [], gate, fail
        self.started = threading.Event()

    def printer_request(self, printer_id, identity, method, path, *, query=(), body=None):
        self.started.set()
        if self.gate is not None:
            self.gate.wait(5)
        self.calls.append((printer_id, identity, method, path, dict(query)))
        if self.fail is not None:
            raise self.fail
        return {"ok": True}


def job(client, request, *, admitted=lambda: True, done=None, device="dev-1"):
    return Job(request, client, 1, "identity-1", device, admitted, done or (lambda req, answer: None))


def drain(controller, client, count, timeout=5.0):
    import time

    deadline = time.monotonic() + timeout
    while len(client.calls) < count and time.monotonic() < deadline:
        time.sleep(0.01)


def test_the_newest_of_equal_keys_wins_while_it_waits():
    gate, log = threading.Event(), []
    client = Client(gate)
    controller = Controller(log=lambda event, **f: log.append((event, f)), refused=lambda *a: None)
    try:
        assert controller.submit(job(client, control.set_bed(50)))
        assert client.started.wait(5)  # the first is in flight

        def light(mode, node="chamber_light"):
            return translate("system", {"command": "ledctrl", "led_node": node, "led_mode": mode}, SINGLE)

        assert controller.submit(job(client, light("on")))
        assert controller.submit(job(client, light("on", "chamber_light2")))
        assert controller.submit(job(client, light("off")))
        gate.set()
        drain(controller, client, 2)
    finally:
        controller.stop()
    assert [(c[3], c[4]) for c in client.calls] == [
        ("temperature", {"part": "bed", "target": 50}),
        ("chamber-light", {"on": False}),
    ]
    assert [event for event, _ in log] == ["control_sent", "control_sent"]


def test_a_job_no_longer_admitted_is_not_sent():
    log, client = [], Client()
    controller = Controller(log=lambda event, **f: log.append(event), refused=lambda *a: None)
    try:
        controller.submit(job(client, control.go_home(), admitted=lambda: False))
        drain(controller, client, 1, timeout=0.5)
    finally:
        controller.stop()
    assert client.calls == [] and log == ["control_dropped"]


def test_a_refusal_is_said_with_the_servers_sentence_and_logged_by_code():
    log, said = [], []
    client = Client(fail=HttpError(409, "http_error", "This fan is driven automatically"))
    controller = Controller(log=lambda event, **f: log.append((event, f)), refused=lambda *a: said.append(a))
    try:
        controller.submit(job(client, control.set_bed(60)))
        drain(controller, client, 1)
        import time

        deadline = time.monotonic() + 5
        while not said and time.monotonic() < deadline:
            time.sleep(0.01)
    finally:
        controller.stop()
    assert said == [("set_bed", "This fan is driven automatically")]
    event, fields = log[0]
    assert event == "control_refused" and fields["status"] == 409 and "This fan" not in str(fields)


def test_a_transport_failure_is_said_without_a_sentence():
    said = []
    client = Client(fail=TransportError("connect"))
    controller = Controller(log=lambda *a, **f: None, refused=lambda *a: said.append(a))
    try:
        controller.submit(job(client, control.go_home()))
        drain(controller, client, 1)
        import time

        deadline = time.monotonic() + 5
        while not said and time.monotonic() < deadline:
            time.sleep(0.01)
    finally:
        controller.stop()
    assert said == [("go_home", "")]


def test_a_full_queue_refuses_and_a_drop_forgets_a_device():
    gate = threading.Event()
    client = Client(gate)
    controller = Controller(log=lambda *a, **f: None, refused=lambda *a: None)
    try:
        controller.submit(job(client, control.go_home()))
        assert client.started.wait(5)
        for index in range(control.QUEUE_LIMIT):
            assert controller.submit(job(client, control.set_nozzle(index, 0), device=f"dev-{index}"))
        assert not controller.submit(job(client, control.set_bed(1), device="dev-x"))
        controller.drop("dev-0")
        assert controller.submit(job(client, control.set_bed(1), device="dev-x"))
        controller.drop()
        gate.set()
        drain(controller, client, 1)
    finally:
        assert controller.stop()
    assert len(client.calls) == 1  # only the one already in flight
