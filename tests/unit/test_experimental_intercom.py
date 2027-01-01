"""`co intercom` (#4255), offline: invented conversations in the shape of Intercom's published API description."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
SAM = {"type": "user", "id": "u1", "name": "Sam", "email": "sam@example.com"}
ANA = {"type": "admin", "id": "274", "name": "Ana", "email": "ana@example.com"}
CHAT = {"type": "conversation", "id": "2154", "title": None, "created_at": 1796130000, "updated_at": 1796130900, "state": "open",
        "source": {"subject": "", "body": "<p>I want a <b>refund</b> for order 88 &amp; shipping.</p>", "author": SAM, "attachments": []}}
PARTS = [{"part_type": "comment", "body": "We are looking at it.", "created_at": 1796130060, "author": ANA, "attachments": []},
         {"part_type": "assignment", "body": None, "created_at": 1796130120, "author": ANA, "attachments": []},
         {"part_type": "note", "body": "Offer 50% only.", "created_at": 1796130180, "author": ANA, "attachments": [{"name": "rules.pdf"}]}]
PERSON = {"id": "u1", "name": "Sam", "email": "sam@example.com", "role": "user", "created_at": 1790000000, "last_seen_at": None}


@pytest.fixture
def desk(monkeypatch):
    """Intercom, with answers a test can replace. desk.calls holds method, path, body and params."""
    whole = {**CHAT, "conversation_parts": {"conversation_parts": PARTS}}
    desk = SimpleNamespace(calls=[], hosts=[], settings={"INTERCOM_ACCESS_TOKEN": "secret-token"}, answers={
        "/conversations/search": {"conversations": [CHAT], "total_count": 1}, "/contacts/search": {"data": [PERSON]},
        "/me": {"id": "274", "name": "Ana"}, "/conversations/2154": whole,
        "/conversations/2154/reply": whole, "/conversations/2154/parts": {**whole, "state": "closed"}})

    def respond(method, url, **kwargs):
        address = httpx.URL(url)
        desk.hosts.append(address.host)
        desk.calls.append((method, address.path, kwargs.get("json"), kwargs.get("params")))
        answer = desk.answers[address.path]
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)

    monkeypatch.setattr(api.httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: desk.settings.get(name))
    return desk


def ask(*words):
    result = runner.invoke(app, ["intercom", *words])
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout.splitlines()[0])


def refused(*words):
    result = runner.invoke(app, ["intercom", *words])
    assert isinstance(result.exception, ExperimentError), result.output
    return str(result.exception)


def test_search_asks_for_every_word_in_the_first_message_or_the_subject(desk):
    found = ask("search", "refund order", "--since", "2026-12-01", "--state", "open")
    assert found["conversations"][0]["first_message"] == "I want a refund for order 88 & shipping."
    assert "not the replies" in found["searched"]
    query = desk.calls[0][2]["query"]
    words = [(one["field"], one["value"]) for each in query["value"][:2] for one in each["value"]]
    assert words == [("source.body", "refund"), ("source.subject", "refund"), ("source.body", "order"), ("source.subject", "order")]
    assert query["value"][2] == {"field": "created_at", "operator": ">=", "value": 1796083200}
    assert query["value"][3]["value"] == "open"


def test_a_search_that_finds_nothing_still_says_where_it_looked(desk):
    desk.answers["/conversations/search"] = {"conversations": [], "total_count": 0}
    assert ask("search", "refund") == {"conversations": [], "found_in_all": 0, "searched": "subject and first message, not the replies"}


@pytest.mark.parametrize("words", [["  "], ["a b c d e f g h i j k"], ["refund", "--state", "lost"]])
def test_a_search_intercom_would_refuse_is_never_sent(desk, words):
    refused("search", *words)
    assert desk.calls == []


def test_a_note_for_the_team_is_never_mistaken_for_a_reply(desk):
    messages = ask("read", "2154")["messages"]
    assert [(one["seen_by"], one["from"]) for one in messages] == [("everyone", "Sam"), ("everyone", "Ana"), ("team only", "Ana")]
    assert messages[2]["files"] == ["rules.pdf"] and desk.calls[0][3] == {"display_as": "plaintext"}


def test_a_kind_of_message_we_do_not_know_is_not_called_visible(desk):
    later = [{**PARTS[0], "part_type": kind} for kind in ("note_and_reopen", "unknown", "quick_reply")]
    desk.answers["/conversations/2154"] = {**CHAT, "conversation_parts": {"conversation_parts": later}}
    assert [one["seen_by"] for one in ask("read", "2154")["messages"][1:]] == ["team only", "unclear (unknown)", "everyone"]


def test_a_message_without_an_author_is_still_printed(desk):
    desk.answers["/conversations/2154"] = {**CHAT, "source": {**CHAT["source"], "author": None}, "conversation_parts": None}
    assert ask("read", "2154")["messages"][0]["from"] is None


@pytest.mark.parametrize("command", [["read"], ["close", "--yes"], ["note", "--yes"]])
@pytest.mark.parametrize("wrong", ["last", "2154/parts", "../me"])
def test_only_a_number_is_a_conversation(desk, command, wrong):
    refused(*command, wrong, *(["hi"] if command[0] == "note" else []))
    assert desk.calls == []


def test_a_contact_comes_with_their_conversations(desk):
    found = ask("contact", " Sam@Example.com")
    assert found["contacts"][0]["name"] == "Sam" and found["conversations"][0]["id"] == "2154"
    assert desk.calls[0][2]["query"]["value"] == "sam@example.com"
    assert desk.calls[1][2]["query"]["value"] == [{"field": "contact_ids", "operator": "IN", "value": ["u1"]}]


def test_an_unknown_address_says_so_and_asks_no_more(desk):
    desk.answers["/contacts/search"] = {"data": []}
    assert "No contact has the address" in refused("contact", "kim@example.com") and len(desk.calls) == 1


@pytest.mark.parametrize("words", [["note", "2154", "Fixed"], ["close", "2154"]])
def test_without_yes_nothing_is_written_and_the_customer_is_named(desk, words):
    shown = ask(*words)
    assert shown["target"]["from"] == "sam@example.com" and shown["note"]
    assert {call[0] for call in desk.calls} == {"GET"}


def test_a_note_is_sent_as_a_note_with_its_text_as_written(desk):
    assert ask("note", "2154", "a < b\nnext", "--yes")["as"] == "Ana"
    method, path, body, _ = desk.calls[-1]
    assert (method, path) == ("POST", "/conversations/2154/reply")
    assert body == {"message_type": "note", "type": "admin", "admin_id": "274", "body": "a &lt; b<br>next"}


def test_closing_carries_no_message(desk):
    assert ask("close", "2154", "--yes")["state"] == "closed"
    assert desk.calls[-1][1:3] == ("/conversations/2154/parts", {"message_type": "close", "type": "admin", "admin_id": "274"})


@pytest.mark.parametrize("region, host", [(None, "api.intercom.io"), ("EU", "api.eu.intercom.io"), ("au", "api.au.intercom.io")])
def test_each_region_has_its_own_server(desk, region, host):
    desk.settings["INTERCOM_REGION"] = region
    ask("search", "refund")
    assert desk.hosts == [host]


def test_a_region_that_does_not_exist_is_refused_before_the_token_is_sent(desk):
    desk.settings["INTERCOM_REGION"] = "https://elsewhere.example"
    assert "us, eu or au" in refused("search", "refund") and desk.calls == []


def test_a_refused_token_suggests_the_region_and_is_not_printed(desk):
    error = {"type": "error.list", "errors": [{"code": "unauthorized", "message": "Access Token Invalid"}]}
    desk.answers["/conversations/search"] = httpx.Response(401, json=error)
    said = refused("search", "refund")
    assert "INTERCOM_REGION" in said and "secret-token" not in said


def test_no_token_names_the_command_that_saves_one(desk):
    desk.settings.clear()
    assert "co env set INTERCOM_ACCESS_TOKEN" in refused("search", "refund")
