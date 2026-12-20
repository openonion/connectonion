"""The private co rem travels only over an authenticated owner OIP session."""

import asyncio

from connectonion.network.host.ws_router.rem import handle_rem_read
from connectonion.rem import reader
from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook, state_path, write_json


class Trust:
    def is_admin(self, address):
        return address == "owner"


def request(root, *, address="owner", authenticated=True, **ask):
    sent = []

    async def send(frame):
        sent.append(frame)

    conn = {"authenticated": authenticated, "signed_commands": True,
            "agent_address": address}
    routes = {"rem_root": root, "trust_agent": Trust()}
    asyncio.run(handle_rem_read({"request_id": "read-1", **ask}, send, conn, routes))
    return sent[0]


def test_owner_reads_rem_html_but_other_peer_cannot(tmp_path):
    root = tmp_path / "rem"
    prepare(root)
    Notebook(root).write("projects/example.md", "# Example\n\nOwner-only note.")
    assert reader.refresh(root, ("remote", "full"))

    allowed = request(root)
    assert allowed["ok"] is True
    # The page lists it; its body comes by query when it opens (#3699).
    assert "projects/example.md" in allowed["html"] and "Owner-only note." not in allowed["html"]
    page = request(root, op="page", record="projects/example.md")
    assert page["ok"] is True and "Owner-only note." in page["result"]["record"]["text"]
    for ask in ({}, {"op": "page", "record": "projects/example.md"}):
        assert request(root, address="visitor", **ask)["ok"] is False
        assert request(root, authenticated=False, **ask)["ok"] is False


def test_missing_rem_is_not_created(tmp_path):
    root = tmp_path / "missing"
    assert request(root)["ok"] is False
    assert not root.exists()


def test_the_owner_reading_remotely_gets_his_agenda_and_to_dos_but_a_share_does_not(tmp_path):
    """#3573: WIKI_READ is owner-only, yet it served the redacted share, so O Chat lost his Agenda.
    The share for other people stays without his meetings and to-dos (#3435)."""
    root = tmp_path / "rem"
    prepare(root)
    Notebook(root).write("projects/example.md", "# Example\n\nA note.")
    write_json(state_path(root, "calendar.json"), {"saved_at": "2026-12-07T08:00:00+00:00", "events": [
        {"title": "Lunch with Mira Okafor", "start": "2026-12-08T12:00:00+00:00",
         "end": "2026-12-08T13:00:00+00:00", "attendees": []}]})
    write_json(state_path(root, "todos.json"), {"saved_at": "2026-12-07T08:00:00+00:00", "read_at": "",
                                                "tasks": [{"id": "1", "title": "Water the fern", "due": ""}]})
    assert reader.refresh(root, ("remote", "shared"))

    page = request(root)
    assert page["ok"] is True
    assert "Lunch with Mira Okafor" in page["html"] and "Water the fern" in page["html"]
    assert "127.0.0.1" not in page["html"]  # no localhost link, nor its token, on another device
    shared, _ = reader.cached_page(root, reader.SHARED_PAGE)
    assert "Lunch with Mira Okafor" not in shared and "Water the fern" not in shared


def test_a_notebook_past_16_mib_still_opens_remotely(tmp_path, monkeypatch):
    """#3699: the owner's real remote page is 17 MiB; a 16 MiB cap of our own refused it while
    the Host-relay budget (transport_limits) is 256 MiB. The bound stays, at 64 MiB."""
    root = tmp_path / "rem"
    prepare(root)
    big = "<html>" + "x" * (17 * 1024 * 1024) + "</html>"
    monkeypatch.setattr(reader, "cached_page", lambda root, name: (big, False))
    page = request(root)
    assert page["ok"] is True and len(page["html"]) == len(big)

    monkeypatch.setattr(reader, "cached_page", lambda root, name: ("y" * (65 * 1024 * 1024), False))
    refused = request(root)
    assert refused["ok"] is False and "64 MiB" in refused["error"]


def test_owner_bot_history_cursor_only_trims_an_exact_visible_prefix(tmp_path, monkeypatch):
    from connectonion.network.host import rem_http

    messages = [{"role": "user", "text": "嗨"}]
    events = []

    def conversation(routes, bot):
        return {"bot": bot, "messages": messages.copy(), "events": events.copy()}

    monkeypatch.setattr(rem_http, "bot_conversation", conversation)
    ask = {"op": "bot_session", "bot": "bots/research"}

    def read(cursor):
        return request(tmp_path, **ask, message_cursor=cursor)["result"]

    assert request(tmp_path, **ask)["result"] == conversation(None, ask["bot"])
    first = read("")
    base = first["message_cursor"]
    assert first["messages"] == messages and "after" not in first
    events.append({"delivery": "held"})
    idle = read(base)
    assert idle["after"] == base and idle["messages"] == [] and idle["events"] == events
    messages.append(messages[0].copy())
    updated = read(base)
    assert updated["after"] == base and updated["messages"] == messages[1:]
    assert updated["message_cursor"] != base
    messages.pop()
    assert read(updated["message_cursor"]) == first | {"events": events}
    assert read("invalid") == first | {"events": events}
    assert read("9" * 5000) == first | {"events": events}
    ask["bot"] = "bots/another"
    assert "after" not in read(base)
    ask["bot"] = "bots/research"
    messages[0]["text"] = "changed"
    assert "after" not in read(base)
    assert request(tmp_path, **ask, message_cursor=base, address="visitor")["ok"] is False
