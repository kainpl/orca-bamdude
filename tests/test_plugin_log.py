"""The plugin's own log (``plugin_log``) and the OrcaSlicer versions that may send (spec r2 §10; owner, 2026-12-05)."""

import datetime

import pytest

from orca_bamdude import plugin_log
from orca_bamdude.plugin_log import PluginLog, error_fields
from orca_bamdude.service import host_sends, host_version_key
from orca_bamdude.transport import HttpError, TransportError

STAMP = datetime.datetime(2026, 12, 5, 15, 20, 46, 155000, tzinfo=datetime.timezone(datetime.timedelta(hours=2)))


def _log(tmp_path, storage=True):
    folder = {"path": str(tmp_path) if storage else None}
    return PluginLog(lambda: folder["path"], clock=lambda: STAMP), folder


def _text(tmp_path):
    return (tmp_path / "logs" / "orca-bamdude.log").read_text(encoding="utf-8")


def test_a_line_is_the_time_the_event_and_its_fields_quoted_only_when_needed(tmp_path):
    log, _ = _log(tmp_path)
    log.write("send", result="refused", code="host_version", file="Cube v2.gcode.3mf", printer=None)
    assert _text(tmp_path) == (
        '2026-12-05T15:20:46.155+02:00 send result=refused code=host_version file="Cube v2.gcode.3mf"\n'
    )


def test_a_line_never_breaks_in_two(tmp_path):
    log, _ = _log(tmp_path)
    log.write("notice", text="one\ntwo\r\nthree")
    assert len(_text(tmp_path).splitlines()) == 1


def test_lines_before_the_storage_is_known_are_written_with_the_first_after(tmp_path):
    log, folder = _log(tmp_path, storage=False)
    log.write("host", orcaslicer="2.5.3", sending="on")
    assert not (tmp_path / "logs").exists()
    folder["path"] = str(tmp_path)
    log.write("send", result="accepted")
    lines = _text(tmp_path).splitlines()
    assert [line.split()[1] for line in lines] == ["host", "send"]


def test_the_file_rotates_and_keeps_two_older_ones(tmp_path, monkeypatch):
    monkeypatch.setattr(plugin_log, "MAX_BYTES", 200)
    log, _ = _log(tmp_path)
    for index in range(40):
        log.write("notice", text=f"line {index}")
    names = sorted(p.name for p in (tmp_path / "logs").iterdir())
    assert names == ["orca-bamdude.log", "orca-bamdude.log.1", "orca-bamdude.log.2"]
    assert "line 39" in _text(tmp_path)


def test_a_folder_it_cannot_write_drops_nothing_it_can_keep_and_raises_nothing(tmp_path):
    blocker = tmp_path / "logs"
    blocker.write_text("a file where the folder should be", encoding="utf-8")
    log, _ = _log(tmp_path)
    log.write("send", result="refused")  # no exception
    blocker.unlink()
    log.write("send", result="accepted")
    assert [line.split()[2] for line in _text(tmp_path).splitlines()] == ["result=refused", "result=accepted"]


def test_an_exception_is_logged_by_its_class_status_code_and_kind_never_its_message():
    try:
        raise HttpError(403, "forbidden", "the key bd_secret may not at http://farm.example")
    except HttpError as exc:
        fields = error_fields(exc)
    assert fields["error"] == "HttpError" and fields["status"] == 403 and fields["code"] == "forbidden"
    assert fields["at"].startswith("test_plugin_log.py:")
    assert "bd_secret" not in str(fields) and "farm.example" not in str(fields)
    assert error_fields(TransportError("timeout"))["kind"] == "timeout"


def test_an_os_error_is_logged_by_its_numbers_never_its_path():
    # The journal's record past MAX_PATH on a Plugin Hub install said only code=journal: the number says why.
    try:
        raise FileNotFoundError(2, "The system cannot find the path specified", "C:\\Users\\someone\\x.tmp")
    except OSError as exc:
        exc.winerror = 3  # as Windows sets it; elsewhere the attribute does not exist
        fields = error_fields(exc)
    assert fields["error"] == "FileNotFoundError" and fields["errno"] == 2 and fields["winerror"] == 3
    assert "someone" not in str(fields) and "cannot find" not in str(fields)
    assert error_fields(OSError(28, "No space left on device"))["errno"] == 28
    assert "winerror" not in error_fields(OSError(28, "No space left on device"))  # none set: none said


@pytest.mark.parametrize(
    ("version", "sends"),
    [
        ("2.5.0-rc", True),
        ("2.5.0", True),
        ("2.5.3", True),
        ("2.6.0-dev", True),
        ("3.0.0-alpha", True),
        ("2.5.0-beta", False),
        ("2.5.0-alpha", False),
        ("2.4.9", False),
        ("2.5", False),
        ("", False),
        (None, False),
        ("nightly", False),
    ],
)
def test_sending_is_for_the_verified_orcaslicer_and_every_newer_one(version, sends):
    assert host_sends(version) is sends


def test_versions_are_ordered_dev_alpha_beta_rc_release():
    order = ["2.5.0-dev", "2.5.0-alpha", "2.5.0-beta", "2.5.0-rc", "2.5.0", "2.5.1", "2.10.0"]
    keys = [host_version_key(v) for v in order]
    assert keys == sorted(keys) and len(set(keys)) == len(keys)
