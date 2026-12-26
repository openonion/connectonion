"""The two co vault commands: what they print and their exit codes."""

import json

import pytest
from typer.testing import CliRunner

from connectonion.cli.browser_agent import client
from connectonion.cli.commands import vault_commands
from connectonion.cli.main import app
from connectonion.vault import entries
from connectonion.vault.entries import Entry

ACME = Entry("acme-mira", "Acme", "mira", "https://app.acme.example/login")


@pytest.fixture
def co(monkeypatch):
    monkeypatch.setattr(vault_commands.sys, "platform", "darwin")
    return lambda *args: CliRunner().invoke(app, ["vault", *args])


def test_find_names_the_next_command(co, monkeypatch):
    monkeypatch.setattr(entries, "find", lambda query: [Entry("acme-deploy", "Acme", "", ""), ACME])
    out = co("find", "acme").stdout
    assert "acme-mira" in out and "app.acme.example" in out and "no site saved" in out
    assert "Next: co vault fill acme-mira -t <tab>" in out
    assert json.loads(co("find", "acme", "--json").stdout)[1] == {
        "name": "acme-mira", "account": "mira", "site": "app.acme.example"}


def test_a_long_list_is_cut_and_says_so(co, monkeypatch):
    monkeypatch.setattr(entries, "find", lambda query: [ACME] * 25)
    out = co("find").stdout
    assert out.count("acme-mira ") == 21 and "5 more" in out  # 20 rows and the tip


@pytest.mark.parametrize("daemon, exit_code", [(0, 0), (1, 1), (2, 2), (3, 1), (4, 1), (8, 3)])
def test_exit_codes(co, monkeypatch, daemon, exit_code):
    sent = []
    monkeypatch.setattr(client, "_request", lambda line, tab: sent.append((line, tab)) or (daemon, "words"))
    result = co("fill", "acme-mira", "-t", "billing", "--for", "get the invoice")
    assert result.exit_code == exit_code
    assert sent == [("vault-fill acme-mira 'get the invoice'", "billing")]
    assert "words" in (result.stdout if exit_code == 0 else result.stderr)


def test_off_a_mac_nothing_is_sent(co, monkeypatch):
    monkeypatch.setattr(vault_commands.sys, "platform", "linux")
    monkeypatch.setattr(client, "_request", lambda *a, **k: pytest.fail("nothing to send"))
    result = co("fill", "acme-mira", "-t", "billing", "--for", "x")
    assert result.exit_code == 1 and "Mac only" in result.stderr


def test_there_is_no_command_that_prints_a_value(co):
    assert set(vault_commands.vault_app.registered_commands[i].name for i in range(2)) == {"find", "fill"}
    assert len(vault_commands.vault_app.registered_commands) == 2
