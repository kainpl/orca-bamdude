"""The connector contract as the plugin sends it."""

from fakes import json_answer

from orca_bamdude.api import ConnectorClient

MJPEG = "multipart/x-mixed-replace; boundary=frame"


def test_a_camera_is_opened_for_one_printer_and_its_identity(serve):
    server, transport = serve(lambda m, p: (200, {"Content-Type": MJPEG}, iter([b"--frame\r\n"])))

    stream = ConnectorClient(transport).open_camera(7, "uuid-7")
    try:
        assert stream.content_type == MJPEG
    finally:
        stream.close()

    seen = server.seen[0]
    assert seen["path"] == "/base/api/v1/printers/7/camera/stream?fps=5"
    assert seen["headers"]["X-BamDude-Printer-Identity"] == "uuid-7"


def test_status_is_asked_for_at_most_a_hundred_printers(serve):
    server, transport = serve(lambda m, p: json_answer(200, {"7": {"state": "IDLE"}}))

    answer = ConnectorClient(transport).status_batch(list(range(1, 150)))

    assert answer == {7: {"state": "IDLE"}}
    assert server.seen[0]["path"].count("ids=") == 100


def test_the_folders_are_asked_for_and_returned_as_listed(serve):
    rows = [{"id": 3, "parent_id": None, "name": "Clients", "path": "Clients"}]
    server, transport = serve(lambda m, p: json_answer(200, {"folders": rows}))

    assert ConnectorClient(transport).folders() == rows
    assert server.seen[0]["method"] == "GET"
    assert server.seen[0]["path"] == "/base/api/v1/connector/folders"


def test_an_answer_without_a_folder_list_is_no_folders(serve):
    _server, transport = serve(lambda m, p: json_answer(200, {"folders": "nope"}))

    assert ConnectorClient(transport).folders() == []


def test_an_upload_names_its_folder_only_when_there_is_one(serve, tmp_path):
    server, transport = serve(lambda m, p: json_answer(200, {"id": 1}))
    path = tmp_path / "plate.gcode.3mf"
    path.write_bytes(b"PK")
    client = ConnectorClient(transport)

    client.upload(str(path), "plate.gcode.3mf", 2, folder_id=12)
    client.upload(str(path), "plate.gcode.3mf", 2)

    assert server.seen[0]["path"] == "/base/api/v1/connector/files?filename=plate.gcode.3mf&folder_id=12"
    assert server.seen[1]["path"] == "/base/api/v1/connector/files?filename=plate.gcode.3mf"
