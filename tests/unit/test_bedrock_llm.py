"""Offline Bedrock Converse contract, including installations without boto3."""
import os
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pydantic import BaseModel, ValidationError

from connectonion.core.llm import BedrockLLM, ToolCall, create_llm
from connectonion.core.exceptions import TruncatedResponseError


@pytest.fixture
def aws(monkeypatch):
    for name in ("BEDROCK_REGION", "AWS_REGION", "AWS_DEFAULT_REGION", "AWS_BEARER_TOKEN_BEDROCK"):
        monkeypatch.delenv(name, raising=False)
    sdk = Mock()
    sdk.Session.return_value.region_name = None
    monkeypatch.setitem(sys.modules, "boto3", sdk)
    monkeypatch.setitem(sys.modules, "botocore", SimpleNamespace(UNSIGNED="unsigned", exceptions=Mock()))
    monkeypatch.setitem(sys.modules, "botocore.config", SimpleNamespace(Config=SimpleNamespace))
    return sdk


@pytest.mark.parametrize("name,expected", [
    ("DeepSeek", "deepseek.v3.2"), ("deepseek", "deepseek.v3.2"),
    ("DEEPSEEK-v3", "deepseek.v3.2"), ("DeepSeek-R1", "us.deepseek.r1-v1:0"),
    *[(name, name) for name in ("deepseek.v3.2", "us.deepseek.r1-v1:0",
        "apac.amazon.nova-lite-v1:0", "au.anthropic.claude-haiku-4-5-20251001-v1:0",
        "arn:aws:bedrock:region:123:inference-profile/MixedCase")],
])
def test_routing(aws, name, expected):
    llm = create_llm("bedrock/" + name)
    assert isinstance(llm, BedrockLLM) and llm.model == expected
    assert aws.client.call_args.args == ("bedrock-runtime",)
    assert aws.client.call_args.kwargs["region_name"] == "us-east-1"
    assert "signature_version" not in aws.client.call_args.kwargs["config"].__dict__
    llm.client.meta.events.register.assert_not_called()


def test_region_priority(aws, monkeypatch):
    aws.Session.return_value.region_name = "profile"
    def region(**kwargs):
        create_llm("bedrock/x", **kwargs)
        return aws.client.call_args.kwargs["region_name"]
    assert region() == "profile"
    for name in ("AWS_DEFAULT_REGION", "AWS_REGION", "BEDROCK_REGION"):
        monkeypatch.setenv(name, name)
        assert region() == name
    assert region(region="explicit") == region(region_name="explicit") == "explicit"


@pytest.mark.parametrize("key", [None, "explicit"])
def test_bearer_is_client_local(aws, monkeypatch, key):
    monkeypatch.setenv("AWS_BEARER_TOKEN_BEDROCK", "environment")
    llm = create_llm("bedrock/x", api_key=key)
    assert aws.client.call_args.kwargs["config"].signature_version == "unsigned"
    event, handler = llm.client.meta.events.register.call_args.args
    assert event.startswith("before-send.")
    request = SimpleNamespace(headers={})
    handler(request=request)
    assert request.headers == {"Authorization": "Bearer " + (key or "environment")}
    assert os.environ["AWS_BEARER_TOKEN_BEDROCK"] == "environment"


def test_optional_dependency(monkeypatch):
    monkeypatch.setitem(sys.modules, "boto3", None)
    with pytest.raises(ImportError, match="pip install boto3"):
        create_llm("bedrock/x")
    with pytest.raises(ValueError, match="model"):
        create_llm("bedrock/")


def reply(*blocks):
    return {"output": {"message": {"content": list(blocks)}},
            "usage": {"inputTokens": 20, "outputTokens": 8, "cacheReadInputTokens": 3,
                      "cacheWriteInputTokens": 2, "totalTokens": 33}}


def test_converse_round_trip(aws):
    llm = create_llm("bedrock/deepseek-r1")
    schema = {"type": "object", "properties": {"x": {"type": "integer"}}}
    tool = {"name": "lookup", "description": "Look up x", "parameters": schema}
    calls = [{"id": str(i), "function": {"name": "lookup", "arguments": args}}
             for i, args in enumerate(['{"x": 0}', {"x": 1}])]
    messages = [
        {"role": "system", "content": "Rules"},
        {"role": "user", "content": [{"type": "text", "text": "read"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,YWJj"}}]},
        {"role": "assistant", "content": "checking", "tool_calls": calls},
        {"role": "tool", "tool_call_id": "0", "content": "one"},
        {"role": "tool", "tool_call_id": "1", "content": "two"},
    ]
    raw = reply({"reasoningContent": {"reasoningText": {"text": "internal"}}},
                {"text": "A"}, {"text": "B"},
                {"toolUse": {"toolUseId": "2", "name": "lookup", "input": {"x": 2}}})
    llm.client.converse.return_value = raw
    result = llm.complete(messages, tools=[{"type": "function", "function": tool}],
                          temperature=0, max_tokens=25, top_p=0.8, stop="end")
    request = llm.client.converse.call_args.kwargs
    assert request["modelId"] == "us.deepseek.r1-v1:0"
    assert request["system"] == [{"text": "Rules"}]
    assert request["messages"] == [
        {"role": "user", "content": [{"text": "read"}, {"image": {"format": "png", "source": {"bytes": b"abc"}}}]},
        {"role": "assistant", "content": [{"text": "checking"},
            *[{"toolUse": {"toolUseId": str(i), "name": "lookup", "input": {"x": i}}} for i in range(2)]]},
        {"role": "user", "content": [
            {"toolResult": {"toolUseId": "0", "content": [{"text": "one"}]}},
            {"toolResult": {"toolUseId": "1", "content": [{"text": "two"}]}}]},
    ]
    assert request["toolConfig"] == {"tools": [{"toolSpec": {
        "name": "lookup", "description": "Look up x", "inputSchema": {"json": schema}}}]}
    assert request["inferenceConfig"] == {"temperature": 0, "maxTokens": 25, "topP": 0.8, "stopSequences": ["end"]}
    assert result.content == "AB" and result.raw_response is raw
    assert result.tool_calls == [ToolCall("lookup", {"x": 2}, "2")]
    usage = result.usage
    assert (usage.input_tokens, usage.output_tokens, usage.cached_tokens, usage.cache_write_tokens) == (20, 8, 3, 2)
    assert usage.total_tokens == 33 and usage.cost > 0


class Answer(BaseModel):
    value: int


def test_structured_and_validation(aws):
    llm = create_llm("bedrock/x")
    messages = [{"role": "user", "content": "count"}]
    block = {"toolUse": {"name": "return_structured_output", "toolUseId": "id", "input": {"value": 3}}}
    llm.client.converse.return_value = reply(block)
    assert llm.structured_complete(messages, Answer) == Answer(value=3)
    assert llm.last_structured_usage.output_tokens == 8
    config = llm.client.converse.call_args.kwargs["toolConfig"]
    assert config["tools"][0]["toolSpec"]["inputSchema"]["json"] == Answer.model_json_schema()
    assert config["toolChoice"] == {"tool": {"name": "return_structured_output"}}
    block["toolUse"]["input"] = {}
    with pytest.raises(ValidationError):
        llm.structured_complete(messages, Answer)


def test_text_only_and_truncation(aws):
    llm = create_llm("bedrock/x")
    llm.client.converse.return_value = reply({"reasoningContent": {}}, {"text": "answer"})
    messages = [{"role": "user", "content": "hello"}]
    assert llm.complete(messages).content == "answer"
    llm.client.converse.assert_called_once_with(modelId="x", messages=[{"role": "user", "content": [{"text": "hello"}]}])
    llm.client.converse.return_value["stopReason"] = "max_tokens"
    with pytest.raises(TruncatedResponseError):
        llm.complete(messages)


@pytest.mark.parametrize("bearer", [True, False])
def test_sdk_signing_without_network(monkeypatch, bearer):
    """Verify the final HTTP request when the optional SDK is available."""
    boto3 = pytest.importorskip("boto3")
    monkeypatch.setattr(boto3, "DEFAULT_SESSION", None)
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "dummy")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "dummy")
    monkeypatch.delenv("AWS_BEARER_TOKEN_BEDROCK", raising=False)
    llm = create_llm("bedrock/x", region="us-east-1", api_key="dummy" if bearer else None)

    class Intercepted(Exception):
        pass

    def intercept(request):
        header = request.headers["Authorization"]
        if isinstance(header, bytes):
            header = header.decode()
        assert header == "Bearer dummy" if bearer else header.startswith("AWS4-HMAC-SHA256 ")
        raise Intercepted

    monkeypatch.setattr(llm.client._endpoint.http_session, "send", intercept)
    with pytest.raises(Intercepted):
        llm.complete([{"role": "user", "content": "hello"}])


@pytest.mark.parametrize("status", [403, 429])
def test_provider_errors_keep_the_cause(aws, monkeypatch, status):
    from connectonion.core.exceptions import LLMAuthenticationError, LLMRateLimitError

    class ClientError(Exception):
        response = {"ResponseMetadata": {"HTTPStatusCode": status}}

    monkeypatch.setattr(sys.modules["botocore"], "exceptions", SimpleNamespace(
        ConnectionError=ConnectionError, HTTPClientError=TimeoutError, NoCredentialsError=PermissionError,
        PartialCredentialsError=PermissionError, ClientError=ClientError))
    llm = create_llm("bedrock/x")
    original = ClientError()
    llm.client.converse.side_effect = original
    with pytest.raises(LLMAuthenticationError if status == 403 else LLMRateLimitError) as caught:
        llm.complete([{"role": "user", "content": "hello"}])
    assert caught.value.__cause__ is original
