"""Bare `co deploy` says ConnectOnion Cloud is retired, before it packages or uploads anything.

#4029: Cloud was retired on 2026-12-21, and the CLI still offered it: `co
deploy` packed the project, printed "Deploying to ConnectOnion Cloud...",
uploaded, and only then heard from the server that there is no such thing.
"""

import re

import pytest
import requests
from typer.testing import CliRunner

from connectonion.cli.commands import deploy_commands, server_commands
from connectonion.cli.main import app


def _run(*args):
    result = CliRunner().invoke(app, ["deploy", *args])
    return result, re.sub(r"\x1b\[[0-9;]*m", "", result.output)


@pytest.fixture(autouse=True)
def nothing_leaves(monkeypatch, tmp_path):
    def refuse(*args, **kwargs):
        pytest.fail("a retired deploy packaged or uploaded something")

    monkeypatch.setattr(requests, "post", refuse)
    monkeypatch.setattr(deploy_commands, "_build_tarball", refuse)
    monkeypatch.setattr(server_commands, "_load", lambda: {})
    project = tmp_path / "shop"
    (project / ".co").mkdir(parents=True)
    (project / ".co" / "host.yaml").write_text("name: shop\nentrypoint: agent.py\n")
    (project / "agent.py").write_text("from connectonion import host\nhost(None)\n")
    monkeypatch.chdir(project)


def test_it_says_so_and_gives_the_two_steps():
    result, out = _run()

    assert result.exit_code == 1
    assert "ConnectOnion Cloud is retired: we no longer host agents." in out
    assert "co server add prod --ssh" in out and "co deploy --to prod" in out
    assert out.strip().splitlines()[-1].startswith("Next: co server add")


@pytest.mark.parametrize("servers, listed, step", [
    (["shop-box"], "shop-box", "co deploy --to shop-box"),
    (["shop-box", "archive"], "archive, shop-box", "co deploy --to <server>"),  # theirs to pick
])
def test_someone_with_a_server_is_sent_straight_to_it(monkeypatch, servers, listed, step):
    monkeypatch.setattr(server_commands, "_load", lambda: dict.fromkeys(servers, {}))

    result, out = _run()

    assert result.exit_code == 1
    assert f"Your servers: {listed}" in out
    assert out.strip().splitlines()[-1] == f"Next: {step}"


@pytest.mark.parametrize("args, flag", [
    (("--template", "co-ai"), "--template"),
    (("--skills", "./skills"), "--skills"),
    (("--name", "shop"), "--name"),
])
def test_a_cloud_only_flag_is_named_as_retired(args, flag):
    result, out = _run(*args)

    assert result.exit_code == 1
    assert "Cloud is retired" in out
    assert f"{flag} only worked with Cloud" in out


def test_the_help_no_longer_offers_cloud():
    result, out = _run("--help")

    assert result.exit_code == 0
    assert "co server add" in out and "co deploy --to" in " ".join(out.split())
    assert "Deploy to ConnectOnion Cloud" not in out
