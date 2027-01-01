"""co outlook mark, archive, move, trash and folder. Graph is a small mailbox in memory; nothing here reached Microsoft.

The mailbox speaks German, because a rule that compares folder names works in English only.
"""
import pytest
from click import unstyle
from typer.testing import CliRunner

from connectonion.cli.commands import outlook_commands
from connectonion.cli.commands.gmail_listings import save_listing
from connectonion.cli.main import app
from connectonion.provider_credentials import ProviderCredentialError, ProviderCredentials
from connectonion.useful_tools.outlook import Outlook

IMMUTABLE = {"Prefer": 'IdType="ImmutableId"'}
WELL_KNOWN = {"inbox": "F-inbox", "sentitems": "F-sent", "drafts": "F-drafts",
              "deleteditems": "F-trash", "junkemail": "F-junk", "archive": "F-archive"}


class Graph:
    """The folder and message requests these commands make, answered from a dict."""

    def __init__(self):
        self.folders = {  # id: [name, parent id]
            "F-inbox": ["Posteingang", None], "F-quotes": ["Quotes", "F-inbox"],
            "F-sent": ["Gesendete Elemente", None], "F-drafts": ["Entwürfe", None],
            "F-trash": ["Gelöschte Elemente", None], "F-junk": ["Junk-E-Mail", None],
            "F-archive": ["Archiv", None], "F-work": ["Work", None]}
        self.changes = []
        self.move_status = None

    def __call__(self, method, path, **kwargs):
        parts = path.strip("/").split("/")[1:]  # after /me
        if method == "GET":
            return self.read(parts)
        self.changes.append((method, path, kwargs["json"], kwargs.get("headers")))
        if parts[0] == "messages":
            return {"id": "NEW-ID"} if parts[-1] == "move" else {}
        if parts[-1] == "move" and self.move_status:
            raise ProviderCredentialError("provider_unavailable", "Graph said no.", "co outlook inbox",
                                          status=self.move_status)
        return {"id": "F-any"}

    def read(self, parts):
        if parts[-1] == "childFolders" or len(parts) == 1:
            parent = None if len(parts) == 1 else WELL_KNOWN.get(parts[1], parts[1])
            return {"value": [{"id": i, "displayName": name} for i, (name, above) in self.folders.items()
                              if above == parent]}
        if parts[1] not in WELL_KNOWN:
            raise ProviderCredentialError("provider_unavailable", "Not there.", "co outlook inbox", status=404)
        return {"id": WELL_KNOWN[parts[1]]}


@pytest.fixture
def graph(monkeypatch, tmp_path):
    client = Outlook.__new__(Outlook)
    client._credentials = ProviderCredentials("microsoft", {"MICROSOFT_SCOPES": "Mail.ReadWrite Mail.Send",
                                                            "MICROSOFT_EMAIL": "me@example.test"})
    client._request = Graph()
    monkeypatch.setattr(outlook_commands, "_outlook", lambda required_scope="Mail": client)
    monkeypatch.setattr(outlook_commands, "resolve_provider_credentials", lambda key: client._credentials)
    monkeypatch.setattr(outlook_commands, "LISTINGS", tmp_path)
    return client._request


def run(*args, code=0):
    result = CliRunner().invoke(app, ["outlook", *args])
    assert result.exit_code == code, (result.output, result.exception)
    return result.output


@pytest.mark.parametrize("flag,is_read", [("--read", True), ("--unread", False)])
def test_mark_sets_the_read_state(graph, flag, is_read):
    run("mark", "MSG", flag)
    assert [c[:3] for c in graph.changes] == [("PATCH", "/me/messages/MSG", {"isRead": is_read})]


@pytest.mark.parametrize("flags", [(), ("--read", "--unread")])
def test_mark_needs_exactly_one_state(graph, flags):
    assert "Choose exactly one" in run("mark", "MSG", *flags, code=2)
    assert graph.changes == []


@pytest.mark.parametrize("command,destination", [("archive", "archive"), ("trash", "deleteditems")])
def test_archive_and_trash_move_the_mail_and_name_the_way_back(graph, command, destination):
    """The way back carries the ID Graph answered with: an ordinary ID stops working at the move."""
    out = run(command, "OLD-ID")
    assert graph.changes == [("POST", "/me/messages/OLD-ID/move", {"destinationId": destination}, IMMUTABLE)]
    assert "co outlook move NEW-ID --to inbox" in out
    assert "OLD-ID" not in out


@pytest.mark.parametrize("folder,destination", [
    ("Work", "F-work"), ("inbox/quotes", "F-quotes"), ("Posteingang/Quotes", "F-quotes"),
    ("inbox", "inbox"),  # Graph's own name, so it works where the inbox is called Posteingang
])
def test_move_takes_the_paths_co_outlook_folders_prints(graph, folder, destination):
    out = run("move", "MSG", "--to", folder)
    assert graph.changes == [("POST", "/me/messages/MSG/move", {"destinationId": destination}, IMMUTABLE)]
    assert f'co outlook inbox --folder "{folder}"' in out


def test_move_to_an_unknown_folder_names_the_command_that_makes_it(graph):
    assert 'co outlook folder create "Work/2026"' in run("move", "MSG", "--to", "Work/2026", code=1)
    assert graph.changes == []


def test_an_expired_sign_in_is_not_an_unknown_folder(graph, monkeypatch):
    def expired(parts):
        raise ProviderCredentialError("reauth_required", "Microsoft authorization expired.", "co auth microsoft")
    monkeypatch.setattr(graph, "read", expired)
    out = run("move", "MSG", "--to", "Work", code=1)
    assert "co auth microsoft" in out and "folder create" not in out


def test_a_row_number_needs_its_own_listing(graph, tmp_path):
    own = save_listing(tmp_path, "me@example.test", "messages", ["ROW-1"], provider="outlook")
    shared = save_listing(tmp_path, "me@example.test|quotes@example.test", "messages", ["THEIRS"], provider="outlook")
    run("trash", "1", code=1)
    run("trash", "1", "--listing", shared, code=1)
    assert graph.changes == []
    run("trash", "1", "--listing", own)
    assert graph.changes[0][1] == "/me/messages/ROW-1/move"


@pytest.mark.parametrize("command", [("archive", "M"), ("trash", "M"), ("mark", "M", "--read"),
                                     ("move", "M", "--to", "Work"), ("folder", "create", "New")])
def test_a_shared_mailbox_stays_read_only(graph, command):
    assert "--mailbox" in unstyle(run(*command, "--mailbox", "quotes@example.test", code=2))
    assert graph.changes == []


@pytest.mark.parametrize("path,endpoint,name", [
    ("New", "/me/mailFolders", "New"),
    ("Work/2026", "/me/mailFolders/F-work/childFolders", "2026"),
    ("Inbox/Invoices", "/me/mailFolders/inbox/childFolders", "Invoices"),
])
def test_folder_create_makes_one_level(graph, path, endpoint, name):
    out = run("folder", "create", path)
    assert [c[:3] for c in graph.changes] == [("POST", endpoint, {"displayName": name})]
    assert f'co outlook move <message-id> --to "{path}"' in out


@pytest.mark.parametrize("path,reason", [
    ("work", "already"), ("Inbox/quotes", "already"), ("Nowhere/2026", "co outlook folders"), ("Work/", "a name"),
])
def test_folder_create_refuses_a_taken_name_and_a_missing_parent(graph, path, reason):
    assert reason in run("folder", "create", path, code=1)
    assert graph.changes == []


@pytest.mark.parametrize("new_name", ["Offers", "QUOTES"])
def test_folder_rename_keeps_the_folder_where_it_is(graph, new_name):
    run("folder", "rename", "Inbox/Quotes", new_name)
    assert [c[:3] for c in graph.changes] == [("PATCH", "/me/mailFolders/F-quotes", {"displayName": new_name})]


@pytest.mark.parametrize("new_name,reason", [("archiv", "already"), ("Inbox/Work", "alone"), (" ", "a name")])
def test_folder_rename_refuses_a_taken_name_and_a_path(graph, new_name, reason):
    assert reason in run("folder", "rename", "Work", new_name, code=1)
    assert graph.changes == []


def test_folder_delete_moves_it_to_deleted_items(graph):
    run("folder", "delete", "Inbox/Quotes")
    assert [c[:3] for c in graph.changes] == [
        ("POST", "/me/mailFolders/F-quotes/move", {"destinationId": "deleteditems"})]


def test_folder_delete_refuses_one_that_is_in_deleted_items(graph):
    graph.folders["F-old"] = ["Old", "F-trash"]
    assert "in Deleted Items already" in run("folder", "delete", "Gelöschte Elemente/Old", code=1)
    assert graph.changes == []


def test_folder_delete_says_what_to_do_when_the_name_is_taken_there(graph):
    graph.move_status = 409
    assert 'co outlook folder rename "Work"' in run("folder", "delete", "Work", code=1)
    graph.move_status = 503
    assert "rename" not in run("folder", "delete", "Work", code=1)


@pytest.mark.parametrize("path", ["Inbox", "Posteingang", "Gesendete Elemente", "Entwürfe", "Archiv",
                                  "Gelöschte Elemente", "Junk-E-Mail"])
def test_outlooks_own_folders_stay_in_every_language(graph, path):
    assert "Outlook's own" in run("folder", "delete", path, code=1)
    assert "Outlook's own" in run("folder", "rename", path, "Mine", code=1)
    assert graph.changes == []


def test_a_sign_in_that_cannot_change_mail_is_told_what_it_lacks(monkeypatch):
    for key, value in {"MICROSOFT_ACCESS_TOKEN": "t", "MICROSOFT_SCOPES": "Mail.Read Mail.Send",
                       "MICROSOFT_EMAIL": "me@example.test"}.items():
        monkeypatch.setenv(key, value)
    for args in (("trash", "MSG"), ("folder", "create", "New")):
        out = run(*args, code=1)
        assert "Mail.ReadWrite permission missing" in out and "co auth microsoft" in out
