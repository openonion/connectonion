"""OpenAI reasoning models accept only their default temperature (#2701).

o4-mini (the OpenAILLM default) and the gpt-5 family answer any other value
with a 400. The eval plugin pins temperature=0 so scoring is steady on models
that take it, and that pin failed every scored turn on these. The fix lives at
the client boundary, like the Gemini 3.8 sampling parameters: the temperature
is dropped for these models only, so every other model keeps the steady score.
"""

import importlib
from unittest.mock import Mock, patch

import pytest
from pydantic import BaseModel

from connectonion import Agent
from connectonion.core.llm import (
    OpenAICompatibleLLM, OpenAILLM, OpenOnionLLM, OpenRouterLLM,
)

eval_plugin = importlib.import_module("connectonion.useful_plugins.eval")

MESSAGES = [{"role": "user", "content": "score this"}]


class Sent(Exception):
    """Stop at the request: what was sent is all these tests look at."""


class Verdict(BaseModel):
    ok: bool


def _sent_chat(llm, **kwargs):
    llm.client.chat.completions.create = Mock(side_effect=Sent)
    with pytest.raises(Sent):
        llm.complete(MESSAGES, **kwargs)
    return llm.client.chat.completions.create.call_args.kwargs


@pytest.mark.parametrize("model", ["o4-mini", "o3", "o1-mini", "gpt-5", "gpt-5-mini", "gpt-5.1"])
def test_reasoning_models_get_their_default_temperature(model):
    llm = OpenAILLM(api_key="test-key", model=model)
    sent = _sent_chat(llm, temperature=0, max_tokens=50)
    assert "temperature" not in sent
    assert sent["max_tokens"] == 50     # only the temperature is touched


@pytest.mark.parametrize("model", ["gpt-4o", "gpt-4.1-mini", "gpt-5-chat-latest"])
def test_other_models_keep_the_temperature_they_were_given(model):
    llm = OpenAILLM(api_key="test-key", model=model)
    assert _sent_chat(llm, temperature=0)["temperature"] == 0


def test_the_one_value_a_reasoning_model_accepts_is_still_sent():
    llm = OpenAILLM(api_key="test-key", model="o4-mini")
    assert _sent_chat(llm, temperature=1)["temperature"] == 1


def test_structured_output_on_a_reasoning_model_drops_it_too():
    """The eval verdict is a structured call: this is the one that failed."""
    llm = OpenAILLM(api_key="test-key", model="o4-mini")
    llm.client.responses.parse = Mock(side_effect=Sent)
    with pytest.raises(Sent):
        llm.structured_complete(MESSAGES, Verdict, temperature=0)
    assert "temperature" not in llm.client.responses.parse.call_args.kwargs


def test_openrouter_routes_to_openai_reasoning_models_drop_it():
    reasoning = OpenRouterLLM(api_key="test-key", model="openrouter/openai/o4-mini")
    assert "temperature" not in _sent_chat(reasoning, temperature=0)

    other = OpenRouterLLM(api_key="test-key", model="openrouter/anthropic/claude-sonnet-4")
    assert _sent_chat(other, temperature=0)["temperature"] == 0


def test_managed_reasoning_models_drop_it():
    reasoning = OpenOnionLLM(api_key="test-token", model="co/o4-mini")
    assert "temperature" not in _sent_chat(reasoning, temperature=0)

    other = OpenOnionLLM(api_key="test-token", model="co/gemini-4-hydrogen")
    assert _sent_chat(other, temperature=0)["temperature"] == 0


def test_eval_still_asks_for_a_steady_score():
    """The plugin keeps its pin: models that accept it score the same turn the
    same way each run, which is what run history compares."""
    def bash(command: str) -> str:
        """Run a command."""
        return ""

    llm = OpenAICompatibleLLM(model="qwen3", base_url="http://localhost:11434/v1")
    agent = Agent("t", llm=llm, tools=[bash], log=False, quiet=True)
    agent.current_session = {"user_prompt": "整理合同"}
    agent.current_session.update({"mode": "normal", "trace": [], "messages": []})

    with patch.object(eval_plugin, "llm_do", return_value="ok") as called:
        eval_plugin.evaluate_completion(agent)

    verdict = called.call_args_list[-1]
    assert "output" in verdict.kwargs
    assert verdict.kwargs["temperature"] == 0
