"""co onedrive on the owner's own drive, by path: ls, search, get, put, mkdir, mv, rm.

A stand-in for Microsoft Graph answers exact requests, so a path that is
encoded or addressed another way fails here instead of on somebody's drive.
"""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.useful_tools import onedrive as onedrive_module
from connectonion.useful_tools.gdrive import GDrive
from connectonion.useful_tools.onedrive import OneDrive

GRAPH = "https://graph.microsoft.com/v1.0"
ROOT = "/me/drive/root"
FAIL = {"@microsoft.graph.conflictBehavior": "fail"}


def folder(id, name, **more):
    return {"id": id, "name": name, "folder": {}, "lastModifiedDateTime": "2026-12-01T09:30:00Z", **more}


def file(id, name, **more):
    return {"id": id, "name": name, "size": 2048, "file": {"mimeType": "application/pdf"},
            "lastModifiedDateTime": "2026-12-02T10:00:00Z", "webUrl": f"https://onedrive.example/{id}",
            "@microsoft.graph.downloadUrl": f"https://download.example/{id}?tempauth=secret", **more}


DOCS, YEAR, REPORT = folder("D", "Documents"), folder("Y", "2026"), file("R", "report.pdf")


@pytest.fixture(autouse=True)
def credentials(monkeypatch):
    monkeypatch.setenv("MICROSOFT_SCOPES", "Mail.ReadWrite,Files.Read.All,Files.ReadWrite")
    monkeypatch.setenv("MICROSOFT_ACCESS_TOKEN", "token")
    from connectonion.useful_tools.outlook import Outlook
    monkeypatch.setattr(Outlook, "_refresh_via_backend", lambda self, rt: "fresh")


@pytest.fixture
def graph(monkeypatch):
    """Answers {"GET /me/drive/root": body or (status, body)}, records requests; anything else is a 404."""
    fake = SimpleNamespace(answers={}, sent=[])

    def request(method, url, headers=None, **kwargs):
        asked = f"{method} {url.removeprefix(GRAPH)}"
        fake.sent.append((asked, kwargs.get("json", kwargs.get("content"))))
        answer = fake.answers.get(asked, (404, {}))
        status, body = answer if isinstance(answer, tuple) else (200, answer)
        return MagicMock(status_code=status, headers={}, text="" if status == 204 else "x",
                         json=MagicMock(return_value=body))

    monkeypatch.setattr("connectonion.useful_tools.outlook.httpx.request", request)
    return fake


@pytest.fixture
def downloads(monkeypatch):
    asked = []

    class Download:
        def __enter__(self):
            return MagicMock(raise_for_status=MagicMock(), iter_bytes=lambda: [b"%PDF-", b"1.7"])

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(onedrive_module.httpx, "stream", lambda method, url, **_: asked.append(url) or Download())
    return asked


def co(*args):
    return CliRunner().invoke(app, ["onedrive", *args])


@pytest.mark.parametrize("path, address", [
    ("Documents/Tax 2026", "Documents/Tax%202026"),
    ("C# notes/100% done", "C%23%20notes/100%25%20done"),
    ("合同/报告", "%E5%90%88%E5%90%8C/%E6%8A%A5%E5%91%8A"),
    ("Café/Résumé", "Caf%C3%A9/R%C3%A9sum%C3%A9"),
    ("/Documents/2026/", "Documents/2026"),
    ("what?/a+b&c", "what%3F/a%2Bb%26c"),
])
def test_a_path_reaches_graph_encoded_once(graph, path, address):
    graph.answers = {f"GET {ROOT}:/{address}": YEAR, "GET /me/drive/items/Y/children?$top=200": {"value": [REPORT]}}
    assert OneDrive().list_onedrive(path)[0]["path"] == f"{path.strip('/')}/report.pdf"


def test_ls_follows_every_page_and_prints_paths_the_next_command_takes(graph):
    more = "/me/drive/items/D/children?$top=200&$skiptoken=abc"
    graph.answers = {f"GET {ROOT}:/Documents": DOCS,
                     "GET /me/drive/items/D/children?$top=200": {"value": [YEAR], "@odata.nextLink": GRAPH + more},
                     f"GET {more}": {"value": [REPORT]}}
    shown = co("ls", "Documents").stdout.splitlines()
    assert shown[:2] == ["Documents/2026\tfolder\t2026-12-01T09:30", "Documents/report.pdf\t2.0 KB\t2026-12-02T10:00"]


def test_ls_with_nothing_shows_the_top_and_json_keeps_the_download_key_out(graph):
    graph.answers = {f"GET {ROOT}": folder("0", "root"),
                     "GET /me/drive/items/0/children?$top=200": {"value": [DOCS, REPORT]}}
    result = co("ls", "--json")
    rows = [json.loads(line) for line in result.stdout.splitlines()]
    assert [(row["path"], row["type"]) for row in rows] == [("Documents", "folder"), ("report.pdf", "application/pdf")]
    assert "tempauth" not in result.output


def test_a_share_link_still_goes_to_the_shared_folder(graph):
    link = "https://contoso-my.sharepoint.com/:f:/g/personal/dana/EaBcD"
    share = f"GET /shares/{onedrive_module.share_id(link)}/driveItem"
    graph.answers = {share: {**DOCS, "parentReference": {"driveId": "D1"}},
                     "GET /drives/D1/items/D/children?$top=200": {"value": [REPORT]}}
    assert co("ls", link).stdout.splitlines()[0] == "report.pdf\t2.0 KB\t2026-12-02T10:00"
    assert json.loads(co("ls", link, "--json").stdout)["name"] == "report.pdf"


def test_search_escapes_quotes_and_finds_the_folder_graph_left_out(graph):
    placed = {"driveId": "me", "path": "/drive/root:/Client%20A"}
    asked = f"{ROOT}/search(q='dana%27%27s%20plan')"
    graph.answers = {f"GET {asked}?$top=2": {"value": [file("A", "a.pdf", parentReference=placed), file("GONE", "g.pdf")],
                                            "@odata.nextLink": f"{GRAPH}{asked}?$skiptoken=2"},
                     f"GET {asked}?$skiptoken=2": {"value": [file("B", "b.pdf"), file("C", "c.pdf")]},
                     "GET /me/drive/items/B": file("B", "b.pdf", parentReference={"path": "/drive/root:"}),
                     "GET /me/drive/items/C": file("C", "c.pdf", parentReference={"path": "/drive/root:"})}
    assert [found["path"] for found in OneDrive().search_onedrive("dana's plan", last=2)] == ["Client A/a.pdf", "b.pdf"]


def test_search_with_no_match_says_so(graph):
    graph.answers = {f"GET {ROOT}/search(q='nope')?$top=20": {"value": []}}
    result = co("search", "nope")
    assert result.exit_code == 0 and "Nothing in your OneDrive matches nope" in result.stdout


def test_get_saves_the_file_and_never_overwrites(graph, downloads, tmp_path):
    graph.answers = {f"GET {ROOT}:/Documents/report.pdf": REPORT}
    drive = OneDrive()
    assert open(drive.download_from_onedrive("Documents/report.pdf", str(tmp_path)), "rb").read() == b"%PDF-1.7"
    (tmp_path / "report.pdf").write_bytes(b"mine")
    with pytest.raises(ValueError, match="already exists"):
        drive.download_from_onedrive("Documents/report.pdf", str(tmp_path))
    assert (tmp_path / "report.pdf").read_bytes() == b"mine" and len(downloads) == 1


def test_get_of_a_folder_or_of_an_unquoted_name_explains_itself(graph):
    graph.answers = {f"GET {ROOT}:/Documents": DOCS}
    assert "Documents is a folder" in co("get", "Documents").output
    unquoted = co("get", "My", "report.pdf")
    assert unquoted.exit_code == 2 and "quotes" in unquoted.output


@pytest.fixture
def report(tmp_path):
    path = tmp_path / "Q3 #1.pdf"
    path.write_bytes(b"%PDF new")
    return str(path)


def test_put_goes_into_the_folder_and_refuses_a_taken_name(graph, report):
    put = "PUT /me/drive/items/Y:/Q3%20%231.pdf:/content?@microsoft.graph.conflictBehavior="
    graph.answers = {f"GET {ROOT}:/Documents/2026": YEAR, f"{put}fail": (201, file("N", "Q3 #1.pdf"))}
    done = co("put", report, "--in", "Documents/2026")
    assert "Uploaded Documents/2026/Q3 #1.pdf (2.0 KB)" in done.output and "https://onedrive.example/N" in done.output
    assert graph.sent[-1] == (f"{put}fail", b"%PDF new")

    graph.answers.update({f"{put}fail": (409, {}), f"{put}replace": file("N", "Q3 #1.pdf"),
                          f"GET {ROOT}:/Documents/2026/Q3%20%231.pdf": file("N", "Q3 #1.pdf")})
    taken = co("put", report, "--in", "Documents/2026")
    assert taken.exit_code == 1
    assert "Documents/2026/Q3 #1.pdf is already there: a file last changed 2026-12-02" in taken.output
    assert "--replace" in taken.output and "link" not in taken.output
    assert co("put", report, "--in", "Documents/2026", "--replace").exit_code == 0


def test_put_into_a_folder_that_is_not_there_does_not_make_one(graph, report):
    # An upload by path is known to create the missing folder on its way to the file.
    result = co("put", report, "--in", "Documnets")
    assert result.exit_code == 1 and "found nothing at Documnets" in result.output
    assert [asked for asked, _ in graph.sent] == [f"GET {ROOT}:/Documnets"]


def test_a_large_file_uses_the_same_upload_session_as_a_shared_folder(graph, report, monkeypatch):
    monkeypatch.setattr(onedrive_module, "SIMPLE_UPLOAD_LIMIT", 1)
    session = "POST /me/drive/items/0:/Q3%20%231.pdf:/createUploadSession"
    graph.answers = {f"GET {ROOT}": folder("0", "root"), session: {"uploadUrl": "https://upload.example/s"}}
    sent = []
    monkeypatch.setattr(onedrive_module.httpx, "put", lambda url, **kw: sent.append((url, kw["content"])) or MagicMock(
        status_code=201, json=MagicMock(return_value=file("N", "Q3 #1.pdf"))))
    assert OneDrive().upload_to_onedrive(report, "/")["path"] == "Q3 #1.pdf"
    assert graph.sent[-1] == (session, {"item": FAIL}) and sent == [("https://upload.example/s", b"%PDF new")]


@pytest.mark.parametrize("where", [[], ["--in", "Documents", "--to", "https://1drv.ms/f/x"], ["--to", "Documents"]])
def test_put_asks_for_one_place(graph, report, where):
    result = co("put", report, *where)
    assert result.exit_code == 2 and "--in PATH" in result.output and not graph.sent


def test_mkdir_makes_one_folder_and_says_what_has_the_name(graph):
    make = "POST /me/drive/items/D/children"
    graph.answers = {f"GET {ROOT}:/Documents": DOCS, make: (201, folder("N", "税 2026"))}
    assert co("mkdir", "Documents/税 2026").stdout.startswith("created Documents/税 2026\n")
    assert graph.sent[-1] == (make, {"name": "税 2026", "folder": {}, **FAIL})

    graph.answers.update({make: (409, {}), f"GET {ROOT}:/Documents/2026": YEAR})
    taken = co("mkdir", "Documents/2026")
    assert taken.exit_code == 1 and "Documents/2026 is already there, and is a folder" in taken.output


def test_mkdir_inside_a_file_is_refused(graph):
    graph.answers = {f"GET {ROOT}:/report.pdf": REPORT}
    assert "report.pdf is a file, not a folder" in co("mkdir", "report.pdf/new").output


def test_mv_moves_renames_or_both(graph):
    change = "PATCH /me/drive/items/R"
    graph.answers = {f"GET {ROOT}:/Documents/report.pdf": REPORT, f"GET {ROOT}:/Archive": folder("A", "Archive"),
                     f"GET {ROOT}": folder("0", "root"), change: REPORT}
    old = "Documents/report.pdf"
    assert co("mv", old, "--to", "Archive").stdout.startswith(f"moved {old} to Archive/report.pdf\n")
    assert graph.sent[-1] == (change, {**FAIL, "parentReference": {"id": "A"}})
    assert co("mv", old, "--name", "final.pdf").stdout.startswith(f"renamed {old} to Documents/final.pdf\n")
    assert graph.sent[-1] == (change, {**FAIL, "name": "final.pdf"})
    assert co("mv", old, "--to", "/", "--name", "final.pdf").stdout.startswith(f"moved {old} to final.pdf\n")
    assert graph.sent[-1] == (change, {**FAIL, "name": "final.pdf", "parentReference": {"id": "0"}})


def test_mv_onto_a_taken_name_changes_nothing_and_says_what_is_there(graph):
    graph.answers = {f"GET {ROOT}:/draft.pdf": file("X", "draft.pdf"), "PATCH /me/drive/items/X": (409, {}),
                     f"GET {ROOT}:/report.pdf": REPORT}
    result = co("mv", "draft.pdf", "--name", "report.pdf")
    assert result.exit_code == 1 and "report.pdf is already there: a file last changed 2026-12-02" in result.output


@pytest.mark.parametrize("args, why", [
    (["mv", "Documents", "--to", "Documents/2026"], "cannot go inside itself"),
    (["mv", "Documents/report.pdf", "--name", "Archive/report.pdf"], "goes in --to"),
    (["mv", "/", "--name", "new"], "cannot be moved"),
    (["rm", "/"], "cannot be removed"),
    (["rm", "."], "cannot be removed"),
    (["rm", "Documents/.."], "without '..'"),
    (["rm", "https://1drv.ms/f/x"], "That is a link"),
    (["mkdir", "/"], "needs a name"),
])
def test_what_could_only_be_a_mistake_changes_nothing(graph, args, why):
    graph.answers = {f"GET {ROOT}:/Documents": DOCS, f"GET {ROOT}:/Documents/report.pdf": REPORT}
    result = co(*args)
    assert result.exit_code == 1 and why in result.output
    assert all(asked.startswith("GET") for asked, _ in graph.sent)


def test_mv_without_a_place_or_a_name_says_what_is_missing(graph):
    result = co("mv", "draft.pdf")
    assert result.exit_code == 2 and "--name" in result.output and not graph.sent


def test_rm_uses_the_recycle_bin_and_says_how_to_undo(graph):
    graph.answers = {f"DELETE {ROOT}:/Documents/old%20one.pdf": (204, {})}
    result = co("rm", "Documents/old one.pdf")
    assert result.exit_code == 0 and "recycle bin" in result.stdout and "restore" in result.stdout


@pytest.mark.parametrize("status, says", [(403, "may not do that with old.pdf"), (404, "found nothing at old.pdf"),
                                          (423, "old.pdf is locked"), (500, "HTTP 500")])
def test_a_refusal_is_about_the_path(graph, status, says):
    graph.answers = {f"DELETE {ROOT}:/old.pdf": (status, {})}
    result = co("rm", "old.pdf")
    assert result.exit_code == 1 and says in result.output
    assert "Next: co onedrive ls\n" in result.output and "link" not in result.output


@pytest.mark.parametrize("args", [["rm", "old.pdf"], ["mkdir", "new"], ["mv", "report.pdf", "--name", "b.pdf"]])
def test_a_sign_in_that_only_reads_is_told_which_one_changes_files(graph, monkeypatch, args):
    # What the plain `co auth microsoft` grants.
    monkeypatch.setenv("MICROSOFT_SCOPES", "Mail.ReadWrite,Files.Read.All,Sites.Read.All")
    graph.answers = {f"GET {ROOT}": folder("0", "root"), f"GET {ROOT}:/report.pdf": REPORT}
    result = co(*args)
    assert result.exit_code == 1 and "Next: co auth microsoft --excel" in result.output
    assert all(asked.startswith("GET") for asked, _ in graph.sent)


def test_one_agent_can_hold_both_drives():
    def tools(cls):
        return {name for name in dir(cls) if not name.startswith("_")}
    assert not tools(OneDrive) & (tools(GDrive) | {"make_folder", "move"})
