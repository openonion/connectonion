"""
Purpose: Answer one llm_do question with the Claude Code or Codex already signed in on this machine
LLM-Note:
  Dependencies: imports from [subprocess, tempfile, .llm, .usage, ..codex_cli, ..environment] | imported by [llm.py create_llm, on the names claude-code and codex] | tested by [tests/unit/test_llm_do_runs_on_claude_code_or_codex.py]
  Data flow: [system, user] messages → `claude -p` or `codex exec`, prompt on stdin, in an empty directory → its text, or JSON checked against the caller's Pydantic model
  State/Effects: starts one subprocess per question | stores nothing: no key, no session, and the empty directory is removed
  Integration: exposes ClaudeCodeLLM, CodexLLM | llm_do(model="claude-code"), llm_do(model="codex/<model>"), co audit --review --model codex
  Performance: one process start per question, on top of the answer itself
  Errors: LocalAgentError names the tool and the fix when it is missing, signed out, slow or answers nothing
"""
import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Type

from pydantic import BaseModel

from .exceptions import LLMProviderError
from .llm import LLM, LLMResponse
from .usage import DEFAULT_MODEL, TokenUsage

TIMEOUT_SECONDS = 600
ANSWERING = "CO_LLM_DO_ANSWERING"  # set for the tool while it answers


class LocalAgentError(LLMProviderError):
    """Claude Code or Codex did not answer; the message says why and what to run."""


def _schema(output: Type[BaseModel]) -> dict:
    # The strict form (every field required, nothing extra) is what Codex accepts.
    import openai
    return openai.pydantic_function_tool(output)["function"]["parameters"]


class LocalAgentLLM(LLM):
    """One question to a coding agent's own non-interactive command.

    It answers; it does not act. It starts in an empty directory, so nothing it
    says depends on the folder the caller happened to be in.
    """
    prefix = title = install = sign_in = ""

    def __init__(self, model: str, api_key: Optional[str] = None):
        if api_key is not None:
            raise ValueError(f"{self.prefix} uses {self.title}'s own sign-in and takes no api_key")
        self.model = model
        self.chosen = model.partition("/")[2]  # "" leaves the choice to the tool

    def _ask(self, system: str, question: str, schema: Optional[dict]):
        """(text or parsed JSON, usage) from one run of the tool."""
        raise NotImplementedError

    def _question(self, messages: List[Dict], tools, options: dict):
        if tools:
            raise ValueError(f"{self.prefix} answers one llm_do question; it cannot run an Agent with tools")
        if options:
            raise ValueError(f"{self.prefix} takes no {', '.join(sorted(options))}")
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        asked = [m for m in messages if m["role"] != "system"]
        if len(asked) != 1 or asked[0]["role"] != "user" or not isinstance(asked[0]["content"], str):
            raise ValueError(f"{self.prefix} answers one text question, not a conversation")
        return system, asked[0]["content"]

    def _run(self, command: List[str], question: str, cwd: str, env: dict) -> subprocess.CompletedProcess:
        if os.environ.get(ANSWERING):
            raise LocalAgentError(f"This code runs inside an answer to llm_do, so it cannot ask {self.title} another question")
        if os.environ.get("CODEX_SANDBOX") or os.environ.get("CODEX_SANDBOX_NETWORK_DISABLED"):
            raise LocalAgentError(f"{self.title} cannot connect from inside Codex's sandbox. Next: run this same "
                                  "command again outside the sandbox (with escalated permissions)")
        env = {**env, ANSWERING: "1"}
        env.pop("CLAUDECODE", None)  # older Claude Code versions refuse to start inside another one
        try:
            return subprocess.run(command, input=question, cwd=cwd, env=env, capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired as error:
            raise LocalAgentError(f"{self.title} did not answer within {TIMEOUT_SECONDS} seconds") from error

    def _missing(self) -> LocalAgentError:
        return LocalAgentError(f"{self.title} is not installed. Next: {self.install}")

    def _failed(self, detail: str) -> LocalAgentError:
        said = " ".join(detail.split())[-400:] or "no message"
        return LocalAgentError(f"{self.title} did not answer: {said}\n"
                               f"If it is signed out, sign in with: {self.sign_in}\n"
                               f'To ask another model, name it: model="{DEFAULT_MODEL}"')

    def complete(self, messages, tools=None, **kwargs) -> LLMResponse:
        text, usage = self._ask(*self._question(messages, tools, kwargs), None)
        return LLMResponse(content=text, tool_calls=[], raw_response=text, usage=usage)

    def structured_complete(self, messages, output_schema, **kwargs) -> BaseModel:
        answer, usage = self._ask(*self._question(messages, None, kwargs), _schema(output_schema))
        self.last_structured_usage = usage
        return output_schema.model_validate(answer)


class ClaudeCodeLLM(LocalAgentLLM):
    """`claude -p`, with no tools and none of the person's CLAUDE.md, hooks or MCP servers."""
    prefix, title = "claude-code", "Claude Code"
    install, sign_in = "npm install -g @anthropic-ai/claude-code", "claude auth login"

    def _ask(self, system, question, schema):
        from ..environment import subprocess_environment
        from ..useful_tools.claude_code import _base_command, printed_result
        claude = _base_command()
        if not claude:
            raise self._missing()
        command = [*claude, "-p", "--output-format", "json", "--tools", "", "--safe-mode",
                   "--strict-mcp-config", "--no-session-persistence"]
        if system:
            command += ["--system-prompt", system]
        if self.chosen:
            command += ["--model", self.chosen]
        if schema:
            command += ["--json-schema", json.dumps(schema)]
        environment = subprocess_environment()
        # Claude Code prefers this key to its own sign-in, and co loads one from
        # keys.env: naming claude-code must not turn into API spend.
        environment.pop("ANTHROPIC_API_KEY", None)
        with tempfile.TemporaryDirectory(prefix="co-ask-") as empty:
            done = self._run(command, question, empty, environment)
        try:
            reply = printed_result(done.stdout)
        except ValueError:
            raise self._failed(done.stderr or done.stdout) from None
        # A signed-out run still says subtype "success"; is_error is the field to trust.
        if done.returncode or reply.get("is_error"):
            raise self._failed(str(reply.get("result") or done.stderr))
        if schema and "structured_output" not in reply:
            raise self._failed(f"no JSON in the asked shape; it said: {reply.get('result', '')}")
        spent = reply.get("usage") or {}
        cached, written = spent.get("cache_read_input_tokens", 0), spent.get("cache_creation_input_tokens", 0)
        usage = TokenUsage(input_tokens=spent.get("input_tokens", 0) + cached + written,
                           output_tokens=spent.get("output_tokens", 0), cached_tokens=cached,
                           cache_write_tokens=written, cost=reply.get("total_cost_usd") or 0.0)
        return reply["structured_output"] if schema else reply["result"], usage


class CodexLLM(LocalAgentLLM):
    """`codex exec`, read-only and leaving no session behind."""
    prefix, title = "codex", "Codex"
    sign_in = "codex login"

    def __init__(self, model: str, api_key: Optional[str] = None):
        super().__init__(model, api_key)
        from ..codex_cli import INSTALL_COMMAND
        self.install = INSTALL_COMMAND

    def _ask(self, system, question, schema):
        from ..codex_cli import resolve_codex
        from ..environment import subprocess_environment
        codex = resolve_codex()
        if not codex:
            raise self._missing()
        with tempfile.TemporaryDirectory(prefix="co-ask-") as folder:
            answer, shape = Path(folder, "answer.txt"), Path(folder, "schema.json")
            command = [codex, "exec", "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only",
                       "--color", "never", "--output-last-message", str(answer)]
            if self.chosen:
                command += ["--model", self.chosen]
            if schema:
                shape.write_text(json.dumps(schema), encoding="utf-8")
                command += ["--output-schema", str(shape)]
            # exec has no system prompt flag, so the instructions open the question.
            prompt = f"{system}\n\n{question}" if system else question
            done = self._run([*command, "-"], prompt, folder, subprocess_environment())
            text = answer.read_text(encoding="utf-8").strip() if answer.is_file() else ""
        if done.returncode or not text:
            raise self._failed(done.stderr or done.stdout)
        if not schema:
            return text, None  # exec prints no price, so nothing is claimed about one
        try:
            return json.loads(text), None
        except ValueError:
            raise self._failed(f"no JSON in the asked shape; it said: {text}") from None
