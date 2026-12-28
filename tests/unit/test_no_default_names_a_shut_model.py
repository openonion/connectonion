"""A default is what runs when the caller names nothing, so it has to exist.

auto_debug_exception() asked for o4-mini until OpenAI had shut it down, and its
own `except` turned the refusal into one dim line under every traceback.
"""

import inspect
from unittest.mock import MagicMock

import pytest

from connectonion.core import llm
from connectonion.core.usage import DEFAULT_MODEL
from connectonion.debug.auto_debug_exception import auto_debug_exception
from connectonion.debug.debug_explainer.explain_agent import explain_tool_choice
from connectonion.debug.runtime_inspector.agent import create_debug_agent
from connectonion.network.trust.factory import create_trust_agent

# Provider deprecation pages, read 2026-12-28.
SHUT = ("o4-mini", "gpt-5", "claude-sonnet-4", "claude-opus-4", "llama-3.3-70b", "gemini-2.0")


@pytest.mark.parametrize("helper", [
    auto_debug_exception, create_debug_agent, explain_tool_choice, create_trust_agent])
def test_a_helper_runs_on_the_default_model(helper):
    assert inspect.signature(helper).parameters["model"].default == DEFAULT_MODEL


@pytest.mark.parametrize("adapter", [
    llm.OpenAILLM, llm.AnthropicLLM, llm.GeminiLLM, llm.GroqLLM, llm.OpenRouterLLM])
def test_an_adapter_does_not_default_to_a_shut_model(adapter):
    name = inspect.signature(adapter.__init__).parameters["model"].default.rsplit("/", 1)[-1]
    assert not name.startswith(SHUT)


def _sent(model, tools=None, **kwargs):
    adapter = llm.OpenAILLM(api_key="test", model=model)
    adapter.client = MagicMock()
    reply = adapter.client.chat.completions.create.return_value
    reply.usage.prompt_tokens = reply.usage.completion_tokens = 1
    reply.usage.prompt_tokens_details = None
    reply.choices = [MagicMock(finish_reason="stop")]
    reply.choices[0].message.tool_calls = None
    adapter.complete([{"role": "user", "content": "hi"}], tools=tools, **kwargs)
    return adapter.client.chat.completions.create.call_args.kwargs


TOOL = [{"name": "add", "parameters": {"type": "object", "properties": {}}}]


def test_gpt_6_can_call_tools():
    """Chat Completions refuses tools on these unless reasoning_effort is none."""
    assert _sent("gpt-6-luna", TOOL)["reasoning_effort"] == "none"
    assert _sent("gpt-6.1-terra", TOOL)["reasoning_effort"] == "none"


def test_reasoning_is_left_alone_otherwise():
    assert "reasoning_effort" not in _sent("gpt-6-luna")
    assert "reasoning_effort" not in _sent("gpt-4o", TOOL)
    assert "reasoning_effort" not in _sent("gpt-6.2-sol", TOOL)  # refuses "none"
    assert _sent("gpt-6-luna", TOOL, reasoning_effort="low")["reasoning_effort"] == "low"


def test_gpt_6_is_not_sent_a_temperature():
    assert "temperature" not in _sent("gpt-6-luna", temperature=0)
