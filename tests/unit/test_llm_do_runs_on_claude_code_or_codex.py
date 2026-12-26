"""llm_do and `co audit --review` can run on the Claude Code or Codex signed in here.

Each test puts a fake `claude` or `codex` on PATH, so what is checked is the
real command line, stdin, directory and environment the tool would receive. The
fakes answer in the shapes the tools document; the signed-out replies are the
ones Claude Code 2.1.358 and codex-cli 0.180.0 printed.
"""
import json
import os
import sys

import pytest
from pydantic import BaseModel, ValidationError
from typer.testing import CliRunner

from connectonion import llm_do
from connectonion.core.llm import create_llm
from connectonion.core.local_agent_llm import LocalAgentError

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the fakes are scripts with a shebang")


class Verdict(BaseModel):
    clear: bool
    suggestion: str


FAKE = """#!{python}
import json, os, sys
argv = sys.argv[1:]
json.dump({{"argv": argv, "stdin": sys.stdin.read(), "files": os.listdir("."),
           "key": os.environ.get("ANTHROPIC_API_KEY"),
           "schema": json.load(open(argv[argv.index("--output-schema") + 1])) if "--output-schema" in argv else None}},
          open({record!r}, "w"))
out, err, code, last = {reply!r}
if last is not None:
    open(argv[argv.index("--output-last-message") + 1], "w").write(last)
print(out); print(err, file=sys.stderr); sys.exit(code)
"""


@pytest.fixture
def tool(tmp_path, monkeypatch):
    """tool(name, stdout, ...) puts the fake on PATH and returns a reader of what it was given."""
    bin_dir, record = tmp_path / "bin", tmp_path / "record.json"
    bin_dir.mkdir()
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("CLAUDE_CODE_CMD", raising=False)

    def install(name, out="", err="", code=0, last=None):
        path = bin_dir / name
        path.write_text(FAKE.format(python=sys.executable, record=str(record), reply=(out, err, code, last)))
        path.chmod(0o755)
        return lambda: json.loads(record.read_text())
    return install


def claude_reply(**fields):
    return json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "",
                       "total_cost_usd": 0.01, "usage": {"input_tokens": 10, "output_tokens": 4}, **fields})


def after(argv, flag):
    return argv[argv.index(flag) + 1]


def test_claude_code_answers_text_on_its_own_sign_in(tool, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-be-spent")
    given = tool("claude", claude_reply(result="four"))

    assert llm_do("What is 2+2?", system_prompt="Be brief.", model="claude-code") == "four"

    argv = given()["argv"]
    assert argv[0] == "-p" and after(argv, "--tools") == "" and "--safe-mode" in argv
    assert after(argv, "--system-prompt") == "Be brief."
    assert "--model" not in argv
    assert given()["stdin"] == "What is 2+2?"
    assert given()["files"] == []
    assert given()["key"] is None


def test_claude_code_returns_the_asked_shape_and_its_usage(tool):
    given = tool("claude", claude_reply(structured_output={"clear": True, "suggestion": ""},
                                        usage={"input_tokens": 10, "output_tokens": 4,
                                               "cache_read_input_tokens": 90}))
    llm = create_llm("claude-code/opus")

    assert llm_do("Clear?", output=Verdict, llm=llm) == Verdict(clear=True, suggestion="")
    assert after(given()["argv"], "--model") == "opus"
    assert json.loads(after(given()["argv"], "--json-schema"))["required"] == ["clear", "suggestion"]
    assert (llm.last_structured_usage.input_tokens, llm.last_structured_usage.cached_tokens) == (100, 90)
    assert llm.last_structured_usage.cost == 0.01


def test_a_verbose_claude_code_prints_a_list_and_still_answers(tool):
    """`"verbose": true` in ~/.claude/settings.json: every real answer on the owner's Mac failed on this."""
    events = [{"type": "system", "subtype": "init"}, {"type": "assistant", "message": {}}]
    tool("claude", json.dumps([*events, json.loads(claude_reply(result="four"))]))
    assert llm_do("What is 2+2?", model="claude-code") == "four"

    tool("claude", json.dumps(events), err="stopped early")
    with pytest.raises(LocalAgentError, match="stopped early"):
        llm_do("What is 2+2?", model="claude-code")


def test_codex_answers_text_and_the_asked_shape(tool):
    given = tool("codex", last="four\n")
    assert llm_do("What is 2+2?", system_prompt="Be brief.", model="codex") == "four"
    assert given()["stdin"] == "Be brief.\n\nWhat is 2+2?"
    assert given()["argv"][0] == "exec" and given()["argv"][-1] == "-"
    assert after(given()["argv"], "--sandbox") == "read-only" and "--ephemeral" in given()["argv"]

    given = tool("codex", last='{"clear": false, "suggestion": "Say what it sends."}')
    assert llm_do("Clear?", output=Verdict, model="codex/some-model").suggestion == "Say what it sends."
    assert after(given()["argv"], "--model") == "some-model"
    # Codex refuses a schema that leaves room for other fields.
    assert given()["schema"]["additionalProperties"] is False


@pytest.mark.parametrize("name, reply, fix", [
    ("claude-code", dict(out=claude_reply(is_error=True, result="Authentication error"), code=0), "claude auth login"),
    ("codex", dict(err="Error: Not logged in. Run `codex login` or set CODEX_API_KEY.", code=1, last=""), "codex login"),
])
def test_a_signed_out_tool_says_so_and_how_to_sign_in(tool, name, reply, fix):
    tool(name.partition("-")[0], **reply)
    with pytest.raises(LocalAgentError, match=fix) as failure:
        llm_do("Hello", model=name)
    assert "Authentication error" in str(failure.value) or "Not logged in" in str(failure.value)


def test_a_missing_tool_names_its_install_command(tool, monkeypatch):
    monkeypatch.setattr("connectonion.codex_cli.BUNDLED_CODEX", ())
    with pytest.raises(LocalAgentError, match="npm install -g @anthropic-ai/claude-code"):
        llm_do("Hello", model="claude-code")
    with pytest.raises(LocalAgentError, match="Codex is not installed"):
        llm_do("Hello", model="codex")


def test_an_answer_out_of_shape_is_never_a_verdict(tool):
    tool("claude", claude_reply(result="I would rather not."))
    with pytest.raises(LocalAgentError, match="I would rather not"):
        llm_do("Clear?", output=Verdict, model="claude-code")
    tool("codex", last="Looks fine to me")
    with pytest.raises(LocalAgentError, match="Looks fine to me"):
        llm_do("Clear?", output=Verdict, model="codex")
    tool("codex", last='{"clear": "perhaps", "suggestion": ""}')
    with pytest.raises(ValidationError):
        llm_do("Clear?", output=Verdict, model="codex")


def test_what_it_cannot_do_is_refused_before_anything_runs():
    with pytest.raises(ValueError, match="no api_key"):
        create_llm("codex", api_key="sk-x")
    with pytest.raises(ValueError, match="takes no temperature"):
        llm_do("Hello", model="claude-code", temperature=0)
    with pytest.raises(ValueError, match="cannot run an Agent"):
        create_llm("codex").complete([{"role": "user", "content": "Hi"}], tools=[{"name": "search"}])
    with pytest.raises(ValueError, match="not a conversation"):
        create_llm("codex").complete([{"role": "user", "content": "Hi"}, {"role": "assistant", "content": "Hello"}])


@pytest.fixture
def one_page(monkeypatch):
    from connectonion.cli import audit
    page = audit.Page(text="Usage: co x\n\nPrints x.", code=0) if hasattr(audit, "Page") else None
    monkeypatch.setattr(audit, "audit", lambda target: ([], {"co x": page}))


def run_audit(*options):
    from connectonion.cli.main import app
    return CliRunner().invoke(app, ["audit", "co", "x", "--review", *options])


def test_co_audit_reviews_on_the_named_tool(tool, one_page):
    good = {"clear": True, "effects_match": True, "example_realistic": True, "simple": True,
            "short_reference": True, "suggestion": ""}
    given = tool("claude", claude_reply(structured_output=good))
    result = run_audit("--model", "claude-code")
    assert result.exit_code == 0, result.output
    assert "fit for an agent harness" in result.output
    assert "Prints x." in given()["stdin"]


def test_co_audit_without_a_verdict_is_not_a_pass(tool, one_page):
    tool("codex", err="Error: Not logged in.", code=1, last="")
    result = run_audit("--model", "codex")
    assert result.exit_code == 1
    assert "no verdict" in result.output and "codex login" in result.output
    assert "fit for an agent harness" not in result.output


def test_no_workflow_that_runs_by_itself_asks_a_model_for_a_review():
    from pathlib import Path
    workflows = Path(__file__).resolve().parents[2] / ".github/workflows"
    assert [p.name for p in workflows.glob("*.yml") if "--review" in p.read_text(encoding="utf-8")] == []
