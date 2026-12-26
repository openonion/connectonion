"""One person's installed co hands work to another's: files and unpushed code, a question, the answer, done."""

import html
import os
import re
import subprocess

import pytest

from .openonion_stand_in import OpenOnionStandIn

pytestmark = [pytest.mark.slow, pytest.mark.timeout(300)]


def _online(machine, server):
    address = re.search(r"AGENT_ADDRESS=(0x\w+)", (machine.home / ".co" / "keys.env").read_text(encoding="utf-8"))[1]
    machine.env.update(CONNECTONION_BACKEND_URL=server.url, OPENONION_API_KEY=address,
                       AGENT_EMAIL=f"{address[:12]}@mail.openonion.ai")
    return machine


def test_a_handoff_from_send_to_done(computer):
    with OpenOnionStandIn() as server:
        alice, bob = _online(computer("alice"), server), _online(computer("bob"), server)
        quote = os.urandom(49 * 1024 * 1024)   # one handoff carries at most 50 MB
        (alice.work / "报价.bin").write_bytes(quote)
        (alice.work / "notes.md").write_text("We chose the httpOnly cookie, not localStorage.", encoding="utf-8")

        alice.co("handoff", "contact", "bob", bob.env["AGENT_EMAIL"])
        preview = alice.co("handoff", "send", "bob", "the login token", "--from-file", "notes.md", "--file", "报价.bin")
        handoff = re.search(r"ho-[0-9a-f]{8}", preview)[0]
        assert not server.mails and not server.drops, "a preview sent something"
        alice.co("handoff", "send", "bob", "--draft", handoff, "--yes")

        assert not any(b"httpOnly" in sent for sent in server.seen[:-1]), "the server was sent readable text"
        line = re.search(r"https://\S+/codex#k=[\w-]+", html.unescape(server.mails[-1]["html"]))[0]
        accepted = bob.co("handoff", "accept", line)
        assert "We chose the httpOnly cookie" in accepted
        received = bob.home / ".co" / "handoff" / "accepted" / handoff / "files" / "报价.bin"
        assert received.read_bytes() == quote

        code = re.search(r"co handoff ask (coh\S+)", accepted)[1]
        bob.co("handoff", "ask", code, "How long does the cookie live?")
        assert "How long does the cookie live?" in alice.co("handoff", "status", handoff)
        alice.co("handoff", "answer", handoff, "30 days")
        assert "30 days" in bob.co("handoff", "status", handoff)
        bob.co("handoff", "done", code, "Done, on branch login")
        assert "Done, on branch login" in alice.co("handoff", "status", handoff)
