"""Azure deployments use the OpenAI chat contract without borrowing OpenAI keys."""
from types import SimpleNamespace as Obj
from unittest.mock import Mock

import pytest
from pydantic import BaseModel

from connectonion.core.llm import AzureLLM, ToolCall, create_llm

MESSAGES = [{"role": "user", "content": "answer"}]


@pytest.fixture(autouse=True)
def azure(monkeypatch):
    for prefix in ("AZURE_OPENAI", "AZURE_AI", "AZURE"):
        for suffix in ("_API_KEY", "_ENDPOINT", "_API_VERSION"):
            monkeypatch.delenv(prefix + suffix, raising=False)
    monkeypatch.setattr("connectonion.core.llm.setting", lambda name: None)
    client = Mock()
    monkeypatch.setattr("openai.AzureOpenAI", client)
    return client


def test_explicit_and_environment_priority(azure, monkeypatch):
    for prefix in ("AZURE", "AZURE_AI", "AZURE_OPENAI"):
        monkeypatch.setenv(prefix + "_ENDPOINT", "https://" + prefix)
        monkeypatch.setenv(prefix + "_API_KEY", prefix)
        llm = create_llm("azure/MyDeployment")
        assert isinstance(llm, AzureLLM) and llm.model == "MyDeployment"
        options = azure.call_args.kwargs
        assert options["azure_endpoint"] == "https://" + prefix
        assert options["api_key"] == prefix
        assert options["api_version"] == "2024-10-21"
    monkeypatch.setenv("AZURE_OPENAI_API_VERSION", "preview")
    assert isinstance(create_llm("azure/gpt-4o-mini", base_url="https://base"), AzureLLM)
    assert azure.call_args.kwargs["azure_endpoint"] == "https://base"
    assert azure.call_args.kwargs["api_version"] == "preview"
    create_llm("azure/x", api_key="explicit", azure_endpoint="https://explicit", api_version="custom")
    assert azure.call_args.kwargs["api_key"] == "explicit"
    assert azure.call_args.kwargs["azure_endpoint"] == "https://explicit"
    assert azure.call_args.kwargs["api_version"] == "custom"


def test_saved_key_is_last(azure, monkeypatch):
    monkeypatch.setattr("connectonion.core.llm.setting", {"AZURE_OPENAI_API_KEY": "saved"}.get)
    assert create_llm("azure/x", base_url="https://test").api_key == "saved"
    monkeypatch.setenv("AZURE_API_KEY", "env")
    assert create_llm("azure/x", base_url="https://test").api_key == "env"


def test_missing_configuration(azure, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "unrelated")
    with pytest.raises(ValueError, match="deployment"):
        create_llm("azure/ ")
    with pytest.raises(ValueError, match="AZURE_OPENAI_ENDPOINT"):
        create_llm("azure/x")
    with pytest.raises(ValueError, match="AZURE_OPENAI_API_KEY"):
        create_llm("azure/x", base_url="https://test")
    azure.assert_not_called()


def response(**fields):
    return Obj(choices=[Obj(message=Obj(**fields), finish_reason="stop")],
               usage=Obj(prompt_tokens=12, completion_tokens=3, prompt_tokens_details=Obj(cached_tokens=4)))


@pytest.mark.parametrize("wrapped", [False, True])
def test_chat_tools_and_usage(azure, wrapped):
    llm = create_llm("azure/chat", base_url="https://test", api_key="test")
    tool = {"name": "lookup", "parameters": {"type": "object"}}
    spec = {"type": "function", "function": tool}
    call = Obj(id="id", function=Obj(name="lookup", arguments='{"x": 1}'))
    raw = response(content="checking", tool_calls=[call])
    send = llm.client.chat.completions.create
    send.return_value = raw
    result = llm.complete(MESSAGES, tools=[spec if wrapped else tool], temperature=0)
    send.assert_called_once_with(model="chat", messages=MESSAGES, tools=[spec], tool_choice="auto", temperature=0)
    assert result.raw_response is raw and result.content == "checking"
    assert result.tool_calls == [ToolCall("lookup", {"x": 1}, "id")]
    assert (result.usage.input_tokens, result.usage.output_tokens, result.usage.cached_tokens) == (12, 3, 4)
    assert result.usage.cost > 0


def test_structured(azure):
    class Answer(BaseModel):
        value: int

    llm = create_llm("azure/chat", azure_endpoint="https://test", api_key="test")
    parse = llm.client.beta.chat.completions.parse
    parse.return_value = response(parsed=Answer(value=3), refusal=None)
    assert llm.structured_complete(MESSAGES, Answer) == Answer(value=3)
    parse.assert_called_once_with(model="chat", messages=MESSAGES, response_format=Answer)
    assert llm.last_structured_usage.cached_tokens == 4
    parse.return_value = response(parsed=None, refusal="blocked")
    with pytest.raises(ValueError, match="blocked"):
        llm.structured_complete(MESSAGES, Answer)
