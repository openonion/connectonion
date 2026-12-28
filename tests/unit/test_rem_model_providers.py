"""One provider list, shared by `co ai`'s routing and REM's model choice (#3496)."""

import httpx
import pytest

from connectonion import model_providers as providers


def test_every_provider_the_issue_names_is_in_the_registry():
    assert [provider.id for provider in providers.PROVIDERS] == [
        "ollama", "co", "openai", "anthropic", "google", "groq", "openrouter", "grok", "mistral", "bedrock", "azure"]


def test_ollama_is_spelled_exactly_as_co_ai_spells_it():
    """`ollama/<model>` already runs under `co ai`; the two surfaces cannot drift."""
    provider = providers.provider_for("ollama/deepseek-v4.1-flash:cloud")
    assert provider.id == "ollama"
    assert providers.bare("ollama/deepseek-v4.1-flash:cloud") == "deepseek-v4.1-flash:cloud"


def test_every_prefixed_provider_carries_its_own_prefix():
    assert providers.provider_for("groq/llama-3.3-70b").id == "groq"
    assert providers.provider_for("co/gemini-3.8-flash").id == "co"
    assert providers.provider_for("mistral/mistral-large-latest").id == "mistral"


def test_a_bare_cloud_name_routes_the_way_co_ai_routes_it():
    assert providers.provider_for("gpt-4.1").id == "openai"
    assert providers.provider_for("claude-sonnet-4-20250514").id == "anthropic"
    assert providers.provider_for("gemini-3.8-flash").id == "google"
    assert providers.provider_for("something-else") is None


def test_the_endpoint_is_the_one_the_run_will_use(monkeypatch):
    """OLLAMA_BASE_URL is read from the process, as OllamaLLM reads it; the listing cannot show another one."""
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    assert providers.endpoint(providers.BY_ID["ollama"]) == "http://localhost:11434/v1"
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:9999/v1")
    assert providers.endpoint(providers.BY_ID["ollama"]) == "http://127.0.0.1:9999/v1"


def test_a_codex_model_is_shown_as_codex_not_as_openai():
    """`gpt-6-luna` comes from the Codex catalogue whatever its family looks like."""
    assert providers.shown("gpt-6-luna", "codex") == "codex"
    assert providers.shown("claude-sonnet-5-5", "claude-code") == "claude-code"
    assert providers.shown("ollama/qwen3", "codex") == "ollama"
    assert providers.shown("default", "coai") == "coai"


def _answer(monkeypatch, *, status=200, body=None, failure=None, seen=None):
    def get(url, headers=None, timeout=None, follow_redirects=True):
        if seen is not None:
            seen.append((url, headers or {}))
        if failure:
            raise failure
        return httpx.Response(status, json=body)
    monkeypatch.setattr(httpx, "get", get)


def _no_key(monkeypatch, key=""):
    monkeypatch.setattr("connectonion.environment.setting", lambda name: key or None)


def test_ollama_lists_what_it_has_with_the_facts_worth_showing(monkeypatch):
    seen = []
    _answer(monkeypatch, body={"models": [
        {"name": "deepseek-v4.1-flash:cloud",
         "details": {"parameter_size": "763B", "quantization_level": "FP8", "context_length": 1048576}}]}, seen=seen)
    state = providers.state(providers.BY_ID["ollama"])
    assert state.reachable and state.endpoint == "http://localhost:11434/v1"
    assert seen[0][0] == "http://localhost:11434/api/tags"
    assert state.models == [{"id": "deepseek-v4.1-flash:cloud", "params": "763B",
                             "quantization": "FP8", "context": 1048576}]


def test_the_native_route_survives_a_base_url_without_v1(monkeypatch):
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434/")
    seen = []
    _answer(monkeypatch, body={"models": []}, seen=seen)
    providers.state(providers.BY_ID["ollama"])
    assert seen[0][0] == "http://127.0.0.1:11434/api/tags"


def test_a_cloud_provider_without_a_key_is_not_connected_and_is_never_asked(monkeypatch):
    _no_key(monkeypatch)
    seen = []
    _answer(monkeypatch, body={"data": []}, seen=seen)
    state = providers.state(providers.BY_ID["openai"])
    assert state.reason == "not-connected" and not seen


def test_a_key_is_sent_and_the_openai_list_is_read(monkeypatch):
    _no_key(monkeypatch, key="sk-test")
    seen = []
    _answer(monkeypatch, body={"data": [{"id": "gpt-4.1"}]}, seen=seen)
    state = providers.state(providers.BY_ID["openai"])
    assert state.names() == {"gpt-4.1"}
    assert seen[0][0] == "https://api.openai.com/v1/models"
    assert seen[0][1]["Authorization"] == "Bearer sk-test"


def test_a_refused_key_is_told_apart_from_silence(monkeypatch):
    _no_key(monkeypatch, key="sk-test")
    _answer(monkeypatch, status=401, body={})
    assert providers.state(providers.BY_ID["openai"]).reason == "auth"
    _answer(monkeypatch, failure=httpx.ConnectError("refused"))
    state = providers.state(providers.BY_ID["openai"])
    assert state.reason == "no-answer" and state.detail


def test_anthropic_is_asked_with_its_own_header(monkeypatch):
    _no_key(monkeypatch, key="sk-ant")
    seen = []
    _answer(monkeypatch, body={"data": [{"id": "claude-sonnet-4-20250514"}]}, seen=seen)
    assert providers.state(providers.BY_ID["anthropic"]).names() == {"claude-sonnet-4-20250514"}
    assert seen[0][1]["x-api-key"] == "sk-ant"


def test_the_managed_catalogue_says_connected_without_inventing_a_list(monkeypatch):
    """`co/` has no list route of ours; connected is all that can honestly be said."""
    _no_key(monkeypatch, key="token")
    state = providers.state(providers.BY_ID["co"])
    assert state.reachable and state.models == [] and state.detail == "managed"


@pytest.mark.parametrize("model", ["bedrock/DeepSeek", "azure/MyDeployment"])
def test_cloud_deployments_belong_to_the_connectonion_runner(model):
    from connectonion.cli.co_ai.harness import validate

    provider, name = model.split("/")
    assert providers.provider_for(model).id == provider
    assert providers.bare(model) == name
    assert validate("codex", model)
