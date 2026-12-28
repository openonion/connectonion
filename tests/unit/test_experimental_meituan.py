"""co meituan hands Meituan's own CLI one question, and the token only through its environment."""

import subprocess
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api, native
from connectonion.cli.main import app

runner = CliRunner()
TOKEN = "meituan-test-token"


@pytest.fixture
def calls(monkeypatch):
    captured = []
    monkeypatch.setenv("MEITUAN_HT_TOKEN", TOKEN)
    monkeypatch.setattr(native.shutil, "which", lambda name: "/bin/" + name)
    monkeypatch.setattr(native.subprocess, "run",
                        lambda args, **kwargs: captured.append((args, kwargs)) or SimpleNamespace(returncode=0))
    return captured


@pytest.mark.parametrize("query", ["外滩附近的酒店", "--help; rm -rf /"])
def test_search_passes_the_question_whole_and_the_token_out_of_sight(query, calls):
    result = runner.invoke(app, ["meituan", "search", "--city", "上海", "--", query])
    assert result.exit_code == 0, result.output
    args, options = calls[0]
    assert args == ["/bin/ht-ai-open", "query", "--city=上海", f"--query={query}", "-o", "json"]
    assert options["env"]["MEITUAN_HT_TOKEN"] == TOKEN and "PATH" in options["env"]
    assert options["timeout"] > 120  # ht-ai-open itself waits 120 seconds for Meituan
    assert TOKEN not in " ".join(args) + result.output


def test_a_missing_city_is_asked_for_instead_of_searching_beijing(calls):
    assert runner.invoke(app, ["meituan", "search", "酒店"]).exit_code == 2
    assert not calls


def test_a_missing_token_names_the_command_that_saves_it(calls, monkeypatch):
    monkeypatch.delenv("MEITUAN_HT_TOKEN")
    failure = runner.invoke(app, ["meituan", "search", "酒店", "--city", "上海"]).exception
    assert isinstance(failure, api.ExperimentError) and "co env set MEITUAN_HT_TOKEN" in str(failure)
    assert not calls


def test_a_slow_answer_is_one_line(calls, monkeypatch):
    def slow(args, **kwargs):
        raise subprocess.TimeoutExpired(args, kwargs["timeout"])

    monkeypatch.setattr(native.subprocess, "run", slow)
    failure = runner.invoke(app, ["meituan", "search", "酒店", "--city", "上海"]).exception
    assert isinstance(failure, api.ExperimentError) and "130 seconds" in str(failure)
