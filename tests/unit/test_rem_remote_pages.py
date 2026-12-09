"""The remote reader boots light and queries each page as it opens (#3699).

The owner's notebook outgrew the one-frame snapshot: 35 MB of reader data, a 17 MiB
remote page, refused at the 16 MiB cap. SQLite is the truth (#3662); the Host answers
queries from it. So the page O Chat receives carries the first screen and every page's
metadata, and a page's body, translations and session turns come from the Host, by a
signed `WIKI_READ {op: "page"}`, when that page opens.
"""

import asyncio
import json
import re

import pytest

from connectonion.network.host.ws_router.rem import handle_rem_read
from connectonion.rem import reader
from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook

# Far below what a phone downloads comfortably and far below the old 16 MiB frame.
BOOT_BUDGET = 4 * 1024 * 1024
TURN = "Checked the quarterly budget against the ledger; the totals agree now. " * 30


class Owner:
    def is_admin(self, address):
        return address == "owner"


def _ask(root, **data):
    sent = []

    async def send(frame):
        sent.append(frame)

    conn = {"authenticated": True, "signed_commands": True, "agent_address": "owner"}
    asyncio.run(handle_rem_read({"request_id": "r1", **data}, send, conn,
                                {"rem_root": root, "trust_agent": Owner()}))
    return sent[0]


def _big_notebook(root):
    """A notebook of the real shape past the old cap: long agent sessions, many people."""
    prepare(root)
    book = Notebook(root)
    for i in range(70):
        typed = "\n".join(f"### 09:{j:02d}\n> Turn {j} of session {i}. {TURN}" for j in range(110))
        book.write(f"sessions/session-{i:03d}.md",
                   f"# Session {i}\n\n## Facts\n- Agent: Codex\n- Session: s-{i}\n- Status: ended\n\n"
                   f"## What you typed\n{typed}\n")
    for i in range(100):
        book.write(f"people/person-{i:03d}.md",
                   f"# Person {i}\n\n## Facts\n- Email: person{i}@example.org\n\n"
                   f"## Notes\n{'Met at the spring planning review; follows up by mail. ' * 240}\n")
    assert sum(path.stat().st_size for path in root.rglob("*.md")) > 16 * 1024 * 1024
    assert reader.refresh(root, ("remote", "full"))
    return root


# Building a 17 MiB notebook's snapshot is the point of this test: about 15 s here, slower on CI runners.
@pytest.mark.timeout(300)
def test_a_notebook_past_16_mib_boots_light_and_each_page_comes_by_query(tmp_path):
    big = _big_notebook(tmp_path / "rem")

    page = _ask(big)
    assert page["ok"] is True
    # The reader's own code is about 2.2 MB of it; the notebook's share stays small.
    assert len(page["html"].encode()) < BOOT_BUDGET, len(page["html"].encode())
    assert "Turn 109 of session 3." not in page["html"]

    session = _ask(big, op="page", record="sessions/session-003.md")
    assert session["ok"] is True, session
    record = session["result"]["record"]
    assert record["path"] == "sessions/session-003.md" and "body_deferred" not in record
    assert "Turn 109 of session 3." in record["text"]
    assert len(record["session_messages"]) == 110

    person = _ask(big, op="page", record="people/person-007.md")["result"]["record"]
    assert person["text"].count("Met at the spring planning review") == 240

    missing = _ask(big, op="page", record="people/nobody.md")
    assert missing["ok"] is False and "nobody" in missing["error"]

    # One loader decides embedded or fetched; the owner's own snapshot stays whole.
    data = json.loads(reader.cached_page(big, "data.json")[0])
    whole = next(r for r in data["records"] if r["path"] == "sessions/session-003.md")
    assert "Turn 109 of session 3." in whole["text"] and not whole.get("body_deferred")
    assert not re.search(r'"page_query":\s*true', reader.render(big))
