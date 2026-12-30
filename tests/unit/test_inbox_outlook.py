"""Unit tests for Outlook as an inbox (`co outlook listen`, #1733).

LLM-Note: Tests for connectonion.inbox.outlook

What it tests:
- The delta round: every page followed, each email delivered once, the delta link saved only
  after the whole round, the next round starting from that link
- Graph's 410, or a 400 on a saved link, restarts a folder from the last mail delivered, or from the
  first start when none was; a revoked grant or an unknown
  folder stops the listener; a network error is retried
- Shared mailboxes are read under /users/<address>; every request asks for immutable ids
- Junk Email is read only when CO_OUTLOOK_FROM names who to accept, and that filter drops others
- Removed messages and drafts never reach the inbox; a paging link outside Graph stops it
- send() replies only to a received email in your own mailbox
- `co outlook reply` marks a listened email done; the listen verbs are registered

Components under test:
- Module: connectonion/inbox/outlook.py
- connectonion/cli/commands/outlook_commands.py (_mark_listened_done), cli/main.py registration

No network: the Graph client is a fake.
"""

import json
import re

import pytest
from typer.testing import CliRunner

from connectonion.inbox import PROVIDERS, ListenerStopped
from connectonion.inbox import outlook as module
from connectonion.inbox.outlook import JUNK, PREFER, Outlook
from connectonion.inbox.store import Inbox
from connectonion.provider_credentials import ProviderCredentialError

GRAPH = "https://graph.microsoft.com/v1.0"


class Credentials:
    def __init__(self, scopes):
        self.scopes = set(scopes)

    def get(self, name):
        return None  # no signed-in address: every --mailbox is someone else's


class FakeGraph:
    """Answers GET requests from a script keyed by path; records every call."""

    GRAPH_API_URL = GRAPH

    def __init__(self, pages=None, scopes=("Mail.Read", "Mail.Read.Shared")):
        self.pages = pages or {}
        self.calls = []
        self.replies = []
        self._credentials = Credentials(scopes)

    def _request(self, method, endpoint, **kwargs):
        self.calls.append((method, endpoint, kwargs))
        assert method == "GET", "the listener only reads"
        for key, answer in self.pages.items():
            if endpoint.startswith(key):
                if isinstance(answer, list):
                    answer = answer.pop(0) if len(answer) > 1 else answer[0]
                if isinstance(answer, Exception):
                    raise answer
                return answer
        if endpoint.endswith("/mailFolders"):
            return {"value": [{"id": "INBOX-ID", "displayName": "Inbox", "childFolderCount": 0}]}
        raise AssertionError(f"unexpected request {endpoint}")

    def reply(self, email_id, body, *args, **kwargs):
        self.replies.append((email_id, body))
        return "Reply sent successfully"


def mail(id, sender="alice@example.com", subject="Quote please", at="2026-12-18T01:00:00Z", **extra):
    return {"id": id, "conversationId": f"conv-{id}", "subject": subject, "receivedDateTime": at,
            "from": {"emailAddress": {"address": sender, "name": "Alice"}},
            "body": {"contentType": "text", "content": "Can you quote 10 units?"}, **extra}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("CO_OUTLOOK_MAILBOX", "CO_OUTLOOK_FROM", "CO_OUTLOOK_FOLDERS",
                 "CO_OUTLOOK_EVERY", "CO_OUTLOOK_SINCE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(module.Outlook, "_resolved",
                        lambda self: [(f, JUNK if f == JUNK else "INBOX-ID") for f in self.folders])


@pytest.fixture
def box(tmp_path):
    return Inbox("outlook", home=tmp_path / "outlook")


def run(listener, box, rounds=1):
    listener.run(box, sleep=lambda _: None, rounds=rounds)


def queued(box):
    return [m.id for m in box.list_messages()]


class TestDeltaRound:
    def test_every_page_is_delivered_and_the_delta_link_saved_after_the_round(self, box, monkeypatch):
        monkeypatch.setenv("CO_OUTLOOK_SINCE", "2026-12-01")
        graph = FakeGraph({
            "/me/mailFolders/INBOX-ID/messages/delta": {"value": [mail("A")], "@odata.nextLink": f"{GRAPH}/me/page2"},
            "/me/page2": {"value": [mail("B", at="2026-12-18T02:00:00Z")], "@odata.deltaLink": f"{GRAPH}/me/delta?t=1"},
        })
        run(Outlook(client=graph), box)
        assert sorted(queued(box)) == ["A", "B"]
        state = json.loads((box.root / "outlook-delta.json").read_text())
        assert state == {"/me|INBOX-ID": {"link": f"{GRAPH}/me/delta?t=1", "last": "2026-12-18T02:00:00Z"}}

    def test_the_first_round_asks_only_for_mail_since_the_start(self, box, monkeypatch):
        monkeypatch.setenv("CO_OUTLOOK_SINCE", "2026-12-01")
        graph = FakeGraph({"/me/mailFolders": {"value": [], "@odata.deltaLink": f"{GRAPH}/me/delta?t=1"}})
        run(Outlook(client=graph), box)
        params = graph.calls[0][2]["params"]
        assert params["$filter"] == "receivedDateTime ge 2026-12-01T00:00:00Z"

    def test_the_next_round_starts_from_the_saved_link_and_repeats_nothing(self, box):
        graph = FakeGraph({
            "/me/mailFolders/INBOX-ID/messages/delta": {"value": [mail("A")], "@odata.deltaLink": f"{GRAPH}/me/delta?t=1"},
            "/me/delta?t=1": {"value": [mail("A"), mail("C")], "@odata.deltaLink": f"{GRAPH}/me/delta?t=2"},
        })
        run(Outlook(client=graph), box, rounds=2)
        assert graph.calls[1][1] == "/me/delta?t=1"
        assert sorted(queued(box)) == ["A", "C"]

    def test_a_crash_mid_round_saves_no_link(self, box):
        graph = FakeGraph({
            "/me/mailFolders/INBOX-ID/messages/delta": {"value": [mail("A")], "@odata.nextLink": f"{GRAPH}/me/page2"},
            "/me/page2": ConnectionError("reset"),
        })
        run(Outlook(client=graph), box)
        state = json.loads((box.root / "outlook-delta.json").read_text())
        assert "link" not in state["/me|INBOX-ID"]
        assert queued(box) == ["A"]

    def test_every_request_asks_for_immutable_ids(self, box):
        graph = FakeGraph({"/me/mailFolders": {"value": [mail("A")], "@odata.deltaLink": f"{GRAPH}/me/delta?t=1"}})
        run(Outlook(client=graph), box)
        assert all('IdType="ImmutableId"' in call[2]["headers"]["Prefer"] for call in graph.calls)
        assert graph.calls[0][2]["headers"]["Prefer"] == PREFER

    def test_removed_messages_and_drafts_never_reach_the_inbox(self, box):
        graph = FakeGraph({"/me/mailFolders": {
            "value": [mail("A"), {"id": "B", "@removed": {"reason": "deleted"}}, mail("C", isDraft=True)],
            "@odata.deltaLink": f"{GRAPH}/me/delta?t=1"}})
        run(Outlook(client=graph), box)
        assert queued(box) == ["A"]

    def test_a_paging_link_outside_graph_stops_the_listener(self, box):
        graph = FakeGraph({"/me/mailFolders": {"value": [], "@odata.nextLink": "https://evil.example/steal"}})
        with pytest.raises(ListenerStopped):
            run(Outlook(client=graph), box)

    def test_the_message_reads_like_an_email_with_its_attachments_named(self, box):
        listener = Outlook(client=FakeGraph())
        message = listener.to_message(mail("A", hasAttachments=True))
        assert message.text.startswith("Subject: Quote please\n\nCan you quote 10 units?")
        assert "co outlook download A" in message.text
        assert message.chat == "conv-A" and message.sender == "alice@example.com" and message.mentioned


class TestErrors:
    @pytest.mark.parametrize("status", [410, 400])
    def test_a_refused_delta_link_restarts_the_folder_from_the_last_mail(self, box, status):
        (box.root / "outlook-delta.json").write_text(json.dumps(
            {"/me|INBOX-ID": {"link": f"{GRAPH}/me/delta?old", "last": "2026-12-17T00:00:00Z"}}))
        gone = ProviderCredentialError("provider_unavailable", "gone", "co outlook inbox", status=status)
        graph = FakeGraph({
            "/me/delta?old": gone,
            "/me/mailFolders/INBOX-ID/messages/delta": {"value": [mail("A")], "@odata.deltaLink": f"{GRAPH}/me/delta?t=1"},
        })
        run(Outlook(client=graph), box, rounds=2)
        assert graph.calls[1][2]["params"]["$filter"] == "receivedDateTime ge 2026-12-17T00:00:00Z"
        assert queued(box) == ["A"]

    def test_a_listener_restarted_before_its_first_round_begins_where_it_was_first_started(self, box, monkeypatch):
        clock = iter(["2026-12-26T09:00:00Z", "2026-12-26T09:30:00Z"])
        monkeypatch.setattr(module, "iso_utc", lambda: next(clock))
        run(Outlook(client=FakeGraph({"/me/mailFolders": ConnectionError("offline")})), box)
        graph = FakeGraph({"/me/mailFolders": {"value": [], "@odata.deltaLink": f"{GRAPH}/me/delta?t=1"}})
        run(Outlook(client=graph), box)
        assert graph.calls[0][2]["params"]["$filter"] == "receivedDateTime ge 2026-12-26T09:00:00Z"

    def test_a_link_forgotten_before_any_mail_came_goes_back_to_the_first_start(self, box, monkeypatch):
        clock = iter(["2026-12-26T09:00:00Z", "2026-12-26T12:00:00Z"])
        monkeypatch.setattr(module, "iso_utc", lambda: next(clock))
        quiet = {"value": [], "@odata.deltaLink": f"{GRAPH}/me/delta?t=1"}
        run(Outlook(client=FakeGraph({"/me/mailFolders": quiet})), box)
        gone = ProviderCredentialError("provider_unavailable", "gone", "co outlook inbox", status=410)
        graph = FakeGraph({"/me/delta?t=1": gone, "/me/mailFolders": quiet})
        run(Outlook(client=graph), box, rounds=2)
        assert graph.calls[1][2]["params"]["$filter"] == "receivedDateTime ge 2026-12-26T09:00:00Z"

    @pytest.mark.parametrize("code", ["permission_denied", "reauth_required"])
    def test_a_revoked_grant_stops_the_listener(self, box, code):
        graph = FakeGraph({"/me/mailFolders": ProviderCredentialError(code, "denied", "co auth microsoft")})
        with pytest.raises(ListenerStopped):
            run(Outlook(client=graph), box)

    def test_a_bad_request_stops_instead_of_retrying_forever(self, box):
        bad = ProviderCredentialError("provider_unavailable", "bad", "co outlook inbox", status=400)
        with pytest.raises(ListenerStopped):
            run(Outlook(client=FakeGraph({"/me/mailFolders": bad})), box)

    def test_a_refused_link_is_dropped_once_and_a_second_refusal_stops(self, box):
        (box.root / "outlook-delta.json").write_text(json.dumps(
            {"/me|INBOX-ID": {"link": f"{GRAPH}/me/delta?old", "last": "2026-12-17T00:00:00Z"}}))
        bad = ProviderCredentialError("provider_unavailable", "bad", "co outlook inbox", status=400)
        graph = FakeGraph({"/me": bad})
        with pytest.raises(ListenerStopped):
            run(Outlook(client=graph), box, rounds=5)
        assert len(graph.calls) == 2

    def test_a_network_error_is_retried(self, box):
        graph = FakeGraph({"/me/mailFolders": [ConnectionError("down"),
                                               {"value": [mail("A")], "@odata.deltaLink": f"{GRAPH}/me/delta?t=1"}]})
        run(Outlook(client=graph), box, rounds=2)
        assert queued(box) == ["A"]

    @pytest.mark.parametrize("code", ["network_error", "invalid_response"])
    def test_a_token_that_cannot_be_renewed_just_now_is_retried(self, box, code):
        offline = ProviderCredentialError(code, "Cannot reach the authorization service", "co status")
        graph = FakeGraph({"/me/mailFolders": [offline, {"value": [mail("A")], "@odata.deltaLink": f"{GRAPH}/me/delta?t=1"}]})
        run(Outlook(client=graph), box, rounds=2)
        assert queued(box) == ["A"]

    def test_a_laptop_that_wakes_without_a_network_keeps_listening(self, box, tmp_path, monkeypatch):
        """The real Graph client with an expired token: the renewal is the
        first request to meet the missing network, before any folder is found."""
        import httpx
        from connectonion import provider_credentials as credentials
        from connectonion.useful_tools import outlook as tool
        record = credentials.ProviderCredentials("microsoft", {
            "MICROSOFT_ACCESS_TOKEN": "old", "MICROSOFT_REFRESH_TOKEN": "r", "MICROSOFT_EMAIL": "me@example.com",
            "MICROSOFT_SCOPES": "Mail.Read", "MICROSOFT_TOKEN_EXPIRES_AT": "2026-01-01T00:00:00Z"})
        monkeypatch.setattr(tool, "resolve_provider_credentials", lambda provider: record)
        monkeypatch.setattr(tool, "require_ambient_api_key", lambda: "key")
        # A nested folder is looked up on Graph during setup.
        monkeypatch.setattr(Outlook, "_resolved", lambda self: [("Clients", self._box().resolve("Inbox/Clients"))])
        # Two failed refresh rounds, each including the pre-transmission retry.
        outages = [httpx.ConnectError("no network") for _ in range(4)]

        def post(url, **kwargs):
            if outages:
                raise outages.pop()
            return httpx.Response(200, json={"access_token": "new", "expires_at": "2126-01-01T00:00:00Z"})

        def request(method, url, **kwargs):
            if url.endswith("/delta"):
                return httpx.Response(200, json={"value": [mail("A")], "@odata.deltaLink": f"{GRAPH}/me/delta?t=1"})
            return httpx.Response(200, json={"value": [{"id": "CLIENTS", "displayName": "Clients"}]})
        monkeypatch.setattr(httpx, "post", post)
        monkeypatch.setattr(httpx, "request", request)
        slept = []
        Outlook(client=tool.Outlook()).run(box, sleep=slept.append, rounds=1)
        assert slept == [1.0, 2.0]
        assert queued(box) == ["A"]


class TestMailboxAndFilters:
    def test_a_shared_mailbox_is_read_under_users(self, box, monkeypatch):
        monkeypatch.setenv("CO_OUTLOOK_MAILBOX", "quotes@example.com")
        graph = FakeGraph({"/users/quotes@example.com/mailFolders": {
            "value": [mail("A")], "@odata.deltaLink": f"{GRAPH}/users/quotes@example.com/delta?t=1"}})
        run(Outlook(client=graph), box)
        assert graph.calls[0][1] == "/users/quotes@example.com/mailFolders/INBOX-ID/messages/delta"
        assert queued(box) == ["A"]

    def test_a_shared_mailbox_message_names_the_mailbox_in_every_tip(self, monkeypatch):
        # read and download only find a shared mailbox's message through --mailbox.
        monkeypatch.setenv("CO_OUTLOOK_MAILBOX", "quotes@example.com")
        item = mail("A", hasAttachments=True)
        item["body"] = {"content": "x" * (module.MAX_TEXT + 10)}
        text = Outlook(client=FakeGraph()).to_message(item).text
        assert "co outlook read A --mailbox quotes@example.com shows all of it" in text
        assert "co outlook download A --mailbox quotes@example.com" in text

    def test_junk_is_read_only_when_senders_are_named(self, monkeypatch):
        assert Outlook(client=FakeGraph()).folders == ["Inbox"]
        monkeypatch.setenv("CO_OUTLOOK_FROM", "Alice@Example.com, bob@example.com")
        assert Outlook(client=FakeGraph()).folders == ["Inbox", JUNK]

    def test_the_sender_filter_drops_everyone_else(self, box, monkeypatch):
        monkeypatch.setenv("CO_OUTLOOK_FROM", "alice@example.com")
        graph = FakeGraph({
            "/me/mailFolders/INBOX-ID": {"value": [mail("A"), mail("B", sender="spam@bad.example")],
                                         "@odata.deltaLink": f"{GRAPH}/me/delta?i"},
            "/me/mailFolders/junkemail": {"value": [mail("C", sender="ALICE@example.com")],
                                          "@odata.deltaLink": f"{GRAPH}/me/delta?j"},
        })
        run(Outlook(client=graph), box)
        assert sorted(queued(box)) == ["A", "C"]

    def test_a_junk_folder_the_grant_cannot_read_is_skipped(self, box, monkeypatch):
        monkeypatch.setenv("CO_OUTLOOK_FROM", "alice@example.com")
        graph = FakeGraph({
            "/me/mailFolders/INBOX-ID": {"value": [mail("A")], "@odata.deltaLink": f"{GRAPH}/me/delta?i"},
            "/me/mailFolders/junkemail": ProviderCredentialError("permission_denied", "no", "co auth microsoft"),
        })
        run(Outlook(client=graph), box)
        assert queued(box) == ["A"]


class TestSend:
    def test_send_replies_to_the_received_email(self):
        graph = FakeGraph()
        assert Outlook(client=graph).send("conv-A", "Quote attached", reply_to="A") == "A"
        assert graph.replies == [("A", "Quote attached")]

    def test_send_never_starts_a_new_email_or_writes_as_a_shared_mailbox(self, monkeypatch):
        graph = FakeGraph()
        with pytest.raises(RuntimeError):
            Outlook(client=graph).send("conv-A", "hi")
        monkeypatch.setenv("CO_OUTLOOK_MAILBOX", "quotes@example.com")
        with pytest.raises(RuntimeError):
            Outlook(client=graph).send("conv-A", "hi", reply_to="A")
        assert graph.replies == []


class TestCli:
    def test_outlook_is_an_inbox_provider(self):
        assert PROVIDERS["outlook"][:2] == ("connectonion.inbox.outlook", "Outlook")

    def test_co_outlook_lists_the_listen_verbs(self):
        from connectonion.cli import main as cli_main
        page = CliRunner().invoke(cli_main.app, ["outlook", "--help"], env={"COLUMNS": "200"}).output
        words = {line.replace("│", " ").split()[0] for line in re.sub(r"\x1b\[[0-9;]*m", "", page).splitlines()
                 if line.replace("│", " ").split()}
        assert {"listen", "receive", "ls", "log", "done", "check"} <= words

    def test_a_reply_marks_a_listened_email_done(self, tmp_path, monkeypatch):
        from connectonion.cli.commands import outlook_commands
        monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path))
        listened = Inbox("outlook")
        listener = Outlook(client=FakeGraph())
        listened.deliver(listener.to_message(mail("A")))
        outlook_commands._mark_listened_done("A")
        outlook_commands._mark_listened_done("never-listened")
        assert queued(listened) == []
        done = [json.loads(line) for line in listened.completed.read_text().splitlines()]
        assert [(row["id"], row["by"]) for row in done] == [("A", "reply")]
