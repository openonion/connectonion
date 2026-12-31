"""co outlook read (Cc, attachments, --thread), attachments, and search --folder --unread --json.

Graph is a small mailbox in memory that refuses the query combinations Microsoft
refuses. Nothing here reached Microsoft.
"""
import json

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands import outlook_commands
from connectonion.cli.main import app
from connectonion.provider_credentials import ProviderCredentials
from connectonion.useful_tools.outlook import Outlook

IMMUTABLE = 'IdType="ImmutableId"'
FILES = [{"id": "A1", "name": "quote.pdf", "contentType": "application/pdf", "size": 2048, "isInline": False},
         {"id": "A2", "name": "logo.png", "contentType": "image/png", "size": 900, "isInline": True}]


def mail(id, day, *, conversation="C1", draft=False, files=False, read=True, message_id=None, cc=()):
    return {"id": id, "conversationId": conversation, "internetMessageId": message_id or f"<{id}@x>",
            "from": {"emailAddress": {"name": "Ann", "address": "ann@example.test"}},
            "toRecipients": [{"emailAddress": {"address": "me@example.test"}}],
            "ccRecipients": [{"emailAddress": {"address": a}} for a in cc],
            "subject": f"Subject {id}", "receivedDateTime": f"2026-12-{day:02d}T08:00:00Z",
            "isRead": read, "isDraft": draft, "hasAttachments": files,
            "body": {"contentType": "text", "content": f"Text of {id}"}}


class Graph:
    def __init__(self, *messages, files=FILES, page=50):
        self.messages, self.files, self.page, self.gets = list(messages), files, page, []

    def __call__(self, method, path, params=None, headers=None):
        assert method == "GET", "these commands only read"
        path, _, skip = path.partition("?skip=")
        # The link to the next page carries the question by itself.
        params = self.gets[-1][1] if skip else params or {}
        self.gets.append((path, params, headers))
        assert not ("$search" in params and {"$filter", "$orderby"} & set(params)), "Graph refuses this"
        assert not ("conversationId" in params.get("$filter", "") and "$orderby" in params), "InefficientFilter"
        if path.endswith("/attachments"):
            return {"value": self.files}
        if path == "/me/mailFolders":
            return {"value": [{"id": "F-work", "displayName": "Work"}]}
        if not path.endswith("/messages"):
            return next(m for m in self.messages if m["id"] == path.rsplit("/", 1)[1])
        rows = [m for m in self.messages if "$filter" not in params
                or params["$filter"] == f"conversationId eq '{m['conversationId']}'"]
        start = int(skip or 0)
        more = {"@odata.nextLink": f"{Outlook.GRAPH_API_URL}{path}?skip={start + self.page}"}
        return {"value": rows[start:start + self.page], **(more if len(rows) > start + self.page else {})}


@pytest.fixture
def mailbox(monkeypatch, tmp_path):
    client = Outlook.__new__(Outlook)
    client._credentials = ProviderCredentials("microsoft", {"MICROSOFT_SCOPES": "Mail.Read Mail.Read.Shared",
                                                            "MICROSOFT_EMAIL": "me@example.test"})
    monkeypatch.setattr(outlook_commands, "_outlook", lambda required_scope="Mail": client)
    monkeypatch.setattr(outlook_commands, "resolve_provider_credentials", lambda key: client._credentials)
    monkeypatch.setattr(outlook_commands, "LISTINGS", tmp_path)

    def fill(*messages, **options):
        client._request = Graph(*messages, **options)
        return client._request
    return fill


def run(*args):
    result = CliRunner().invoke(app, ["outlook", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return result.output


def test_read_shows_cc_and_the_files_with_the_command_that_saves_them(mailbox):
    mailbox(mail("M", 1, cc=("bo@example.test", "cy@example.test"), files=True))
    out = run("read", "M")
    assert "bo@example.test, cy@example.test" in out
    assert "quote.pdf" in out and "logo.png" not in out
    assert "co outlook download M" in out


def test_read_without_cc_or_files_says_nothing_about_them(mailbox):
    graph = mailbox(mail("M", 1))
    out = run("read", "M")
    assert "Cc:" not in out and "Attachments" not in out and "download" not in out
    assert [path for path, *_ in graph.gets] == ["/me/messages/M"]


def test_a_file_name_cannot_add_a_header_line(mailbox):
    """The sender picks the name; a line break in it would start a line of its own."""
    mailbox(mail("M", 1, files=True), files=[{**FILES[0], "name": "a\nFrom: boss@example.test\x1b[2K.pdf"}])
    for command in (("read", "M"), ("attachments", "M")):
        assert "a_From: boss@example.test_[2K.pdf" in run(*command).replace("\n", "")


def test_the_tool_reads_a_body_with_one_request_unless_asked_for_the_files(mailbox):
    """REM reads thousands of bodies and lists attachments by itself."""
    graph = mailbox(mail("M", 1, files=True))
    client = outlook_commands._outlook()
    assert "quote.pdf" not in client.get_email_body("M") and len(graph.gets) == 1
    assert "Attachments: quote.pdf\n" in client.get_email_body("M", attachments=True)


CONVERSATION = [mail("LAST", 9), mail("FIRST", 2, files=True), mail("MIDDLE", 5), mail("DRAFT", 10, draft=True),
                mail("OTHER", 3, conversation="C2")]


def test_thread_is_the_whole_conversation_oldest_first(mailbox):
    graph = mailbox(*CONVERSATION, page=2)
    out = run("read", "MIDDLE", "--thread")
    assert [line for line in out.splitlines() if line.startswith("ID: ")] == ["ID: FIRST", "ID: MIDDLE", "ID: LAST"]
    assert "Email 1 of 3" in out and "Text of FIRST" in out and "Attachments: quote.pdf" in out
    assert "co outlook download <message-id>" in out and "co outlook reply MIDDLE" in out
    path, params, headers = graph.gets[1]
    assert path == "/me/messages" and params["$filter"] == "conversationId eq 'C1'"
    assert headers["Prefer"] == IMMUTABLE


def test_thread_shows_a_mail_you_copied_to_yourself_once(mailbox):
    """The sent copy and the received copy share an internet message id; the one you named stays."""
    mailbox(mail("SENT", 1, message_id="<same@x>"), mail("RECEIVED", 1, message_id="<same@x>"))
    assert [m["id"] for m in json.loads(run("read", "RECEIVED", "--thread", "--json"))] == ["RECEIVED"]


def test_thread_json_is_an_array_of_what_read_json_returns(mailbox):
    mailbox(*CONVERSATION)
    one, thread = json.loads(run("read", "FIRST", "--json")), json.loads(run("read", "FIRST", "--thread", "--json"))
    assert thread[0] == one and [m["id"] for m in thread] == ["FIRST", "MIDDLE", "LAST"]


def test_thread_in_a_shared_mailbox_stays_in_that_mailbox(mailbox):
    graph = mailbox(*CONVERSATION)
    out = run("read", "FIRST", "--thread", "--mailbox", "quotes@example.test")
    assert {path.split("/messages")[0] for path, *_ in graph.gets} == {"/users/quotes@example.test"}
    assert "co outlook download <message-id> --mailbox quotes@example.test" in out


def test_attachments_lists_everything_and_marks_what_is_inside_the_text(mailbox):
    mailbox(mail("M", 1, files=True))
    out = run("attachments", "M")
    assert "quote.pdf  2.0KB  application/pdf\n" in out
    assert "logo.png  900B  image/png  (inside the text)" in out
    assert out.rstrip().endswith("co outlook download M")
    assert [(row["filename"], row["inline"]) for row in json.loads(run("attachments", "M", "--json"))] == [
        ("quote.pdf", False), ("logo.png", True)]


def test_attachments_of_pictures_alone_names_the_flag_that_saves_them(mailbox):
    mailbox(mail("M", 1), files=FILES[1:])
    assert "co outlook download M --mailbox quotes@example.test --include-inline" in run(
        "attachments", "M", "--mailbox", "quotes@example.test")
    mailbox(mail("M", 1), files=[])
    assert "No attachments" in run("attachments", "M")


def test_search_asks_for_ids_that_survive_a_move(mailbox):
    """Search was the one listing whose IDs stopped working when a mail moved."""
    graph = mailbox(mail("M", 1))
    run("search", "invoice")
    assert graph.gets == [("/me/messages", graph.gets[0][1], {"Prefer": IMMUTABLE})]
    assert graph.gets[0][1]["$search"] == '"invoice"' and graph.gets[0][1]["$top"] == 10


def test_search_in_a_folder_as_json(mailbox):
    graph = mailbox(mail("M", 1))
    rows = json.loads(run("search", "invoice", "--folder", "work", "--json"))
    assert rows[0]["id"] == "M" and rows[0]["subject"] == "Subject M"
    assert graph.gets[-1][0] == "/me/mailFolders/F-work/messages"


def test_search_unread_reads_on_until_it_has_enough(mailbox):
    """Graph takes no $filter beside $search, so unread mail behind a page of read mail has to be looked for."""
    found = [mail(f"R{n}", 20) for n in range(4)] + [mail(f"U{n}", 10, read=False) for n in range(4)]
    graph = mailbox(*found, page=3)
    assert [row["id"] for row in json.loads(run("search", "x", "--unread", "-n", "2", "--json"))] == ["U0", "U1"]
    assert len(graph.gets) == 2, "it stops once it has the two it was asked for"


def test_search_that_finds_nothing(mailbox):
    mailbox(mail("M", 1))
    assert json.loads(run("search", "x", "--unread", "--json")) == []
    assert "no unread emails matching x in Work" in run("search", "x", "--unread", "--folder", "Work")
