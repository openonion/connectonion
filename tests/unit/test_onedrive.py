"""A file into a OneDrive/SharePoint folder that someone shared by link (#3679).

A partner sent a `-my.sharepoint.com/:f:/g/personal/...` folder link and asked
for a PDF in it. co had no command for that, `co teams` refuses personal
accounts, and the browser fallback could not start. These tests stand in for
Microsoft Graph's /shares API.
"""

import os
from unittest.mock import MagicMock, patch

import pytest

from connectonion.useful_tools import onedrive as onedrive_module
from connectonion.useful_tools.onedrive import OneDrive, share_id

LINK = "https://contoso-my.sharepoint.com/:f:/g/personal/dana_contoso_com/EaBcD?e=xyz"
FOLDER = {"id": "F1", "name": "Signed letters", "folder": {"childCount": 1},
          "parentReference": {"driveId": "D1"}}
REPORT = {"id": "I1", "name": "report.pdf", "size": 2048, "file": {},
          "@microsoft.graph.downloadUrl": "https://download.example/report"}


@pytest.fixture(autouse=True)
def credentials(monkeypatch):
    monkeypatch.setenv("MICROSOFT_SCOPES", "Mail.ReadWrite,Files.ReadWrite.All")
    monkeypatch.setenv("MICROSOFT_ACCESS_TOKEN", "token")
    from connectonion.useful_tools.outlook import Outlook
    monkeypatch.setattr(Outlook, "_refresh_via_backend", lambda self, rt: "fresh")


def graph(monkeypatch, routes):
    """httpx.request stand-in: {(METHOD, path suffix): (status, body)}; records each call."""
    calls = []

    def request(method, url, headers=None, **kwargs):
        calls.append({"method": method, "url": url, "headers": headers, **kwargs})
        for (m, suffix), (status, body) in routes.items():
            if m == method and url.split("?")[0].endswith(suffix):
                return MagicMock(status_code=status, headers={}, text="x", json=MagicMock(return_value=body))
        raise AssertionError(f"unexpected {method} {url}")

    monkeypatch.setattr("connectonion.useful_tools.outlook.httpx.request", request)
    return calls


def test_a_share_link_becomes_graph_s_share_id():
    # The example in Graph's own "Access shared items" documentation.
    assert share_id("https://onedrive.live.com/redir?resid=1231244193912!12&authKey=1201919!12921!1") == (
        "u!aHR0cHM6Ly9vbmVkcml2ZS5saXZlLmNvbS9yZWRpcj9yZXNpZD0xMjMxMjQ0MTkzOTEyITEyJmF1dGhLZXk9MTIwMTkxOSExMjkyMSEx")


def test_without_a_file_scope_it_names_the_sign_in():
    with patch.dict(os.environ, {"MICROSOFT_SCOPES": "Mail.ReadWrite,Mail.Send"}):
        with pytest.raises(ValueError, match="co auth microsoft"):
            OneDrive()


def test_put_uploads_into_the_shared_folder_and_keeps_an_existing_file(monkeypatch, tmp_path):
    letter = tmp_path / "signed-letter.pdf"
    letter.write_bytes(b"%PDF-1.7 signed")
    calls = graph(monkeypatch, {
        ("GET", f"/shares/{share_id(LINK)}/driveItem"): (200, FOLDER),
        ("PUT", "/drives/D1/items/F1:/signed-letter.pdf:/content"): (201, {"name": "signed-letter.pdf", "size": 15}),
    })

    item = OneDrive().upload_to_shared(str(letter), LINK)

    put = calls[-1]
    assert item["name"] == "signed-letter.pdf"
    assert "conflictBehavior=fail" in put["url"]
    assert put["content"] == b"%PDF-1.7 signed"
    assert put["headers"]["Content-Type"] == "application/pdf"


def test_a_name_already_in_the_folder_is_not_replaced_without_asking(monkeypatch, tmp_path):
    letter = tmp_path / "signed-letter.pdf"
    letter.write_bytes(b"%PDF")
    graph(monkeypatch, {("GET", "/driveItem"): (200, FOLDER), ("PUT", ":/content"): (409, {})})

    with pytest.raises(ValueError, match="nothing was replaced.*--replace"):
        OneDrive().upload_to_shared(str(letter), LINK)


def test_a_link_that_does_not_allow_editing_says_so(monkeypatch, tmp_path):
    letter = tmp_path / "a.pdf"
    letter.write_bytes(b"%PDF")
    graph(monkeypatch, {("GET", "/driveItem"): (200, FOLDER), ("PUT", ":/content"): (403, {})})

    with pytest.raises(ValueError, match="does not let the signed-in account add files"):
        OneDrive().upload_to_shared(str(letter), LINK)


def test_a_file_link_is_not_a_folder_to_upload_into(monkeypatch, tmp_path):
    letter = tmp_path / "a.pdf"
    letter.write_bytes(b"%PDF")
    graph(monkeypatch, {("GET", "/driveItem"): (200, {**REPORT, "parentReference": {"driveId": "D1"}})})

    with pytest.raises(ValueError, match="link is to a file, not a folder"):
        OneDrive().upload_to_shared(str(letter), LINK)


def test_a_large_file_goes_up_in_ordered_chunks(monkeypatch, tmp_path):
    big = tmp_path / "scan.pdf"
    big.write_bytes(b"x" * (onedrive_module.CHUNK + 10))
    graph(monkeypatch, {("GET", "/driveItem"): (200, FOLDER),
                        ("POST", ":/createUploadSession"): (200, {"uploadUrl": "https://upload.example/s"})})
    monkeypatch.setattr(onedrive_module, "SIMPLE_UPLOAD_LIMIT", 1)
    ranges = []

    def put(url, content, timeout, headers):
        ranges.append(headers["Content-Range"])
        done = len(ranges) == 2
        return MagicMock(status_code=201 if done else 202, json=MagicMock(return_value={"name": "scan.pdf"}),
                         raise_for_status=MagicMock())

    monkeypatch.setattr(onedrive_module.httpx, "put", put)

    assert OneDrive().upload_to_shared(str(big), LINK)["name"] == "scan.pdf"
    total = onedrive_module.CHUNK + 10
    assert ranges == [f"bytes 0-{onedrive_module.CHUNK - 1}/{total}",
                      f"bytes {onedrive_module.CHUNK}-{total - 1}/{total}"]


def test_ls_lists_the_folder_and_get_saves_one_file_without_overwriting(monkeypatch, tmp_path):
    graph(monkeypatch, {("GET", "/driveItem"): (200, FOLDER),
                        ("GET", "/drives/D1/items/F1/children"): (200, {"value": [REPORT]})})

    class Download:
        def __enter__(self):
            return MagicMock(raise_for_status=MagicMock(), iter_bytes=lambda: [b"%PDF-", b"1.7"])

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(onedrive_module.httpx, "stream", lambda *a, **k: Download())
    drive = OneDrive()

    assert [item["name"] for item in drive.list_shared(LINK)] == ["report.pdf"]
    saved = drive.download_shared(LINK, "report.pdf", str(tmp_path))
    assert open(saved, "rb").read() == b"%PDF-1.7"
    with pytest.raises(ValueError, match="already exists"):
        drive.download_shared(LINK, "report.pdf", str(tmp_path))
    with pytest.raises(ValueError, match="No file named 'other.pdf'"):
        drive.download_shared(LINK, "other.pdf", str(tmp_path))


def test_a_download_cut_off_part_way_leaves_no_half_file(monkeypatch, tmp_path):
    graph(monkeypatch, {("GET", "/driveItem"): (200, FOLDER),
                        ("GET", "/drives/D1/items/F1/children"): (200, {"value": [REPORT]})})

    def broken():
        yield b"%PDF-"
        raise onedrive_module.httpx.ReadError("connection reset")

    class Download:
        def __enter__(self):
            return MagicMock(raise_for_status=MagicMock(), iter_bytes=broken)

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(onedrive_module.httpx, "stream", lambda *a, **k: Download())
    with pytest.raises(onedrive_module.httpx.ReadError):
        OneDrive().download_shared(LINK, "report.pdf", str(tmp_path))
    assert not (tmp_path / "report.pdf").exists()


def test_the_cli_says_what_went_wrong_and_what_to_run_next(monkeypatch, tmp_path, capsys):
    import typer

    from connectonion.cli.commands import onedrive_commands
    graph(monkeypatch, {("GET", "/driveItem"): (404, {})})

    with pytest.raises(typer.Exit):
        onedrive_commands.handle_onedrive_ls(LINK)

    err = capsys.readouterr().err
    assert "found nothing at this link" in err and "Next:" in err


def test_a_refused_download_does_not_print_its_address(monkeypatch, tmp_path):
    """The download address opens the file without a sign-in, and raise_for_status() put it in the message."""
    secret = "https://files.example/report.pdf?tempauth=secret"

    class Refused:
        def __enter__(self):
            return onedrive_module.httpx.Response(410, request=onedrive_module.httpx.Request("GET", secret))

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(onedrive_module.httpx, "stream", lambda *a, **k: Refused())
    with pytest.raises(ValueError, match="HTTP 410") as refused:
        onedrive_module.save_item({"name": "report.pdf", "@microsoft.graph.downloadUrl": secret}, str(tmp_path))
    assert "tempauth" not in str(refused.value) and not list(tmp_path.iterdir())
