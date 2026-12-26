"""One-time invites: one person, once, at the level the owner chose (#3559)."""

import os
import stat

import pytest
from typer.testing import CliRunner

from connectonion import approvals
from connectonion.cli.main import app
from connectonion.network.trust import TrustAgent, invites
from connectonion.network.trust.ws_admin import get_onboard_requirements
from connectonion.useful_plugins.tool_approval.approval import _is_control_file
from connectonion.useful_plugins.tool_approval.policy import special_class

MIRA, SAM = "0x" + "a" * 64, "0x" + "b" * 64


@pytest.fixture
def co_dir(tmp_path, monkeypatch):
    monkeypatch.delenv("CO_INVITE_CODE", raising=False)
    home = tmp_path / ".co"
    home.mkdir()
    return home


@pytest.fixture
def trust(co_dir):
    return TrustAgent("careful", co_dir=co_dir)


@pytest.mark.parametrize("level", invites.LEVELS)
def test_a_code_lets_one_person_in_at_its_level_and_then_nobody(co_dir, trust, level):
    code = invites.mint(co_dir, level, "Mira", 7)

    assert trust.verify_invite(MIRA, code.lower())  # typed on a phone, in whatever case
    assert not trust.verify_invite(SAM, code)

    assert (trust.get_level(MIRA), trust.get_level(SAM)) == (level, "stranger")
    joined = next(row for row in approvals.read(co_dir) if row["tool"] == "joined")
    assert joined["reason"] == f"one-time {level} invite for Mira" and code not in str(approvals.read(co_dir))


def test_the_shared_code_still_makes_a_contact(co_dir, trust, monkeypatch):
    monkeypatch.setenv("CO_INVITE_CODE", "SHARED")

    assert trust.verify_invite(MIRA, "SHARED") and trust.verify_invite(SAM, "SHARED")

    assert trust.get_level(MIRA) == trust.get_level(SAM) == "contact"


def test_a_late_code_and_one_taken_back_open_nothing(co_dir, trust, monkeypatch):
    late, back = invites.mint(co_dir, "contact", "", 1), invites.mint(co_dir, "whitelist", "", 7)
    invites.remove(co_dir, invites.waiting(co_dir)[1]["id"])
    assert not trust.verify_invite(MIRA, back)

    now = invites.time.time()
    monkeypatch.setattr(invites.time, "time", lambda: now + 2 * invites.DAY)
    assert not trust.verify_invite(MIRA, late) and trust.get_level(MIRA) == "stranger"


def test_no_invite_makes_an_admin(co_dir):
    with pytest.raises(ValueError):
        invites.mint(co_dir, "admin", "", 7)
    assert CliRunner().invoke(app, ["trust", "invite", "--level", "admin", "--co-dir", str(co_dir)]).exit_code == 1


@pytest.mark.parametrize("bad", [None, "", "  ", 7, ["x"], "WRONG"])
def test_what_is_not_a_code_opens_nothing(co_dir, trust, bad):
    invites.mint(co_dir, "whitelist", "", 7)

    assert not trust.verify_invite(MIRA, bad) and len(invites.waiting(co_dir)) == 1


def test_a_stranger_is_offered_the_code_field_only_while_an_invite_waits(co_dir, trust):
    assert get_onboard_requirements(trust) is None

    code = invites.mint(co_dir, "contact", "", 7)
    assert get_onboard_requirements(trust)["methods"] == ["invite_code"]

    trust.verify_invite(MIRA, code)
    assert get_onboard_requirements(trust) is None


def test_the_code_is_not_kept_and_the_file_is_the_owners(co_dir):
    code = invites.mint(co_dir, "whitelist", "Mira", 7)

    kept = co_dir / invites.FILE
    assert code.encode() not in kept.read_bytes()
    if os.name == "posix":
        assert stat.S_IMODE(kept.stat().st_mode) == 0o600
    assert _is_control_file(str(kept))
    assert special_class("bash", {"command": "co trust invite --level whitelist"}) == "authority"


def test_the_command_prints_the_code_first_and_lists_and_takes_back(co_dir, trust):
    run = lambda *words: CliRunner().invoke(app, ["trust", "invite", *words, "--co-dir", str(co_dir)])

    made = run("--level", "whitelist", "--name", "Mira", "--days", "2")
    code = made.output.splitlines()[0]
    listed = run("list").output
    assert "whitelist  Mira" in listed and code not in listed

    assert run("remove", "1").exit_code == 0 and run("remove", "1").exit_code == 1
    assert "No invite is waiting" in run("list").output and not trust.verify_invite(MIRA, code)
