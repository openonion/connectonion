"""The private co rem travels only over an authenticated owner OIP session."""

import asyncio

from connectonion.network.host.ws_router.rem import handle_rem_read
from connectonion.rem import reader
from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook, state_path, write_json


class Trust:
    def is_admin(self, address):
        return address == "owner"


def request(root, *, address="owner", authenticated=True):
    sent = []

    async def send(frame):
        sent.append(frame)

    conn = {"authenticated": authenticated, "signed_commands": True,
            "agent_address": address}
    routes = {"rem_root": root, "trust_agent": Trust()}
    asyncio.run(handle_rem_read({"request_id": "read-1"}, send, conn, routes))
    return sent[0]


def test_owner_reads_rem_html_but_other_peer_cannot(tmp_path):
    root = tmp_path / "rem"
    prepare(root)
    Notebook(root).write("projects/example.md", "# Example\n\nOwner-only note.")
    assert reader.refresh(root, ("remote",))

    allowed = request(root)
    assert allowed["ok"] is True
    assert "Owner-only note." in allowed["html"]
    assert request(root, address="visitor")["ok"] is False
    assert request(root, authenticated=False)["ok"] is False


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
