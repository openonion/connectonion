"""Tests for CLI ai and trust command handlers.

LLM-Note: Tests for cli commands ai trust

What it tests:
- Cli Commands Ai Trust functionality

Components under test:
- Module: cli_commands_ai_trust
"""

from pathlib import Path

import pytest
import typer

import connectonion.cli.commands.ai_commands as ai_mod
import connectonion.cli.commands.trust_commands as trust_mod
from connectonion.core.exceptions import LLMAuthenticationError
from connectonion.useful_plugins import eval as eval_plugin


def test_handle_ai_calls_start_server(monkeypatch):
    called = {}
    created = {}

    def fake_create_agent(**kwargs):
        agent = object()
        created.update(kwargs)
        created["agent"] = agent
        return agent

    def fake_start_server(agent, **kwargs):
        called.update(kwargs)
        called["agent"] = agent

    monkeypatch.setattr("connectonion.cli.co_ai.agent.create_agent", fake_create_agent)
    monkeypatch.setattr("connectonion.cli.co_ai.main.start_server", fake_start_server)

    ai_mod.handle_ai(
        port=1111,
        model="m",
        max_iterations=3,
        full_access=True,
        full_access_turns=7,
        evaluate=True,
    )

    assert called["port"] == 1111
    assert called["model"] == "m"
    assert called["max_iterations"] == 3
    assert called["full_access"] is True
    assert called["full_access_turns"] == 7
    assert called["invite_code"] is None
    assert callable(called["agent_factory"])
    assert called["agent"] is created["agent"]
    assert created["model"] == "m"
    assert created["max_iterations"] == 3
    assert created["co_dir"] == Path.home() / ".co"
    assert created["full_access_turns"] is None
    assert created["extra_plugins"] == ()


@pytest.mark.parametrize("in_project", [True, False])
def test_co_ai_records_its_runs_in_the_project_it_ran_in(tmp_path, monkeypatch, in_project):
    # 1.8.8b9: `co ai "..."` inside a project wrote its eval to ~/.co/evals/,
    # while Agent() and python agent.py there wrote to .co/evals/. The
    # configuration stays global (co_dir); the record of the run follows cwd.
    created = {}
    monkeypatch.setattr("connectonion.cli.co_ai.agent.create_agent",
                        lambda **kwargs: created.update(kwargs) or object())
    monkeypatch.delenv("CONNECTONION_LOG", raising=False)
    project = tmp_path / "proj"
    (project / "src").mkdir(parents=True)
    if in_project:
        (project / ".co").mkdir()
    monkeypatch.chdir(project / "src")

    ai_mod._create_agent("m", 3, False, None)

    assert created["co_dir"] == Path.home() / ".co"
    if in_project:
        assert Path(created["state_dir"]).resolve() == (project / ".co").resolve()
    else:
        assert created["state_dir"] is None


def test_handle_ai_passes_invocation_invite_to_web_server(monkeypatch):
    called = {}

    monkeypatch.setattr(ai_mod, "_create_agent", lambda *_args, **_kwargs: object())
    monkeypatch.setattr(
        "connectonion.cli.co_ai.main.start_server",
        lambda _agent, **kwargs: called.update(kwargs),
    )

    ai_mod.handle_ai(invite_code="  RUN-ONLY-123  ")

    assert called["invite_code"] == "RUN-ONLY-123"


def test_handle_ai_reads_invocation_invite_file(tmp_path, monkeypatch):
    called = {}
    secret_file = tmp_path / "invite"
    secret_file.write_text("FILE-ONLY-456\n", encoding="utf-8")

    monkeypatch.setattr(ai_mod, "_create_agent", lambda *_args, **_kwargs: object())
    monkeypatch.setattr(
        "connectonion.cli.co_ai.main.start_server",
        lambda _agent, **kwargs: called.update(kwargs),
    )

    ai_mod.handle_ai(invite_code_file=secret_file)

    assert called["invite_code"] == "FILE-ONLY-456"


def test_handle_ai_rejects_empty_invitation_file(tmp_path):
    secret_file = tmp_path / "invite"
    secret_file.write_text("\n", encoding="utf-8")

    with pytest.raises(typer.Exit) as caught:
        ai_mod.handle_ai(invite_code_file=secret_file)

    assert caught.value.exit_code == 2


@pytest.mark.parametrize(
    "kwargs",
    [
        {"invite_code": ""},
        {"invite_code": "line-one\nline-two"},
        {"invite_code": "one", "invite_code_file": Path("two")},
        {"prompt": "task", "invite_code": "one"},
    ],
)
def test_handle_ai_rejects_invalid_invite_option_combinations(kwargs):
    with pytest.raises(typer.Exit) as caught:
        ai_mod.handle_ai(**kwargs)

    assert caught.value.exit_code == 2


def test_handle_ai_enables_eval_only_when_requested(monkeypatch, capsys):
    created = {}

    class FakeAgent:
        def input(self, prompt):
            self.current_session = {
                "trace": [{"type": "turn_result", "reason": "natural"}]
            }
            return "done"

    def fake_create_agent(**kwargs):
        created.update(kwargs)
        return FakeAgent()

    monkeypatch.setattr(
        "connectonion.cli.co_ai.agent.create_agent",
        fake_create_agent,
    )

    ai_mod.handle_ai(prompt="task", evaluate=True)

    assert created["extra_plugins"] == (eval_plugin,)
    assert capsys.readouterr().out.endswith("done\n")


def test_handle_ai_one_shot_keeps_plain_mode_unchanged(monkeypatch, capsys):
    created = {}

    class FakeAgent:
        def input(self, prompt):
            created["prompt"] = prompt
            self.current_session = {
                "trace": [{"type": "turn_result", "reason": "natural"}]
            }
            return "done"

    def fake_create_agent(**kwargs):
        created.update(kwargs)
        return FakeAgent()

    monkeypatch.setattr(
        "connectonion.cli.co_ai.agent.create_agent",
        fake_create_agent,
    )

    ai_mod.handle_ai(prompt="task", full_access=False, full_access_turns=9)

    assert created["prompt"] == "task"
    assert created["full_access_turns"] is None
    assert capsys.readouterr().out.endswith("done\n")


def test_plain_one_shot_exits_nonzero_when_iterations_are_exhausted(
    monkeypatch, capsys
):
    class IncompleteAgent:
        def input(self, prompt):
            self.current_session = {
                "trace": [
                    {"type": "turn_result", "reason": "max_iterations"}
                ]
            }
            return "Task incomplete: Maximum iterations (1) reached."

    monkeypatch.setattr(
        "connectonion.cli.co_ai.agent.create_agent",
        lambda **_: IncompleteAgent(),
    )

    with pytest.raises(typer.Exit) as caught:
        ai_mod.handle_ai(prompt="task", max_iterations=1)

    assert caught.value.exit_code == 1
    assert "Task incomplete" in capsys.readouterr().out


def test_isolated_agent_keeps_global_config_and_redirects_only_state(
    tmp_path,
    monkeypatch,
):
    created = {}

    def fake_create_agent(**kwargs):
        created.update(kwargs)
        return object()

    monkeypatch.setattr(
        "connectonion.cli.co_ai.agent.create_agent",
        fake_create_agent,
    )

    state_dir = tmp_path / "state"
    ai_mod._create_agent(
        "test",
        2,
        False,
        2,
        resumable=True,
        state_dir=state_dir,
    )

    assert created["co_dir"] == Path.home() / ".co"
    assert created["state_dir"] == state_dir


def test_handle_ai_reports_a_provider_failure_without_a_traceback(monkeypatch, capsys):
    class FakeAgent:
        def input(self, prompt):
            raise LLMAuthenticationError(
                RuntimeError("raw upstream implementation detail"),
                model="co/claude-sonnet-4",
            )

    monkeypatch.setattr(
        "connectonion.cli.co_ai.agent.create_agent", lambda **kwargs: FakeAgent()
    )

    with pytest.raises(typer.Exit) as caught:
        ai_mod.handle_ai(prompt="task")

    output = capsys.readouterr().out
    assert caught.value.exit_code == 1
    assert "Model request failed" in output
    # A 401 that oo-api did not label as upstream is the caller's own key (#1728).
    assert "Your OpenOnion API key was rejected" in output
    assert "raw upstream implementation detail" not in output


def test_handle_ai_does_not_hide_programmer_errors(monkeypatch):
    class FakeAgent:
        def input(self, prompt):
            raise TypeError("our bug")

    monkeypatch.setattr(
        "connectonion.cli.co_ai.agent.create_agent", lambda **kwargs: FakeAgent()
    )

    with pytest.raises(TypeError, match="our bug"):
        ai_mod.handle_ai(prompt="task")


ADDR = "0x" + "ab" * 32


def test_trust_commands_list_and_actions(tmp_path, monkeypatch):
    # Point CO_DIR at temp path and create lists
    co = tmp_path / ".co"
    co.mkdir()
    monkeypatch.chdir(tmp_path)
    (co / "contacts.txt").write_text("c1\n", encoding="utf-8")
    (co / "whitelist.txt").write_text("w1\n", encoding="utf-8")
    (co / "blocklist.txt").write_text("b1\n", encoding="utf-8")

    monkeypatch.setattr(trust_mod, "load_admins", lambda co_dir=None: ["a1"])
    monkeypatch.setattr(trust_mod, "get_self_address", lambda co_dir=None: "a1")

    # Smoke test list
    trust_mod.handle_trust_list()

    monkeypatch.setattr(trust_mod, "get_level", lambda addr, co_dir=None: "contact")
    trust_mod.handle_trust_level(ADDR)

    # The handlers say who made the change (`by`), and a removal's own sentence decides whether the
    # command succeeded (#3563), so the stand-ins answer the way the real functions do when a line left.
    monkeypatch.setattr(trust_mod, "promote_to_contact", lambda addr, co_dir=None, by=None: "ok")
    monkeypatch.setattr(trust_mod, "promote_to_whitelist", lambda addr, co_dir=None, by=None: "ok")
    monkeypatch.setattr(trust_mod, "demote_to_stranger", lambda addr, co_dir=None, by=None: f"{addr} demoted to stranger.")
    monkeypatch.setattr(trust_mod, "block", lambda addr, reason="", co_dir=None, by=None: "ok")
    monkeypatch.setattr(trust_mod, "unblock", lambda addr, co_dir=None, by=None: f"{addr} unblocked.")
    monkeypatch.setattr(trust_mod, "add_admin", lambda addr, co_dir=None, by=None: "ok")
    monkeypatch.setattr(trust_mod, "remove_admin", lambda addr, co_dir=None, by=None: f"{addr} removed from admins.")

    trust_mod.handle_trust_add(ADDR)
    trust_mod.handle_trust_add(ADDR, whitelist=True)
    trust_mod.handle_trust_remove(ADDR)
    trust_mod.handle_trust_block(ADDR, reason="r")
    trust_mod.handle_trust_unblock(ADDR)
    trust_mod.handle_admin_add(ADDR)
    trust_mod.handle_admin_remove(ADDR)
