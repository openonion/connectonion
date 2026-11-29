"""A provider's prompt cache holds only while each request extends the last (#1322).

co/gemini runs lost the whole cache mid-session (114k new · 0 cached) after
screenshot results. The image formatter located the tool message by id from
the start of history; a provider that reuses one call id every turn made that an
old message, so the screenshot rewrote it and inserted an image there. Every
request after it differed from the cached prefix near its start.
"""
import base64
import copy
import json
from importlib import import_module

from connectonion import Agent
from connectonion.core.llm import LLM, LLMResponse, OpenOnionLLM, ToolCall
from connectonion.core.usage import TokenUsage
from connectonion.useful_plugins import image_result_formatter

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8"
    "z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


class ReusedIdLLM(LLM):
    """Calls `run` once per step, always with the same call id, then stops."""

    def __init__(self, commands):
        self.model = "fake"
        self.commands = commands
        self.requests = []

    def complete(self, messages, tools=None, **kwargs):
        self.requests.append((copy.deepcopy(messages), copy.deepcopy(tools)))
        step = len(self.requests) - 1
        if step < len(self.commands):
            call = ToolCall(name="run", arguments={"command": self.commands[step]}, id="call_0")
            return LLMResponse(content=None, tool_calls=[call], raw_response=None, usage=TokenUsage())
        return LLMResponse(content="done", tool_calls=[], raw_response=None, usage=TokenUsage())

    def structured_complete(self, messages, output_schema, **kwargs):
        raise NotImplementedError


def test_each_request_extends_the_previous_one_unchanged(tmp_path, monkeypatch):
    fmt = import_module("connectonion.useful_plugins.image_result_formatter")
    monkeypatch.setattr(fmt, "_upload_to_oo_api", lambda *a, **k: "https://example.com/i.png")
    shot = tmp_path / "shot.png"
    shot.write_bytes(PNG)

    def run(command: str) -> str:
        """Run a command."""
        return f"Screenshot saved to: {shot}" if command == "screenshot" else f"ran {command}"

    commands = ["ls", "pwd", "screenshot", "ls", "screenshot", "pwd", "screenshot"]
    llm = ReusedIdLLM(commands)
    agent = Agent("cache", llm=llm, tools=[run], plugins=[image_result_formatter],
                  log=False, quiet=True, co_dir=tmp_path / ".co")
    agent.input("go", max_iterations=len(commands) + 1)

    assert len(llm.requests) == len(commands) + 1
    for number, ((before, tools_before), (after, tools_after)) in enumerate(
            zip(llm.requests, llm.requests[1:]), start=2):
        assert json.dumps(tools_after) == json.dumps(tools_before), f"tool schemas changed at request {number}"
        assert after[:len(before)] == before, f"request {number} rewrote the prefix request {number - 1} sent"
    # And each screenshot still reached the model, right after its own result.
    final = llm.requests[-1][0]
    images = [i for i, m in enumerate(final) if isinstance(m.get("content"), list)]
    assert len(images) == commands.count("screenshot")
    assert all(final[i - 1]["content"] == "Tool returned an image (provided below)" for i in images)


def test_managed_model_without_call_id_gets_a_unique_one(monkeypatch):
    """No id from the managed endpoint must not leave every tool message sharing None."""
    from types import SimpleNamespace as NS

    llm = OpenOnionLLM.__new__(OpenOnionLLM)
    llm.model, llm.base_url = "gemini-3.7-flash", "http://local/v1"
    call = NS(id=None, function=NS(name="run", arguments="{}"))
    reply = NS(choices=[NS(message=NS(content=None, tool_calls=[call, call]), finish_reason="tool_calls")],
               usage=None)
    llm.client = NS(chat=NS(completions=NS(create=lambda **kw: reply)))
    ids = [tc.id for tc in llm.complete([{"role": "user", "content": "go"}]).tool_calls]
    assert all(ids) and len(set(ids)) == 2
