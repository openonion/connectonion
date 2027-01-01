"""Unit tests for connectonion.cli.commands.sub_commands."""

import json
import re
from pathlib import Path

import httpx
import pytest

from connectonion import address
from connectonion.cli.commands import fanout, sub_commands as sub


_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _plain(text: str) -> str:
    """Strip ANSI color escapes — Rich console output is colored by default."""
    return _ANSI_RE.sub("", text)


KEYS = address.generate()
ADDR = KEYS["address"]
ALIAS = "alice"
PROFILE_BODY = {
    "alias": ALIAS,
    "bio": "Test publisher",
    "version": "v0.2.0",
    "attestation_version": "profile-v2",
    "revision": 1,
    "skills": [
        {"name": "alpha", "description": "Alpha skill"},
        {"name": "beta", "description": "Beta skill"},
    ],
}
ALPHA_BODY = "---\nname: alpha\ndescription: Alpha skill\n---\nAlpha content\n"
BETA_BODY = "---\nname: beta\ndescription: Beta skill\n---\nBeta content\n"


def _signed_envelope():
    full = json.loads(json.dumps(PROFILE_BODY))
    full["skills"][0]["body"] = ALPHA_BODY
    full["skills"][1]["body"] = BETA_BODY
    canonical = json.dumps(full, sort_keys=True, separators=(",", ":"))
    return {
        "profile": PROFILE_BODY,
        "publisher": ADDR,
        "signature": address.sign(KEYS, canonical.encode()).hex(),
        "signature_version": "profile-v2",
    }


@pytest.fixture
def isolated_home(tmp_path, monkeypatch):
    """Redirect every filesystem destination to tmp_path."""
    co_home = tmp_path / ".co"
    co_home.mkdir()
    monkeypatch.setattr(sub, "CO_HOME", co_home)
    monkeypatch.setattr(sub, "SUBS_DIR", co_home / "subs")
    monkeypatch.setattr(sub, "SUBS_LIST", co_home / "subscriptions.txt")
    monkeypatch.setattr(fanout, "HOME", tmp_path)
    return tmp_path


@pytest.fixture
def fake_relay(monkeypatch):
    """Stub httpx.get with canned profile + skill body responses."""

    def _fake_get(url, timeout=None):
        if url.endswith(f"/agents/{ADDR}/profile"):
            return _Response(json=_signed_envelope())
        if url.endswith(f"/agents/{ADDR}/skills/alpha"):
            return _Response(json={"name": "alpha", "body": ALPHA_BODY})
        if url.endswith(f"/agents/{ADDR}/skills/beta"):
            return _Response(json={"name": "beta", "body": BETA_BODY})
        raise AssertionError(f"unexpected URL: {url}")

    monkeypatch.setattr(sub.httpx, "get", _fake_get)


class _Response:
    def __init__(self, *, json=None, text=None, content_type="application/json"):
        self._json = json
        self._text = text if text is not None else ""
        self.headers = {"content-type": content_type}
        self.status_code = 200

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("err", request=None, response=None)

    def json(self):
        return self._json

    @property
    def text(self):
        return self._text


def test_add_writes_subscriptions_file_and_mirrors_bundle(isolated_home, fake_relay):
    sub.handle_sub_sync_one(ADDR)

    subs_file = isolated_home / ".co" / "subscriptions.txt"
    assert subs_file.exists()
    content = subs_file.read_text(encoding="utf-8")
    assert f"{ADDR} {ALIAS}" in content
    assert content.startswith("# ~/.co/subscriptions.txt")

    bundle = isolated_home / ".co" / "subs" / ALIAS
    assert (bundle / "agent.json").exists()
    assert json.loads((bundle / "agent.json").read_text())["alias"] == ALIAS
    assert (bundle / "skills" / "alpha" / "SKILL.md").read_text() == ALPHA_BODY
    assert (bundle / "skills" / "beta" / "SKILL.md").read_text() == BETA_BODY


def test_add_extracts_body_from_json_wrapper(isolated_home, fake_relay):
    """Relay wraps skill bodies in {'body': '...'} — we unwrap, not write JSON."""
    sub.handle_sub_sync_one(ADDR)
    alpha = isolated_home / ".co" / "subs" / ALIAS / "skills" / "alpha" / "SKILL.md"
    assert alpha.read_text().startswith("---\nname: alpha")
    assert "body" not in alpha.read_text()  # not the JSON wrapper


def test_add_fans_out_to_detected_tools(isolated_home, fake_relay):
    (isolated_home / ".claude").mkdir()
    (isolated_home / ".codex").mkdir()

    sub.handle_sub_sync_one(ADDR)

    assert (isolated_home / ".claude" / "plugins" / ALIAS).is_symlink()
    assert (isolated_home / ".codex" / "skills" / f"{ALIAS}-alpha").is_symlink()
    assert (isolated_home / ".codex" / "skills" / f"{ALIAS}-beta").is_symlink()


def test_add_is_idempotent_no_duplicate_lines(isolated_home, fake_relay):
    sub.handle_sub_sync_one(ADDR)
    sub.handle_sub_sync_one(ADDR)
    lines = [l for l in (isolated_home / ".co" / "subscriptions.txt").read_text().splitlines()
             if l and not l.startswith("#")]
    assert lines == [f"{ADDR} {ALIAS}"]


def test_list_with_no_subscriptions_does_not_crash(isolated_home, capsys):
    sub.handle_sub_list()
    out = _plain(capsys.readouterr().out)
    assert "No subscriptions" in out
    assert "co sub sync <0xaddress>" in out


def test_list_after_add_shows_alias_version_and_skill_count(isolated_home, fake_relay, capsys):
    sub.handle_sub_sync_one(ADDR)
    capsys.readouterr()  # drain

    sub.handle_sub_list()
    out = _plain(capsys.readouterr().out)
    assert ALIAS in out
    assert "v0.2.0" in out
    assert "2" in out  # skill count


def test_remove_by_address_clears_record_and_bundle(isolated_home, fake_relay):
    (isolated_home / ".claude").mkdir()
    sub.handle_sub_sync_one(ADDR)
    bundle = isolated_home / ".co" / "subs" / ALIAS
    watermark = sub._freshness_path(ADDR)
    assert bundle.exists()
    assert watermark.exists()

    sub.handle_sub_remove(ADDR)

    assert not bundle.exists()
    assert not (isolated_home / ".claude" / "plugins" / ALIAS).exists()
    remaining = [l for l in (isolated_home / ".co" / "subscriptions.txt").read_text().splitlines()
                 if l and not l.startswith("#")]
    assert remaining == []
    assert watermark.exists(), "unsubscribe must not erase authenticated history"


def test_remove_by_alias_works_too(isolated_home, fake_relay):
    sub.handle_sub_sync_one(ADDR)
    sub.handle_sub_remove(ALIAS)
    bundle = isolated_home / ".co" / "subs" / ALIAS
    assert not bundle.exists()


def test_remove_unknown_target_is_a_no_op(isolated_home, capsys):
    sub.handle_sub_remove("0x" + "1" * 64)
    out = _plain(capsys.readouterr().out)
    assert "Not subscribed" in out
    assert "co sub list" in out


def test_bare_alias_without_prior_subscription_errors_out(isolated_home, capsys):
    """Aliases are dangerous — we never resolve them remotely. Only locally-pinned
    aliases (already in subscriptions.txt) are accepted as a refresh shortcut."""
    with pytest.raises(SystemExit):
        sub.handle_sub_sync_one("alice")  # not in subscriptions.txt
    out = _plain(capsys.readouterr().out)
    assert "not a 0x address" in out
    assert "co sub sync <0xaddress>" in out


def test_alias_refresh_works_when_address_already_pinned(isolated_home, fake_relay):
    """If alias is already in subscriptions.txt, we can refresh by alias."""
    sub.handle_sub_sync_one(ADDR)
    # Now alice is pinned to ADDR — using the alias should refresh, not error
    sub.handle_sub_sync_one(ALIAS)
    lines = [l for l in (isolated_home / ".co" / "subscriptions.txt").read_text().splitlines()
             if l and not l.startswith("#")]
    assert lines == [f"{ADDR} {ALIAS}"]


def test_sync_all_with_no_subscriptions_prints_hint(isolated_home, capsys):
    sub.handle_sub_sync_all()
    out = _plain(capsys.readouterr().out)
    assert "No subscriptions" in out


def test_sync_all_refreshes_every_pinned_publisher(isolated_home, fake_relay):
    sub.handle_sub_sync_one(ADDR)
    bundle = isolated_home / ".co" / "subs" / ALIAS
    # Corrupt the mirrored profile so we can detect the refresh
    (bundle / "agent.json").write_text("{}", encoding="utf-8")

    sub.handle_sub_sync_all()

    # Profile should be re-pulled (alias restored)
    assert json.loads((bundle / "agent.json").read_text())["alias"] == ALIAS


@pytest.mark.parametrize("problem", ["another address", "http 500"])
def test_sync_all_names_a_refused_publisher_and_refreshes_the_rest(
    isolated_home, fake_relay, monkeypatch, capsys, problem
):
    sub.handle_sub_sync_one(ADDR)
    bundle = isolated_home / ".co" / "subs" / ALIAS
    (bundle / "agent.json").write_text("{}", encoding="utf-8")
    other = "0x" + "b" * 64
    sub._write_subs([(other, "moved-publisher"), (ADDR, ALIAS)])
    real = sub._fetch_profile

    def fetch(address, relay):
        if address != other:
            return real(address, relay)
        if problem == "http 500":
            request = httpx.Request("GET", relay)
            raise httpx.HTTPStatusError("500 [oops]", request=request, response=httpx.Response(500, request=request))
        return {"profile": {}, "publisher": ADDR}

    monkeypatch.setattr(sub, "_fetch_profile", fetch)
    capsys.readouterr()
    with pytest.raises(SystemExit) as stopped:
        sub.handle_sub_sync_all()

    out = _plain(capsys.readouterr().out)
    assert stopped.value.code == 1
    assert f"moved-publisher ({other}) not refreshed" in out
    assert "co sub remove moved-publisher" in out
    assert "1 of 2 refreshed" in out
    assert json.loads((bundle / "agent.json").read_text())["alias"] == ALIAS


def _profile_relay(monkeypatch, *, alias, revision, bodies):
    """Serve one coherent signed revision, including omitted public bodies."""
    profile = {
        "alias": alias, "bio": "Test publisher", "version": "v0.2.0",
        "attestation_version": "profile-v2", "revision": revision,
        "skills": [{"name": name, "description": name} for name in bodies],
    }
    signed = json.loads(json.dumps(profile))
    for skill in signed["skills"]:
        if bodies[skill["name"]] is not None:
            skill["body"] = bodies[skill["name"]]
    canonical = json.dumps(signed, sort_keys=True, separators=(",", ":"))
    envelope = {
        "profile": profile, "publisher": ADDR,
        "signature_version": "profile-v2",
        "signature": address.sign(KEYS, canonical.encode()).hex(),
    }

    def get(url, timeout=None):
        if url.endswith("/profile"):
            return _Response(json=envelope)
        name = url.rsplit("/", 1)[-1]
        return _Response(json={"body": bodies[name]} if bodies[name] is not None
                         else {"error": "skill body not published"})

    monkeypatch.setattr(sub.httpx, "get", get)


def test_refresh_removes_withdrawn_skill_from_mirror_and_installs(
    isolated_home, monkeypatch,
):
    (isolated_home / ".codex").mkdir()
    _profile_relay(monkeypatch, alias="alice", revision=1,
                   bodies={"alpha": ALPHA_BODY, "beta": BETA_BODY})
    sub.handle_sub_sync_one(ADDR)
    _profile_relay(monkeypatch, alias="alice", revision=2,
                   bodies={"alpha": ALPHA_BODY, "beta": None})
    sub.handle_sub_sync_one(ADDR)
    bundle = isolated_home / ".co" / "subs" / "alice"
    assert not (bundle / "skills" / "beta").exists()
    assert not (isolated_home / ".codex" / "skills" / "alice-beta").is_symlink()
    assert (isolated_home / ".codex" / "skills" / "alice-alpha").is_symlink()


def test_refresh_removes_cursor_rule_when_frontmatter_disappears(
    isolated_home, monkeypatch,
):
    (isolated_home / ".cursor").mkdir()
    _profile_relay(monkeypatch, alias="alice", revision=1, bodies={"alpha": ALPHA_BODY})
    sub.handle_sub_sync_one(ADDR)
    rule = isolated_home / ".cursor" / "rules" / "alice-alpha.mdc"
    assert rule.exists()

    _profile_relay(monkeypatch, alias="alice", revision=2,
                   bodies={"alpha": "Skill body without frontmatter"})
    sub.handle_sub_sync_one(ADDR)
    assert not rule.exists()


def test_publisher_alias_change_keeps_pinned_local_install_name(
    isolated_home, monkeypatch,
):
    (isolated_home / ".codex").mkdir()
    _profile_relay(monkeypatch, alias="alice", revision=1, bodies={"alpha": ALPHA_BODY})
    sub.handle_sub_sync_one(ADDR)
    _profile_relay(monkeypatch, alias="alice-new", revision=2, bodies={"alpha": ALPHA_BODY})
    sub.handle_sub_sync_one(ADDR)
    assert (isolated_home / ".co" / "subs" / "alice" / "agent.json").exists()
    assert not (isolated_home / ".co" / "subs" / "alice-new").exists()
    assert (isolated_home / ".codex" / "skills" / "alice-alpha").is_symlink()
    assert f"{ADDR} alice" in (isolated_home / ".co" / "subscriptions.txt").read_text()


def test_failed_staging_keeps_previous_mirror(isolated_home, monkeypatch):
    (isolated_home / ".codex").mkdir()
    _profile_relay(monkeypatch, alias="alice", revision=1, bodies={"alpha": ALPHA_BODY})
    sub.handle_sub_sync_one(ADDR)
    _profile_relay(monkeypatch, alias="alice", revision=2, bodies={"alpha": "new"})
    def fail_before_commit(body, name):
        raise OSError("disk full")
    monkeypatch.setattr(sub, "strip_tool_grants", fail_before_commit)
    with pytest.raises(OSError, match="disk full"):
        sub.handle_sub_sync_one(ADDR)
    skill = isolated_home / ".co" / "subs" / "alice" / "skills" / "alpha" / "SKILL.md"
    assert skill.read_text() == ALPHA_BODY
    installed = isolated_home / ".codex" / "skills" / "alice-alpha" / "SKILL.md"
    assert installed.read_text() == ALPHA_BODY
