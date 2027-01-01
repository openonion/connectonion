"""An llm_do that names no model asks the Codex or Claude Code that is running the code.

Fake `codex` and `claude` programs on PATH stand in for the tools. They answer
the sign-in question and one prompt, and log every start, so a test can also
say that nothing was started.
"""
import importlib
import json
import os
import sys

import pytest
from pydantic import BaseModel

from connectonion import Agent, llm_do
from connectonion.calling_agent import calling_agent
from connectonion.core.llm import LLM, LLMResponse
from connectonion.core.local_agent_llm import LocalAgentError
from connectonion.core.usage import DEFAULT_MODEL, TokenUsage
from connectonion.handoff import opener

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the fakes are scripts with a shebang")
llm_do_module = importlib.import_module("connectonion.llm_do")
RUNNING = {"codex": "CODEX_THREAD_ID", "claude": "CLAUDE_CODE_SESSION_ID"}


class Verdict(BaseModel):
    clear: bool


FAKE = """#!{python}
import json, os, sys
argv = sys.argv[1:]
with open({log!r}, "a") as log:
    log.write(json.dumps({{"tool": {name!r}, "argv": argv, "nested": os.environ.get("CLAUDECODE"),
                           "answering": os.environ.get("CO_LLM_DO_ANSWERING")}}) + "\\n")
if argv[1:2] == ["status"]:
    print(json.dumps({{"loggedIn": {signed_in!r}}}))
    sys.exit(0 if {signed_in!r} else 1)
sys.stdin.read()
if {fails!r}:
    sys.exit("usage limit reached")
shaped = "--json-schema" in argv or "--output-schema" in argv
if {name!r} == "codex":
    open(argv[argv.index("--output-last-message") + 1], "w").write('{{"clear": true}}' if shaped else "from codex")
else:
    print(json.dumps({{"is_error": False, "result": "from claude", "structured_output": {{"clear": True}}}}))
"""


@pytest.fixture
def run_by(tmp_path, monkeypatch):
    """run_by("codex") makes this process look started by Codex; returns a reader of the prompts tools answered."""
    log = tmp_path / "log"
    log.write_text("")
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("CLAUDE_CODE_CMD", raising=False)
    monkeypatch.setattr("connectonion.codex_cli.BUNDLED_CODEX", ())

    def start(name, installed=True, signed_in=True, fails=False):
        monkeypatch.setenv(RUNNING[name], "a-session")
        if installed:
            path = tmp_path / name
            path.write_text(FAKE.format(python=sys.executable, log=str(log), name=name, signed_in=signed_in, fails=fails))
            path.chmod(0o755)
        return lambda: [call for call in map(json.loads, log.read_text().splitlines()) if call["argv"][1:2] != ["status"]]
    return start


class ManagedLLM(LLM):
    def __init__(self, model):
        self.model = model

    def complete(self, messages, tools=None, **kwargs):
        return LLMResponse(f"from {self.model}", [], None, TokenUsage())

    def structured_complete(self, messages, output_schema, **kwargs):
        raise NotImplementedError


@pytest.fixture
def managed(monkeypatch):
    """Any model that is not a coding agent answers with its own name, and no network."""
    real = llm_do_module.create_llm
    monkeypatch.setattr(llm_do_module, "create_llm", lambda model, **kwargs: (
        real(model, **kwargs) if model in ("codex", "claude-code") else ManagedLLM(model)))


@pytest.mark.parametrize("name", ["codex", "claude"])
def test_the_agent_running_the_code_answers_text_and_the_asked_shape(run_by, name):
    answered = run_by(name)
    assert llm_do("Hello") == f"from {name}"
    assert llm_do("Clear?", output=Verdict) == Verdict(clear=True)
    assert [call["tool"] for call in answered()] == [name, name]


def test_a_named_model_wins_over_the_agent_running_the_code(run_by, managed):
    answered = run_by("claude")
    run_by("codex")
    assert llm_do("Hello", model="claude-code") == "from claude"
    assert llm_do("Hello", model="gemini-3.6-flash") == "from gemini-3.6-flash"
    assert [call["tool"] for call in answered()] == ["claude"]


def test_outside_a_coding_agent_nothing_is_started(run_by, managed, monkeypatch):
    answered = run_by("codex")
    monkeypatch.delenv("CODEX_THREAD_ID")
    assert llm_do("Hello") == f"from {DEFAULT_MODEL}"
    assert answered() == []


@pytest.mark.parametrize("cannot", [{"installed": False}, {"signed_in": False}])
@pytest.mark.parametrize("name", ["codex", "claude"])
def test_an_agent_with_no_signed_in_command_leaves_the_default(run_by, managed, name, cannot):
    answered = run_by(name, **cannot)
    assert llm_do("Hello") == f"from {DEFAULT_MODEL}"
    assert answered() == []


@pytest.mark.parametrize("option", [{"temperature": 0.9}, {"max_tokens": 100}, {"api_key": "a-key"}])
def test_an_option_the_agent_does_not_take_leaves_the_default(run_by, managed, option):
    answered = run_by("codex")
    assert llm_do("Hello", **option) == f"from {DEFAULT_MODEL}"
    assert answered() == []


def test_a_tool_of_a_connectonion_agent_does_not_start_one(run_by, managed, own_project):
    """A Host started from a Claude Code shell keeps that shell's variables while it serves other people."""
    answered, said = run_by("claude"), []

    class OneToolCall(ManagedLLM):
        def complete(self, messages, tools=None, **kwargs):
            from connectonion.core.llm import ToolCall
            calls = [] if said else [ToolCall("look_up", {}, "c1")]
            return LLMResponse("done", calls, None, TokenUsage())

    def look_up() -> str:
        """Ask a side question."""
        said.append(llm_do("Hello"))
        return said[0]

    Agent("host", llm=OneToolCall("main"), tools=[look_up], log=False, quiet=True).input("Go")
    assert said == [f"from {DEFAULT_MODEL}"]
    assert answered() == []


@pytest.mark.parametrize("name", ["codex", "claude"])
def test_a_failed_answer_is_an_error_and_not_a_paid_call_elsewhere(run_by, managed, name):
    run_by(name, fails=True)
    with pytest.raises(LocalAgentError, match="usage limit reached") as failure:
        llm_do("Hello")
    assert f'model="{DEFAULT_MODEL}"' in str(failure.value)


@pytest.mark.parametrize("name", ["codex", "claude"])
def test_an_answer_cannot_ask_the_next_question(run_by, monkeypatch, name):
    monkeypatch.setenv("CLAUDECODE", "1")
    answered = run_by(name)
    llm_do("Hello")
    assert (answered()[0]["answering"], answered()[0]["nested"]) == ("1", None)

    monkeypatch.setenv("CO_LLM_DO_ANSWERING", "1")  # what code run by that answer would see
    with pytest.raises(LocalAgentError, match="inside an answer to llm_do"):
        llm_do("Hello")
    assert len(answered()) == 1


def test_codex_sandbox_says_to_run_outside_it(run_by, monkeypatch):
    answered = run_by("codex")
    monkeypatch.setenv("CODEX_SANDBOX_NETWORK_DISABLED", "1")
    with pytest.raises(LocalAgentError, match="outside the sandbox"):
        llm_do("Hello")
    assert answered() == []


def test_co_eval_is_judged_by_the_same_model_whoever_runs_it(run_by, monkeypatch):
    from connectonion.cli.commands import eval_commands
    run_by("claude")
    asked = {}
    monkeypatch.setattr("connectonion.llm_do", lambda prompt, **kwargs: asked.update(kwargs))
    eval_commands._judge_with_llm("four", "4", "2+2")
    assert asked["model"] == DEFAULT_MODEL


@pytest.mark.parametrize("parents, nearest", [
    (["zsh", "claude", "zsh", "codex", "launchd"], "claude-code"),
    (["zsh", "2.1.358", "zsh", "codex"], "claude-code"),  # how a native Claude Code can appear; CLAUDE_PID says which
    (["bash", "codex", "node", "zsh", "claude"], "codex"),
    (["zsh", "launchd"], "codex"),
])
def test_one_opened_from_the_other_is_told_apart_by_the_closer_process(run_by, monkeypatch, parents, nearest):
    """On a real Mac, a Claude Code started from Codex carried both variables and was taken for Codex."""
    import psutil
    from types import SimpleNamespace
    run_by("codex")
    run_by("claude")
    chain = [SimpleNamespace(pid=100 + n, name=lambda name=name: name) for n, name in enumerate(parents)]
    monkeypatch.setenv("CLAUDE_PID", next((str(p.pid) for p in chain if p.name() in ("claude", "2.1.358")), "1"))
    monkeypatch.setattr(psutil, "Process", lambda: SimpleNamespace(parents=lambda: chain))
    assert calling_agent() == nearest


def test_handoff_and_llm_do_see_the_same_agent(run_by, monkeypatch):
    assert (calling_agent(), opener.inside()) == (None, None)
    run_by("claude")
    assert (calling_agent(), opener.inside()) == ("claude-code", "claude")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")
    run_by("codex")
    assert (calling_agent(), opener.inside()) == ("codex", "codex")
