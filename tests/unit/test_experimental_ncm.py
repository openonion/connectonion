"""`co ncm` (#4245), offline: NetEase's ncm-cli is a stand-in with invented songs. Its refusals are the real ones."""

import json
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import native
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
LONG, DIGITS = "330AC3639A5C32EE474A474D64654431", "1455581208"


@pytest.fixture
def ncm(monkeypatch):
    fake = SimpleNamespace(calls=[], stdout='{"code": 200, "data": {"records": []}}', stderr="", exits=0, installed=True)

    def run(words, **_):
        fake.calls.append(words[1:])
        return SimpleNamespace(returncode=fake.exits, stdout=fake.stdout, stderr=fake.stderr)

    monkeypatch.setattr(native.shutil, "which", lambda name: name if fake.installed else None)
    monkeypatch.setattr(native.subprocess, "run", run)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    return fake


def ask(*words):
    result = runner.invoke(app, ["ncm", *words])
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout.splitlines()[0])


def refused(*words):
    result = runner.invoke(app, ["ncm", *words])
    assert isinstance(result.exception, ExperimentError), result.output
    return str(result.exception)


def test_search_prints_the_answer_unchanged_and_sends_only_the_search_words(ncm):
    assert ask("search", "Joe Hisaishi") == {"code": 200, "data": {"records": []}}
    assert ncm.calls == [["search", "song", "--keyword", "Joe Hisaishi", "--userInput", "Search songs: Joe Hisaishi"]]


def test_play_gives_both_ids(ncm):
    ncm.stdout = '{"success": true}'
    ask("play", LONG, DIGITS)
    ask("play", LONG, DIGITS, "--playlist")
    assert ncm.calls == [["play", kind, "--encrypted-id", LONG, "--original-id", DIGITS] for kind in ("--song", "--playlist")]


@pytest.mark.parametrize("ids", [(DIGITS, LONG), (LONG, "x"), ("abc", DIGITS), (LONG + "A", DIGITS)])
def test_ids_that_are_not_a_pair_are_refused_before_anything_plays(ncm, ids):
    assert "Give both IDs" in refused("play", *ids) and ncm.calls == []


def test_a_refusal_that_exits_with_0_is_an_error(ncm):
    ncm.stdout = '{"success": false, "message": "请先登录实名账号，执行 ncm-cli login 完成登录"}'
    assert refused("play", LONG, DIGITS).endswith("Next: ncm-cli login")


def test_a_command_that_is_not_there_yet_leads_to_the_sign_in(ncm):
    ncm.exits, ncm.stdout, ncm.stderr = 1, "", "error: unknown command 'search'"
    assert "Next: ncm-cli login" in refused("search", "x")


def test_a_missing_key_says_where_to_apply(ncm):
    ncm.exits, ncm.stdout, ncm.stderr = 1, "", "[错误] API key 未设置，请通过以下方式之一配置："
    assert "Next: apply for a key at " in refused("state")


@pytest.mark.parametrize("answer", ['{"code": 301, "message": "请求总量超限"}', '{"success": false}', "oops"])
def test_any_other_refusal_keeps_the_reason_and_a_next_step(ncm, answer):
    ncm.stdout = answer
    assert "Next: ncm-cli recommend --help" in refused("daily")


def test_a_missing_player_says_how_to_install_it(ncm):
    ncm.stdout = '{"success": false, "message": "mpv not found"}'
    assert "brew install mpv" in refused("play", LONG, DIGITS)


def test_a_playlist_waits_for_yes(ncm):
    assert ask("playlist", "create", "Focus")["body"] == {"name": "Focus"} and ncm.calls == []
    ask("playlist", "create", "Focus", "--yes")
    assert ncm.calls[0][:4] == ["playlist", "create", "--playlistName", "Focus"]


def test_words_that_are_options_or_empty_are_refused(ncm):
    refused("search", " "), refused("search", "--", "-x"), refused("playlist", "create", " ", "--yes")
    assert ncm.calls == []


def test_a_missing_program_says_how_to_get_it(ncm):
    ncm.installed = False
    assert "Next: npm install -g @music163/ncm-cli" in refused("stop")
