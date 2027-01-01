"""A fresh ``co ai`` owner always has one private way back in."""

import os
import re

from connectonion.cli.co_ai.main import _ensure_owner_invite
from connectonion.network.trust.fast_rules import evaluate_request
import pytest

# Agents and hosts built here write .co/ under the working directory; each
# test gets its own, not the repository's shared one (tests/conftest.py).
pytestmark = pytest.mark.usefixtures("own_project")


def test_a_fresh_install_mints_one_private_invite(tmp_path, monkeypatch):
    co_dir = tmp_path / ".co"
    co_dir.mkdir()
    (co_dir / "keys.env").write_text("AGENT_ADDRESS=0xowner\n", encoding="utf-8")
    monkeypatch.delenv("CO_INVITE_CODE", raising=False)

    created = _ensure_owner_invite(co_dir)

    code = os.environ["CO_INVITE_CODE"]
    assert created is True
    assert re.fullmatch(r"[A-HJ-NP-Z2-9]{5}(?:-[A-HJ-NP-Z2-9]{5}){2}", code)
    assert f"CO_INVITE_CODE={code}\n" in (co_dir / "keys.env").read_text()
    if os.name != "nt":
        assert (co_dir / "keys.env").stat().st_mode & 0o777 == 0o600


def test_restart_keeps_the_invite_people_already_hold(tmp_path, monkeypatch):
    co_dir = tmp_path / ".co"
    co_dir.mkdir()
    keys_env = co_dir / "keys.env"
    keys_env.write_text("CO_INVITE_CODE=KEPT2-KEPT3-KEPT4\n", encoding="utf-8")
    monkeypatch.delenv("CO_INVITE_CODE", raising=False)

    created = _ensure_owner_invite(co_dir)

    assert created is False
    assert os.environ["CO_INVITE_CODE"] == "KEPT2-KEPT3-KEPT4"
    assert keys_env.read_text().count("CO_INVITE_CODE=") == 1


def test_an_explicit_project_invite_wins_without_copying_it_global(tmp_path, monkeypatch):
    co_dir = tmp_path / ".co"
    co_dir.mkdir()
    keys_env = co_dir / "keys.env"
    keys_env.write_text("AGENT_ADDRESS=0xowner\n", encoding="utf-8")
    monkeypatch.setenv("CO_INVITE_CODE", "LOCAL-OWNER-CODE2")

    created = _ensure_owner_invite(co_dir)

    assert created is False
    assert "CO_INVITE_CODE" not in keys_env.read_text()


def test_the_new_invite_opens_only_for_the_client_who_knows_it(tmp_path, monkeypatch):
    co_dir = tmp_path / ".co"
    co_dir.mkdir()
    (co_dir / "keys.env").touch()
    monkeypatch.delenv("CO_INVITE_CODE", raising=False)
    _ensure_owner_invite(co_dir)
    policy = {
        "onboard": {"invite_code": ["$CO_INVITE_CODE"]},
        "default": "deny",
    }

    assert evaluate_request(policy, "0xowner-client", {"invite_code": os.environ["CO_INVITE_CODE"]}) == "allow"
    assert evaluate_request(policy, "0xunrelated", {"invite_code": "SOMEONE-ELSES-CODE2"}) == "deny"


# Owner, 2026-09-29: on a fresh laptop `co ai` did not show the invite code, so
# the person setting it up could not connect a client without knowing to run
# `co keys --reveal`. The owner sees it in their own terminal; a log does not.

class _Stream:
    def __init__(self, tty):
        self.tty, self.text = tty, ""
    def isatty(self):
        return self.tty
    def write(self, text):
        self.text += text
    def flush(self):
        pass


def test_the_owner_sees_the_invite_code_in_their_terminal(monkeypatch):
    from connectonion.cli.co_ai.main import show_owner_card
    monkeypatch.setenv("CO_INVITE_CODE", "ABCDE-FGHJK-MNPQR")
    out = _Stream(tty=True)
    show_owner_card("0x" + "a" * 64, stream=out)
    assert "ABCDE-FGHJK-MNPQR" in out.text
    assert "0x" + "a" * 64 in out.text
    assert "https://chat.openonion.ai/0x" + "a" * 64 in out.text
    assert "skill" not in out.text.lower()


def test_a_log_never_carries_the_invite_code(monkeypatch):
    """Deployed, stdout is journalctl: readable by anyone on the box, kept for
    as long as the logs. It says where the code is, not what it is."""
    from connectonion.cli.co_ai.main import show_owner_card
    monkeypatch.setenv("CO_INVITE_CODE", "ABCDE-FGHJK-MNPQR")
    out = _Stream(tty=False)
    show_owner_card("0x" + "a" * 64, stream=out)
    assert "ABCDE-FGHJK-MNPQR" not in out.text
    assert "co keys --reveal" in out.text


class TestTheOwnersOwnBrowser:

    def _card(self, co_dir, monkeypatch, tty=True, opens=False):
        from connectonion.cli.co_ai.main import show_owner_card
        monkeypatch.setenv("CO_INVITE_CODE", "ABCDE-FGHJK-MNPQR")
        out = _Stream(tty=tty)
        show_owner_card("0x" + "a" * 64, stream=out, co_dir=co_dir, opens=opens)
        return out.text

    def test_the_browser_co_ai_opens_brings_its_code_and_nothing_is_typed(self, monkeypatch, tmp_path):
        from connectonion.cli.co_ai.main import owner_chat_link
        from connectonion.rem.pairing import own_browser, redeem
        (tmp_path / "contacts.txt").write_text("0x" + "b" * 64 + "\n")
        link = owner_chat_link("0x" + "a" * 64, tmp_path)
        card = self._card(tmp_path, monkeypatch, opens=True)
        page, code = link.split("#pair=")
        assert page == "https://chat.openonion.ai/0x" + "a" * 64
        assert code not in card and "is known as yours" in card and "co trust admin add" not in card
        assert redeem(own_browser(tmp_path), code), "the card must not replace the code in the link"

    def test_the_code_on_the_card_makes_a_browser_the_owners_once(self, monkeypatch, tmp_path):
        from connectonion.rem.pairing import own_browser, redeem
        card = self._card(tmp_path, monkeypatch)
        code = card.split("You ")[1].split()[0]
        assert "already in" not in card
        assert redeem(own_browser(tmp_path), code) and not redeem(own_browser(tmp_path), code)

    def test_a_browser_that_came_in_before_is_told_how(self, monkeypatch, tmp_path):
        (tmp_path / "contacts.txt").write_text("0x" + "b" * 64 + "\n")
        assert "co trust admin add" in self._card(tmp_path, monkeypatch)

    def test_nothing_is_said_once_a_browser_is_known(self, monkeypatch, tmp_path):
        from connectonion.network.trust.tools import add_admin
        add_admin("0x" + "b" * 64, tmp_path)
        assert "  You " not in self._card(tmp_path, monkeypatch)

    def test_a_log_never_carries_the_code(self, monkeypatch, tmp_path):
        assert "  You " not in self._card(tmp_path, monkeypatch, tty=False)
        assert not (tmp_path / "own-browser").exists()
