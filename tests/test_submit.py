"""Sending a sliced plate (spec r2 §6): the staged copy, the plates, the journal, upload, submit and the answer.

The client is an in-process stand-in: the transport and the connector contract have their own tests, so these run in
milliseconds and show exactly what the operation sent, in which order.
"""

import threading
import time
import zipfile

import pytest

from orca_bamdude.api import Capabilities
from orca_bamdude.journal import Journal
from orca_bamdude.submit import (
    Choice,
    OptionError,
    Request,
    Target,
    UploadGate,
    library_notice,
    options_from_params,
    send,
)
from orca_bamdude.transport import HttpError, TransportError

PRINTER = Target.printer(7, "11111111-1111-4111-8111-111111111111")
CAPS = Capabilities(
    server_id="srv",
    storage_epoch="ep",
    actor_id="key",
    server_version="0.8.0",
    enabled=True,
    features={"library_upload": True, "submissions": True, "auto_target": True},
    limits={"max_upload_bytes": 10_000_000, "max_entries": 64, "max_copies_per_entry": 999, "max_total_jobs": 999},
)


def _project(tmp_path, plates=(1,), name="part.gcode.3mf"):
    blocks = "".join(f'<plate><metadata key="index" value="{i}"/></plate>' for i in plates)
    path = tmp_path / name
    with zipfile.ZipFile(path, "w") as archive:
        for index in plates:
            archive.writestr(f"Metadata/plate_{index}.gcode", "G28\n" * 10)
        archive.writestr("Metadata/slice_info.config", f"<config>{blocks}</config>")
    return str(path)


class Client:
    """Scripted answers; ``calls`` is what was sent, in order."""

    def __init__(self, *, upload=None, submit=None, gets=(), extra=None):
        self.calls = []
        self.folder_ids = []
        self._extra = extra or {}
        self._upload = upload
        self._submit = submit
        self._gets = list(gets)
        self.during_upload = None

    def upload(self, file_path, filename, size, *, folder_id=None, progress=None, cancelled=None):
        with open(file_path, "rb") as handle:
            import hashlib

            digest = hashlib.sha256(handle.read()).hexdigest()
        self.calls.append(("upload", filename, size))
        self.folder_ids.append(folder_id)
        if self.during_upload is not None:
            self.during_upload()
        if cancelled is not None and cancelled():
            raise TransportError("cancelled")
        if progress is not None:
            progress(size, size)
        if isinstance(self._upload, Exception):
            raise self._upload
        return self._upload or {"id": 41, "file_hash": digest, **self._extra}

    def submit(self, body):
        self.calls.append(("submit", body))
        if isinstance(self._submit, Exception):
            raise self._submit
        if self._submit is not None:
            return self._submit(body)
        return 201, {"operation_id": body["operation_id"], "state": "complete", "entries": []}

    def get(self, operation_id, server_id, epoch):
        self.calls.append(("get", operation_id))
        answer = self._gets.pop(0) if self._gets else (202, {"operation_id": operation_id, "state": "processing"})
        if isinstance(answer, Exception):
            raise answer
        return answer

    def cancel(self, operation_id, server_id, epoch):
        self.calls.append(("cancel", operation_id))
        return 200, {"operation_id": operation_id, "state": "cancelled", "entries": []}


@pytest.fixture
def env(tmp_path):
    class Env:
        journal = Journal(str(tmp_path / "data"), CAPS.namespace)
        staging = str(tmp_path / "staging")
        gate = UploadGate()

        def run(self, request, client, *, choose=None, cancel=None, caps=CAPS, writable=True, deadline=1.0):
            return send(
                request,
                client=client,
                capabilities=caps,
                journal=self.journal,
                staging_dir=self.staging,
                gate=self.gate,
                cancel=cancel or threading.Event(),
                choose=choose or (lambda offer: Choice("queue_asap", offer.proposed)),
                host_writable=writable,
                answer_deadline=deadline,
                poll_seconds=0.01,
            )

    return Env()


def _print(tmp_path, plates=(2,), hint=2, **kwargs):
    return Request.native_print(_project(tmp_path, plates), "Cube_plate_2", PRINTER, plate_index=hint, **kwargs)


# -- the happy path and what it sent -----------------------------------------------------------------------------------


def test_a_native_print_uploads_the_staged_copy_then_submits_that_plate(tmp_path, env):
    client = Client()
    outcome = env.run(_print(tmp_path), client)

    assert outcome.result == "accepted"
    assert [c[0] for c in client.calls] == ["upload", "submit"]
    body = client.calls[1][1]
    record = env.journal.load(body["operation_id"])
    assert body["protocol_version"] == 1 and body["library_file_id"] == 41
    assert (body["server_id"], body["storage_epoch"]) == ("srv", "ep")
    assert body["source_sha256"] == record.source_sha256
    (entry,) = body["entries"]
    assert entry["plate_id"] == 2 and entry["action"] == "queue_asap" and entry["quantity"] == 1
    assert entry["target"] == {"kind": "printer", "printer_id": 7, "printer_identity": PRINTER.identity}
    assert entry["filament"] == {"mode": "auto"}
    assert record.phase == "accepted" and record.library_file_id == 41 and record.body == body


def test_the_operation_is_written_down_before_its_first_request(tmp_path, env):
    client = Client()
    seen = []
    client.during_upload = lambda: seen.extend(r.phase for r in env.journal.records())
    env.run(_print(tmp_path), client)
    assert seen == ["uploading"]


def test_library_only_uploads_and_queues_nothing(tmp_path, env):
    client = Client()
    outcome = env.run(_print(tmp_path), client, choose=lambda offer: Choice("library_only", ()))
    assert outcome.result == "accepted" and outcome.code == "library"
    assert [c[0] for c in client.calls] == ["upload"]
    (record,) = env.journal.records()
    assert record.phase == "upload_only" and record.library_file_id == 41


# -- plates (§6.2 step 6) ----------------------------------------------------------------------------------------------


def test_one_sliced_plate_must_be_the_one_orca_named(tmp_path, env):
    client = Client()
    outcome = env.run(_print(tmp_path, plates=(1,), hint=2), client)
    assert outcome.result == "refused" and outcome.code == "plate_ambiguous"
    assert client.calls == [] and env.journal.records() == []


def test_several_sliced_plates_are_offered_together(tmp_path, env):
    offers = []
    env.run(_print(tmp_path, plates=(1, 2, 3), hint=2), Client(), choose=lambda o: offers.append(o) or None)
    assert offers[0].plates == (1, 2, 3) and offers[0].proposed == (1, 2, 3)


def test_a_send_of_all_plates_proposes_none_for_the_queue(tmp_path, env):
    offers = []
    request = Request.native_send(_project(tmp_path, (1, 2)), "Cube.gcode.3mf", PRINTER, plate_index=0)
    env.run(request, Client(), choose=lambda o: offers.append(o) or None)
    assert offers[0].plates == (1, 2) and offers[0].proposed == () and offers[0].default_action == "library_only"


def test_a_queue_action_needs_at_least_one_plate(tmp_path, env):
    client = Client()
    request = Request.native_send(_project(tmp_path, (1, 2)), "Cube.gcode.3mf", PRINTER, plate_index=0)
    outcome = env.run(request, client, choose=lambda o: Choice("queue_manual", ()))
    assert outcome.result == "refused" and outcome.code == "no_plates" and client.calls == []


def test_a_plate_the_file_does_not_hold_is_refused(tmp_path, env):
    client = Client()
    outcome = env.run(_print(tmp_path), client, choose=lambda o: Choice("queue_asap", (9,)))
    assert outcome.result == "refused" and outcome.code == "no_plates" and client.calls == []


# -- a name OrcaSlicer lost (its Linux AppImage runs under LC_ALL=C: a name with one non-Latin letter comes empty) -------


def _named_project(tmp_path, *plates):
    """``plates``: each plate's ``(name, objects)``, from 1."""
    path = tmp_path / "orca-temp.3mf"
    info = "".join(
        f'<plate><metadata key="index" value="{i}"/>' + "".join(f'<object name="{o}"/>' for o in objects) + "</plate>"
        for i, (_name, objects) in enumerate(plates, 1)
    )
    settings = "".join(
        f'<plate><metadata key="plater_id" value="{i}"/><metadata key="plater_name" value="{name}"/></plate>'
        for i, (name, _objects) in enumerate(plates, 1)
    )
    with zipfile.ZipFile(path, "w") as archive:
        for i in range(1, len(plates) + 1):
            archive.writestr(f"Metadata/plate_{i}.gcode", "G28\n" * 10)
        archive.writestr("Metadata/slice_info.config", f"<config>{info}</config>")
        archive.writestr("Metadata/model_settings.config", f"<config>{settings}</config>")
    return str(path)


def _sent_name(env, source, given, plate_index=1):
    client, offers = Client(), []

    def choose(offer):
        offers.append(offer)
        return Choice("library_only", ())

    outcome = env.run(Request.native_send(source, given, PRINTER, plate_index=plate_index), client, choose=choose)
    assert outcome.result == "accepted"
    (upload,) = [call for call in client.calls if call[0] == "upload"]
    assert offers[0].request.filename == offers[0].staged.filename == upload[1]
    assert outcome.name == offers[0].request.name
    return upload[1]


@pytest.mark.parametrize("lost", ["", ".gcode.3mf", " .gcode.3mf", ".3mf"])
def test_a_name_orcaslicer_lost_is_taken_from_the_plates_objects(tmp_path, env, lost):
    source = _named_project(tmp_path, ("", ["Тримач їжака.stl", "Кришка v1.2"]))
    assert _sent_name(env, source, lost) == "Тримач їжака + Кришка v1.2.gcode.3mf"


def test_a_lost_name_tells_the_sent_plate_from_the_others(tmp_path, env):
    source = _named_project(tmp_path, ("", ["Тіло.STEP"]), ("Мала", ["Гайка.stl"]), ("", ["Болт"]))
    assert _sent_name(env, source, ".gcode.3mf", 1) == "Тіло_plate_1.gcode.3mf"
    assert _sent_name(env, source, ".gcode.3mf", 2) == "Гайка_Мала.gcode.3mf"
    assert _sent_name(env, source, ".gcode.3mf", 0) == "Тіло + Гайка + Болт.gcode.3mf"  # all plates


def test_a_recovered_name_is_one_the_server_takes(tmp_path, env):
    source = _named_project(tmp_path, ("", ["a/b: &quot;Їжак&quot;?. ", *[f"Деталь номер {i}" for i in range(40)]]))
    name = _sent_name(env, source, ".gcode.3mf")
    assert name.startswith("ab Їжак + Деталь номер 0 + ") and name.endswith("....gcode.3mf")
    assert len(name.encode("utf-8")) <= 200 and not set(name) & set('<>:"/\\|?*')


def test_a_project_that_names_nothing_is_a_plate(tmp_path, env):
    assert _sent_name(env, _project(tmp_path), ".gcode.3mf") == "plate.gcode.3mf"


@pytest.mark.parametrize("given", ["Тримач їжака.gcode.3mf", "Тримач їжака", "plate"])
def test_a_name_orcaslicer_gave_is_kept(tmp_path, env, given):
    source = _named_project(tmp_path, ("Перша", ["Інше.stl"]))
    assert _sent_name(env, source, given) == given.removesuffix(".gcode.3mf") + ".gcode.3mf"


# -- the gate before any I/O (§6.2 step 2, §10) ---------------------------------------------------------------------


def test_an_unsupported_host_sends_nothing(tmp_path, env):
    client = Client()
    outcome = env.run(_print(tmp_path), client, writable=False)
    assert outcome.result == "refused" and outcome.code == "host_version"
    assert client.calls == [] and env.journal.records() == []


def test_a_queue_action_the_key_may_not_take_is_refused_before_the_upload(tmp_path, env):
    caps = Capabilities(**{**CAPS.__dict__, "features": {"library_upload": True, "submissions": False}})
    client = Client()
    outcome = env.run(_print(tmp_path), client, caps=caps)
    assert outcome.result == "refused" and outcome.code == "not_permitted" and client.calls == []


def test_a_disabled_connector_sends_nothing(tmp_path, env):
    caps = Capabilities(**{**CAPS.__dict__, "enabled": False})
    client = Client()
    outcome = env.run(_print(tmp_path), client, caps=caps)
    assert outcome.result == "refused" and outcome.code == "connector_disabled" and client.calls == []


def test_the_autoqueue_takes_no_nozzle_offset_choice(tmp_path, env):
    request = Request.manual(_project(tmp_path, (1,)), "part.gcode.3mf", Target.auto("X1C"))
    client = Client()
    choice = Choice("queue_asap", (1,), options={"nozzle_offset_cali": "on"})
    outcome = env.run(request, client, choose=lambda o: choice)
    assert outcome.result == "refused" and outcome.code == "option_not_for_autoqueue" and client.calls == []


# -- the export folder's send: the AutoQueue, for the model the file was sliced for (owner, 2026-12-06) -------------

AUTO_CAPS = Capabilities(**{**CAPS.__dict__, "features": {**CAPS.features, "auto_model_from_file": True}})


def test_the_export_folders_send_offers_the_autoqueue_with_every_plate_and_names_no_model(tmp_path, env):
    offers = []
    request = Request.manual(_project(tmp_path, (1, 2)), "part.gcode.3mf", Target.auto())
    client = Client()

    def choose(offer):
        offers.append(offer)
        return Choice("queue_asap", offer.proposed)

    outcome = env.run(request, client, caps=AUTO_CAPS, choose=choose)

    assert offers[0].proposed == (1, 2) and offers[0].default_action == "queue_asap"
    assert outcome.result == "accepted"
    entries = client.calls[1][1]["entries"]
    assert [entry["plate_id"] for entry in entries] == [1, 2]
    # The server reads the model from the file; the plugin names none.
    assert all(entry["target"] == {"kind": "auto"} and entry["action"] == "queue_asap" for entry in entries)


def test_a_model_left_to_the_file_needs_a_server_that_reads_it(tmp_path, env):
    # A BamDude from before auto_model_from_file would refuse an AutoQueue target without a model: said before the
    # copy, the window or any request.
    client, offers = Client(), []
    request = Request.manual(_project(tmp_path, (1,)), "part.gcode.3mf", Target.auto())
    outcome = env.run(request, client, choose=lambda o: offers.append(o))
    assert outcome.result == "refused" and outcome.code == "auto_model_needs_update"
    assert offers == [] and client.calls == [] and env.journal.records() == []


def test_a_key_that_may_not_use_the_autoqueue_is_refused_before_the_window(tmp_path, env):
    # auto_target is off for a key limited to some printers, or one that may not queue.
    features = {**AUTO_CAPS.features, "auto_target": False}
    caps = Capabilities(**{**AUTO_CAPS.__dict__, "features": features})
    client, offers = Client(), []
    request = Request.manual(_project(tmp_path, (1,)), "part.gcode.3mf", Target.auto())
    outcome = env.run(request, client, caps=caps, choose=lambda o: offers.append(o))
    assert outcome.result == "refused" and outcome.code == "auto_not_permitted"
    assert offers == [] and client.calls == []


def test_a_named_autoqueue_model_still_goes_out_as_named():
    assert Target.auto("X1C").wire() == {"kind": "auto", "target_model": "X1C"}
    assert Target.auto().wire() == {"kind": "auto"}


# -- the server's answer (§6.2 steps 9-11) --------------------------------------------------------------------------


def test_an_upload_whose_bytes_the_server_hashed_otherwise_is_not_submitted(tmp_path, env):
    client = Client(upload={"id": 41, "file_hash": "0" * 64})
    outcome = env.run(_print(tmp_path), client)
    assert outcome.result == "refused" and outcome.code == "hash_mismatch"
    assert [c[0] for c in client.calls] == ["upload"]


def test_a_refused_upload_is_the_servers_sentence(tmp_path, env):
    client = Client(upload=HttpError(413, "upload_too_large", "Too large"))
    outcome = env.run(_print(tmp_path), client)
    assert outcome.result == "refused" and outcome.code == "upload_too_large" and outcome.message == "Too large"
    (record,) = env.journal.records()
    assert record.phase == "finished" and record.error == "upload_too_large"


def test_work_still_running_is_asked_about_until_it_ends(tmp_path, env):
    done = (200, {"operation_id": "x", "state": "complete", "entries": []})
    client = Client(submit=lambda body: (202, {"state": "processing"}), gets=[(202, {"state": "processing"}), done])
    outcome = env.run(_print(tmp_path), client)
    assert outcome.result == "accepted"
    assert [c[0] for c in client.calls] == ["upload", "submit", "get", "get"]


def test_work_still_running_at_the_deadline_is_unknown_not_failed(tmp_path, env):
    client = Client(submit=lambda body: (202, {"state": "processing"}))
    outcome = env.run(_print(tmp_path), client, deadline=0.05)
    assert outcome.result == "unknown"
    (record,) = env.journal.records()
    assert record.phase == "unknown"


def test_a_submit_whose_answer_was_lost_is_unknown(tmp_path, env):
    client = Client(submit=TransportError("timeout"))
    outcome = env.run(_print(tmp_path), client)
    assert outcome.result == "unknown"
    (record,) = env.journal.records()
    assert record.phase == "unknown" and record.body is not None


def test_a_refused_submit_keeps_the_file_in_the_library(tmp_path, env):
    client = Client(submit=HttpError(409, "context_changed", "Another context"))
    outcome = env.run(_print(tmp_path), client)
    assert outcome.result == "refused" and outcome.code == "context_changed"
    (record,) = env.journal.records()
    assert record.phase == "finished" and record.library_file_id == 41 and record.error == "context_changed"


def test_a_partial_answer_says_so(tmp_path, env):
    partial = (201, {"state": "partial", "entries": [{"entry_id": "e", "state": "rejected"}]})
    outcome = env.run(_print(tmp_path), Client(submit=lambda body: partial))
    assert outcome.result == "accepted" and outcome.code == "partial"


# -- cancellation (§6.2, RF-6) ----------------------------------------------------------------------------------------


def test_a_closed_window_sends_nothing(tmp_path, env):
    client = Client()
    outcome = env.run(_print(tmp_path), client, choose=lambda o: None)
    assert outcome.result == "cancelled" and client.calls == [] and env.journal.records() == []


def test_a_cancel_during_the_upload_queues_nothing(tmp_path, env):
    cancel = threading.Event()
    client = Client()
    client.during_upload = cancel.set
    outcome = env.run(_print(tmp_path), client, cancel=cancel)
    assert outcome.result == "cancelled" and [c[0] for c in client.calls] == ["upload"]
    (record,) = env.journal.records()
    assert record.phase == "finished" and record.error == "cancelled"


def test_a_cancel_after_the_submit_went_out_asks_the_server_to_stop(tmp_path, env):
    cancel = threading.Event()

    def submitted(body):
        cancel.set()
        return 202, {"state": "processing"}

    client = Client(submit=submitted)
    outcome = env.run(_print(tmp_path), client, cancel=cancel)
    assert outcome.result == "cancelled" and [c[0] for c in client.calls] == ["upload", "submit", "cancel"]


def test_the_staged_copy_is_removed_when_the_operation_ends(tmp_path, env):
    import os

    env.run(_print(tmp_path), Client())
    assert [n for n in os.listdir(env.staging) if not n.startswith(".")] == []


# -- one upload at a time (§6.2 step 3) ------------------------------------------------------------------------------


def test_a_second_upload_waits_for_the_first():
    gate = UploadGate()
    order = []
    with gate.slot(threading.Event(), deadline=1.0):
        worker = threading.Thread(target=lambda: order.append(gate.slot(threading.Event(), 1.0).__enter__()))
        worker.start()
        time.sleep(0.1)
        assert order == []
    worker.join(2)
    assert order == [True]


def test_a_second_upload_gives_up_at_its_deadline():
    gate = UploadGate()
    with (
        gate.slot(threading.Event(), deadline=1.0),
        pytest.raises(TimeoutError),
        gate.slot(threading.Event(), deadline=0.05),
    ):
        pass


# -- options from Orca's print dialog (§6.3; rc SelectMachine PrintOption::getValueInt) -------------------------------


class Params:
    auto_bed_leveling = 1
    auto_flow_cali = 2
    auto_offset_cali = 0
    task_vibration_cali = False
    task_record_timelapse = True
    task_layer_inspect = False


def test_orcas_option_codes_read_as_off_on_auto():
    options, warnings = options_from_params(Params())
    assert options == {
        "bed_levelling": "on",
        "flow_cali": "auto",
        "nozzle_offset_cali": "off",
        "timelapse": True,
        "layer_inspect": False,
    }
    assert warnings == ()


def test_an_unknown_option_code_is_refused_by_name():
    params = Params()
    params.auto_flow_cali = 3
    with pytest.raises(OptionError) as refused:
        options_from_params(params)
    assert refused.value.option == "flow_cali"


def test_vibration_calibration_is_a_named_warning():
    params = Params()
    params.task_vibration_cali = True
    _options, warnings = options_from_params(params)
    assert warnings == ("vibration_cali_unsupported",)


# -- pinned slots (§6.3: only what Orca named, only on a topology the fresh state confirms) ----------------------------

from orca_bamdude.submit import FilamentError, pinned_mapping  # noqa: E402


class Mapped:
    def __init__(self, mapping2):
        self.ams_mapping2 = mapping2


A1_MINI = {"nozzles": [{"nozzle_diameter": "0.4"}], "vt_tray": [{"id": 254, "tray_type": "PETG"}]}
TWO_AMS = {
    "nozzles": [{"nozzle_diameter": "0.4"}],
    "ams": [{"id": 0, "tray": [{"id": 0}, {"id": 1}, {"id": 2}, {"id": 3}]}, {"id": 1, "tray": [{"id": 0}]}],
}


def test_the_external_spool_orca_chose_is_the_one_holder_bamdude_reported():
    # P0, A1 mini: filament 1 on the external spool, the other three unused.
    unused = '{"ams_id":255,"slot_id":255}'
    raw = f'[{{"ams_id":255,"slot_id":0}},{unused},{unused},{unused}]'
    assert pinned_mapping(Mapped(raw), A1_MINI) == (254, -1, -1, -1)
    # As BamDude reports it: two nozzle entries for every printer, the second blank on one with a single nozzle.
    reported = {**A1_MINI, "nozzles": [{"nozzle_diameter": "0.4"}, {"nozzle_type": "", "nozzle_diameter": ""}]}
    assert pinned_mapping(Mapped(raw), reported) == (254, -1, -1, -1)


def test_ams_slots_become_bamdudes_source_ids():
    assert pinned_mapping(Mapped('[{"ams_id":0,"slot_id":2},{"ams_id":1,"slot_id":0}]'), TWO_AMS) == (2, 4)


def test_an_ams_ht_is_its_own_unit_id():
    status = {"nozzles": [{}], "ams": [{"id": 128, "tray": [{"id": 0}]}]}
    assert pinned_mapping(Mapped('[{"ams_id":128,"slot_id":0}]'), status) == (128,)


@pytest.mark.parametrize(
    "raw,status",
    [
        ('[{"ams_id":2,"slot_id":0}]', TWO_AMS),  # a unit the fresh state does not hold
        ('[{"ams_id":1,"slot_id":3}]', TWO_AMS),  # a slot it does not hold
        (  # two nozzles (a second one's temperature) and one holder: Orca was shown no external spool
            '[{"ams_id":255,"slot_id":0}]',
            {"nozzles": [{}, {}], "temperatures": {"nozzle_2": 30.0}, "vt_tray": [{"id": 254, "tray_type": "PLA"}]},
        ),
        ('[{"ams_id":255,"slot_id":0}]', {"nozzles": [{}], "vt_tray": [{"id": 254}, {"id": 255}]}),
        ('[{"ams_id":254,"slot_id":0}]', A1_MINI),
        ('[{"ams_id":"0","slot_id":0}]', TWO_AMS),
        ("not json", TWO_AMS),
    ],
)
def test_a_slot_the_fresh_state_cannot_confirm_is_refused_not_guessed(raw, status):
    with pytest.raises(FilamentError):
        pinned_mapping(Mapped(raw), status)


X2D = {  # two extruders BamDude can describe whole, so Orca was shown both external holders (dialect.vir_slot)
    "nozzles": [{}, {}],
    "temperatures": {"nozzle": 30.0, "nozzle_target": 0.0, "nozzle_2": 30.0, "nozzle_2_target": 0.0},
    "active_extruder": 0,
    "ams": [{"id": 0, "tray": [{"id": 0}]}],
    "vt_tray": [{"id": 254, "tray_type": "PLA"}, {"id": 255, "tray_type": None}],
}


def test_on_two_extruders_an_external_spool_orca_chose_is_its_own_holder():
    # rc _parse_tray_info names an external spool by its holder's id: 254 the left one, 255 the main (right) one.
    assert pinned_mapping(Mapped('[{"ams_id":254,"slot_id":0},{"ams_id":0,"slot_id":0}]'), X2D) == (254, 0)


def test_on_two_extruders_an_empty_holder_is_refused():
    with pytest.raises(FilamentError):
        pinned_mapping(Mapped('[{"ams_id":255,"slot_id":0}]'), X2D)


@pytest.mark.parametrize("raw", ["", "[]", '[{"ams_id":255,"slot_id":255}]', None])
def test_no_named_slot_is_nothing_to_pin(raw):
    assert pinned_mapping(Mapped(raw), TWO_AMS) is None


def test_a_pinned_choice_sends_exactly_orcas_slots_for_one_plate(tmp_path, env):
    request = Request.native_print(_project(tmp_path, (2,)), "Cube_plate_2", PRINTER, plate_index=2, pins=(2, -1))
    client = Client()
    choice = Choice("queue_asap", (2,), filament={"mode": "pinned", "ams_mapping": [2, -1]})
    assert env.run(request, client, choose=lambda o: choice).result == "accepted"
    assert client.calls[1][1]["entries"][0]["filament"] == {"mode": "pinned", "ams_mapping": [2, -1]}


@pytest.mark.parametrize(
    "pins,plates,filament",
    [
        (None, (2,), {"mode": "pinned", "ams_mapping": [2]}),  # Orca named no slot
        ((2,), (2,), {"mode": "pinned", "ams_mapping": [3]}),  # not what Orca named
        ((2,), (1, 2), {"mode": "pinned", "ams_mapping": [2]}),  # Orca's mapping is one plate's
    ],
)
def test_a_pin_orca_did_not_name_is_refused(tmp_path, env, pins, plates, filament):
    request = Request.native_print(_project(tmp_path, (1, 2)), "Cube", PRINTER, plate_index=2, pins=pins)
    client = Client()
    outcome = env.run(request, client, choose=lambda o: Choice("queue_asap", plates, filament=filament))
    assert outcome.result == "refused" and outcome.code == "filament" and client.calls == []


# -- the journal cannot be written (another OrcaSlicer process holds its lock): nothing goes out unrecorded -----------

from orca_bamdude.journal import JournalError  # noqa: E402


def test_a_send_the_journal_cannot_record_sends_nothing(tmp_path, env, monkeypatch):
    def busy(*args, **kwargs):
        raise JournalError("busy")

    monkeypatch.setattr(env.journal, "create", busy)
    client = Client()
    outcome = env.run(_print(tmp_path), client)
    assert outcome.result == "refused" and outcome.code == "journal_busy" and client.calls == []


def test_a_submit_the_journal_cannot_record_first_is_not_sent(tmp_path, env, monkeypatch):
    update = env.journal.update

    def busy_at_submit(operation_id, mutate):
        probe = type("Probe", (), {})()
        mutate(probe)
        if getattr(probe, "phase", None) == "submitting":
            raise JournalError("busy")
        return update(operation_id, mutate)

    monkeypatch.setattr(env.journal, "update", busy_at_submit)
    client = Client()
    outcome = env.run(_print(tmp_path), client)
    assert outcome.result == "refused" and outcome.code == "journal_busy"
    assert [c[0] for c in client.calls] == ["upload"]  # the file is in the library; nothing was queued


def test_an_answer_the_journal_cannot_record_is_still_the_answer(tmp_path, env, monkeypatch):
    update = env.journal.update

    def busy_after_submit(operation_id, mutate):
        probe = type("Probe", (), {})()
        mutate(probe)
        if getattr(probe, "phase", None) == "accepted":
            raise JournalError("busy")
        return update(operation_id, mutate)

    monkeypatch.setattr(env.journal, "update", busy_after_submit)
    outcome = env.run(_print(tmp_path), Client())
    assert outcome.result == "accepted"
    (record,) = env.journal.records()
    assert record.phase == "submitting"  # still pending: the history reconciles it with the server


# -- the H3 review: an answer that proves nothing is unknown, a cancel survives a lost reply, a full disk is no refusal


@pytest.mark.parametrize("error", [HttpError(502, "http_error", ""), HttpError(504, "http_error", "")])
def test_a_gateway_error_after_the_submit_went_out_is_unknown_not_refused(tmp_path, env, error):
    # H3 review R1: a proxy's 502 proves nothing about the server, which may already have queued the work.
    from orca_bamdude.recovery import actions_for

    outcome = env.run(_print(tmp_path), Client(submit=error))
    assert outcome.result == "unknown"
    (record,) = env.journal.records()
    assert record.phase == "unknown" and record.body is not None
    assert actions_for(record, env.journal) == ("reconcile",)


def test_the_servers_own_refusal_before_anything_is_still_final(tmp_path, env):
    outcome = env.run(_print(tmp_path), Client(submit=HttpError(503, "connector_disabled", "Off")))
    assert outcome.result == "refused" and outcome.code == "connector_disabled"


def test_a_cancel_is_sent_even_when_the_submits_reply_is_lost(tmp_path, env):
    # H3 review R2: the person cancelled while the submit was out, and its reply never came.
    cancel = threading.Event()

    def lost(body):
        cancel.set()
        raise TransportError("connect")

    client = Client(submit=lost)
    outcome = env.run(_print(tmp_path), client, cancel=cancel)
    assert [c[0] for c in client.calls] == ["upload", "submit", "cancel"]
    assert outcome.result == "cancelled"
    (record,) = env.journal.records()
    assert record.phase == "finished"


def test_a_full_disk_when_noting_the_answer_keeps_the_answer(tmp_path, env, monkeypatch):
    # H3 review R3: the server queued it; the journal's write of that fact failed with a plain OSError.
    import errno

    update = env.journal.update

    def full_at_accepted(operation_id, mutate):
        probe = type("Probe", (), {})()
        mutate(probe)
        if getattr(probe, "phase", None) == "accepted":
            raise OSError(errno.ENOSPC, "No space left on device")
        return update(operation_id, mutate)

    monkeypatch.setattr(env.journal, "update", full_at_accepted)
    outcome = env.run(_print(tmp_path), Client())
    assert outcome.result == "accepted"
    (record,) = env.journal.records()
    assert record.phase == "submitting"


def test_a_full_disk_before_the_upload_sends_nothing(tmp_path, env, monkeypatch):
    def full(*args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(env.journal, "create", full)
    client = Client()
    outcome = env.run(_print(tmp_path), client)
    assert outcome.result == "refused" and outcome.code == "journal" and client.calls == []
    # The log says why, never shown and never the message: a Plugin Hub install's record past MAX_PATH said nothing.
    assert outcome.failure["error"] == "OSError" and outcome.failure["errno"] == 28
    assert outcome.failure["at"].startswith("test_submit.py:") and "space" not in str(outcome.failure)


def test_a_journal_refusal_names_its_stable_reason(tmp_path, env, monkeypatch):
    def stale(*args, **kwargs):
        raise JournalError("stale")

    monkeypatch.setattr(env.journal, "create", stale)
    outcome = env.run(_print(tmp_path), Client())
    assert outcome.code == "journal" and outcome.failure["error"] == "JournalError"
    assert outcome.failure["reason"] == "stale"


def test_a_copy_that_could_not_be_written_says_why_in_the_log(tmp_path, env, monkeypatch):
    staging = send.__globals__["staging"]  # the module ``send`` copies with: the agent tests import the package anew

    def broken(path, *args, **kwargs):
        if str(path).endswith(".part"):
            raise PermissionError(13, "Access is denied", str(path))
        return open(path, *args, **kwargs)

    monkeypatch.setattr(staging, "open", broken, raising=False)
    outcome = env.run(_print(tmp_path), Client())
    assert outcome.code == "disk_error" and outcome.failure["error"] == "PermissionError"
    assert outcome.failure["errno"] == 13 and "denied" not in str(outcome.failure)


# -- the library folder (the folder travels with the choice; the notice names where the file is) ---------------------

FOLDERS = Capabilities(
    server_id=CAPS.server_id,
    storage_epoch=CAPS.storage_epoch,
    actor_id=CAPS.actor_id,
    server_version=CAPS.server_version,
    enabled=True,
    features={**CAPS.features, "library_folders": True},
    limits=CAPS.limits,
)


def test_the_chosen_folder_goes_with_the_upload_to_a_server_that_files_into_folders(tmp_path, env):
    client = Client()

    outcome = env.run(_print(tmp_path), client, caps=FOLDERS, choose=lambda o: Choice("library_only", (), folder_id=12))

    assert outcome.result == "accepted" and client.folder_ids == [12]


def test_a_server_that_does_not_file_into_folders_is_sent_no_folder(tmp_path, env):
    client = Client()

    env.run(_print(tmp_path), client, choose=lambda o: Choice("library_only", (), folder_id=12))

    assert client.folder_ids == [None]


def test_a_queued_file_goes_into_the_chosen_folder_too(tmp_path, env):
    client = Client()

    env.run(_print(tmp_path), client, caps=FOLDERS, choose=lambda o: Choice("queue_asap", o.proposed, folder_id=5))

    assert client.folder_ids == [5]


def test_the_library_outcome_carries_the_servers_answer(tmp_path, env):
    client = Client(extra={"folder_id": 12, "folder_path": "Clients / Acme", "folder_fallback": None})

    outcome = env.run(_print(tmp_path), client, caps=FOLDERS, choose=lambda o: Choice("library_only", (), folder_id=12))

    assert outcome.answer["folder_path"] == "Clients / Acme" and outcome.answer["id"] == 41


@pytest.mark.parametrize(
    "answer, notice",
    [
        (None, ("send.library", None)),
        (
            {"outcome": "created", "folder_id": None, "folder_path": None, "folder_fallback": None},
            ("send.library", None),
        ),
        (
            {"outcome": "created", "folder_id": 3, "folder_path": "A / B", "folder_fallback": None},
            ("send.library_folder", "A / B"),
        ),
        (
            {"outcome": "created", "folder_id": None, "folder_path": None, "folder_fallback": "folder_unavailable"},
            ("send.library_fallback", None),
        ),
        (
            {"outcome": "created", "folder_id": None, "folder_path": None, "folder_fallback": "folder_refused"},
            ("send.library_fallback", None),
        ),
        (
            {"outcome": "deduped", "folder_id": 3, "folder_path": "A", "folder_fallback": None},
            ("send.library_already", "A"),
        ),
        (
            {"outcome": "restored", "folder_id": None, "folder_path": None, "folder_fallback": None},
            ("send.library_already", None),
        ),
    ],
)
def test_the_library_notice_says_where_the_file_is(answer, notice):
    assert library_notice(answer) == notice
