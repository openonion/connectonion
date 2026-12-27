"""`co host --agent agent.py` honours the project's .env, and says where each setting came from.

#2768: a project whose .env said CO_INVITE_CODE=abc refused `abc` whenever
~/.co/keys.env held another code. The CLI reads keys.env into its own
environment and then becomes agent.py, which took those values for shell
exports, and an export outranks the project's .env. `python agent.py` was right;
only `co host` was wrong, so nothing in one process could show it. These tests
start the second process.
"""

import json
import os
import subprocess
import sys

import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.main import app

SHOW = """
import json, os
at_start = dict(os.environ)
from connectonion import environment
from connectonion.environment import load_project_env, setting_source
from pathlib import Path
load_project_env(Path.cwd() / ".env")   # what host() does
names = ("CO_INVITE_CODE", "OPENAI_API_KEY", "AGENT_PORT", "GOOGLE_ACCESS_TOKEN", "GOOGLE_EMAIL")
print(json.dumps({
    "before_import": at_start.get("OPENAI_API_KEY"),
    "handover_left": [k for k in os.environ if k == environment._HANDOVER],
    "values": {n: os.environ.get(n) for n in names},
    "sources": {n: setting_source(n) for n in names},
}))
"""


@pytest.fixture
def become_agent(tmp_path, monkeypatch):
    """Run the CLI in this process, then start the agent.py it would have become."""
    project = tmp_path / "shop"
    (project / ".co").mkdir(parents=True)
    (project / "agent.py").write_text(SHOW)
    home = tmp_path / "home"
    (home / ".co").mkdir(parents=True)
    for name in ("CO_INVITE_CODE", "OPENAI_API_KEY", "AGENT_PORT", "GOOGLE_ACCESS_TOKEN",
                 "GOOGLE_EMAIL", "CONNECTONION_ENV_FILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(home / ".co"))
    monkeypatch.setattr(environment, "_loaded", {})
    monkeypatch.setattr(environment, "_sources", {})
    monkeypatch.setattr(environment, "_selected", None)
    monkeypatch.chdir(project)

    def run(*args, keys="", env=None):
        (home / ".co" / "keys.env").write_text(keys)
        if env is not None:
            (project / ".env").write_text(env)
        given = {}
        monkeypatch.setattr(os, "name", "posix")
        monkeypatch.setattr(os, "execve", lambda exe, argv, env: given.update(env))
        before = dict(os.environ)
        try:
            result = CliRunner().invoke(app, [*args, "host", "--agent", "agent.py"])
        finally:
            for name in set(os.environ) - set(before):
                monkeypatch.delenv(name)
        assert given, result.output
        done = subprocess.run([sys.executable, "agent.py"], env=given, cwd=project,
                              capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout.splitlines()[-1])

    run.project, run.home = project, home
    return run


def test_the_projects_invite_code_beats_the_global_one(become_agent):
    seen = become_agent(keys="CO_INVITE_CODE=GLOBAL\n", env="CO_INVITE_CODE=PROJECT\n")

    assert seen["values"]["CO_INVITE_CODE"] == "PROJECT"
    assert seen["sources"]["CO_INVITE_CODE"].endswith("shop/.env (set by the project)")


def test_an_old_model_key_left_in_the_project_is_used_and_named(become_agent):
    """The documented order has a cost: this key is billed. So it is never silent."""
    seen = become_agent(keys="OPENAI_API_KEY=global-key\n", env="OPENAI_API_KEY=old-project-key\n")

    assert seen["values"]["OPENAI_API_KEY"] == "old-project-key"
    assert "(set by the project)" in seen["sources"]["OPENAI_API_KEY"]
    assert "old-project-key" not in seen["sources"]["OPENAI_API_KEY"]
    # An agent built at the top of agent.py reads the key before host() runs.
    assert seen["before_import"] == "old-project-key"


def test_a_project_with_no_env_keeps_the_global_settings(become_agent):
    seen = become_agent(keys="CO_INVITE_CODE=GLOBAL\nOPENAI_API_KEY=global-key\n")

    assert seen["values"]["CO_INVITE_CODE"] == "GLOBAL"
    assert seen["before_import"] == "global-key"
    assert "keys.env (global settings)" in seen["sources"]["OPENAI_API_KEY"]
    assert seen["handover_left"] == []


def test_a_shell_export_still_beats_both_files(become_agent, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "exported")

    seen = become_agent(keys="OPENAI_API_KEY=global-key\n", env="OPENAI_API_KEY=project-key\n")

    assert seen["values"]["OPENAI_API_KEY"] == "exported"
    assert seen["sources"]["OPENAI_API_KEY"] == "the process environment"


def test_an_env_file_named_for_this_run_still_beats_the_project(become_agent, tmp_path):
    chosen = tmp_path / "staging.env"
    chosen.write_text("OPENAI_API_KEY=staging\n")

    seen = become_agent("--env-file", str(chosen), env="OPENAI_API_KEY=project-key\n")

    assert seen["values"]["OPENAI_API_KEY"] == "staging"
    assert seen["sources"]["OPENAI_API_KEY"] == str(chosen)


def test_the_port_flag_beats_a_port_in_the_projects_env(tmp_path, monkeypatch):
    monkeypatch.setattr(environment, "_loaded", {})
    monkeypatch.setattr(environment, "_sources", {})
    monkeypatch.setattr(environment, "_selected", None)
    monkeypatch.delenv("AGENT_PORT", raising=False)
    (tmp_path / ".env").write_text("AGENT_PORT=8000\n")

    given = environment.agent_environment(tmp_path / ".env", AGENT_PORT="9001")

    assert given["AGENT_PORT"] == "9001"
    assert "AGENT_PORT" not in json.loads(given[environment._HANDOVER])


def test_two_google_accounts_are_not_mixed_on_the_way(become_agent):
    seen = become_agent(keys="GOOGLE_ACCESS_TOKEN=global-a\nGOOGLE_EMAIL=global@x\n",
                        env="GOOGLE_ACCESS_TOKEN=project-a\n")

    assert seen["values"]["GOOGLE_ACCESS_TOKEN"] == "project-a"
    assert seen["values"]["GOOGLE_EMAIL"] is None


class TestWhereTheModelKeyCameFrom:
    @pytest.fixture(autouse=True)
    def clean(self, tmp_path, monkeypatch):
        monkeypatch.setattr(environment, "_loaded", {})
        monkeypatch.setattr(environment, "_sources", {})
        monkeypatch.setattr(environment, "_selected", None)
        monkeypatch.delenv("CONNECTONION_ENV_FILE", raising=False)
        monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path))
        # setenv first, so whatever publish_values writes is undone.
        monkeypatch.setenv("OPENAI_API_KEY", "x")
        monkeypatch.delenv("OPENAI_API_KEY")

    def test_an_agent_built_before_the_project_env_was_read_says_so(self, tmp_path):
        """`python agent.py` with a module-level Agent: the project's key came too late for it."""
        from connectonion.core.llm import OpenAILLM
        from connectonion.network.host.server import _model_key_source

        (tmp_path / "keys.env").write_text("OPENAI_API_KEY=global-key\n")
        environment.load_environment()
        llm = OpenAILLM(model="gpt-5")
        (tmp_path / ".env").write_text("OPENAI_API_KEY=project-key\n")
        environment.load_project_env(tmp_path / ".env")

        line = _model_key_source(llm)

        assert "keys.env (global settings;" in line
        assert "co host --agent agent.py" in line
        assert "global-key" not in line and "project-key" not in line

    def test_a_key_passed_in_code_is_not_blamed_on_a_file(self):
        from connectonion.core.llm import OpenAILLM
        from connectonion.network.host.server import _model_key_source

        assert _model_key_source(OpenAILLM(model="gpt-5", api_key="in-code")) == "set in the agent's own code"

    def test_an_agent_with_no_key_of_its_own_says_nothing(self):
        from connectonion.network.host.server import _model_key_source

        assert _model_key_source(object()) is None


class TestCoStatusAsksTheRunningHost:
    @pytest.fixture
    def recorded(self, tmp_path, monkeypatch):
        from connectonion import address
        from connectonion.network.host import server

        co_dir = tmp_path / ".co"
        co_dir.mkdir()
        address.save(address.generate(), co_dir)
        identity = address.load(co_dir)
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(server, "_answers_as", lambda port, address: False)
        server.claim_identity(co_dir, identity, "shop", 8044)
        server._record_setting_sources(co_dir, identity, {
            "Invite code": "set — CO_INVITE_CODE in ~/shop/.env (set by the project), not printed here",
            "Model key": "OPENAI_API_KEY in ~/.co/keys.env (global settings)"})
        return server

    def test_it_names_both_sources_while_the_host_runs(self, recorded, monkeypatch, capsys):
        from connectonion.cli.commands.status_commands import _show_running_host

        monkeypatch.setattr(recorded, "_answers_as", lambda port, address: port == 8044)
        _show_running_host()

        out = " ".join(capsys.readouterr().out.split())
        assert "Running Host shop: port 8044" in out
        assert "Invite code: set — CO_INVITE_CODE in ~/shop/.env (set by the project)" in out
        assert "Model key: OPENAI_API_KEY in ~/.co/keys.env (global settings)" in out

    def test_a_stopped_host_is_not_described(self, recorded, capsys):
        from connectonion.cli.commands.status_commands import _show_running_host

        _show_running_host()

        assert capsys.readouterr().out == ""
