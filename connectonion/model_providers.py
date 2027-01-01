"""Every model provider as one list: what an id names, where it answers, what it has loaded (#3496).

`co ai` routes a model by its prefix (core/llm.py:create_llm); REM saves a model
name into config.yaml and hands it to a runner. Nothing shared the two, so an
`ollama/<model>` could be saved into a Codex notebook — a pair that cannot run —
and the failure landed in an unattended night. This is the one list both read:
the id, the endpoint (and the setting that moves it), the credential, and how
to ask what the provider holds.

`ollama/<model>` is used exactly as `co ai` spells it, so the two surfaces
cannot drift.

Nothing here logs or prints a key: a credential is looked up only to answer
"connected?" and to send it in a request header.

Nothing here is about cost or quota either. A provider answers "what do you
have"; what a model may spend is a REM setting, and a local model has no plan
window at all, so a percentage of one would be meaningless (#3496, PR 3).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

DEFAULT_TIMEOUT = 3.0
AZURE_KEYS = ("AZURE_OPENAI_API_KEY", "AZURE_AI_API_KEY", "AZURE_API_KEY")


def azure_endpoint_from_env() -> str:
    return os.getenv("AZURE_OPENAI_ENDPOINT") or os.getenv("AZURE_AI_ENDPOINT") or os.getenv("AZURE_ENDPOINT", "")


# Ollama's own default, as OllamaLLM reads it (core/llm.py:554).
OLLAMA_BASE_URL = "OLLAMA_BASE_URL"
OLLAMA_DEFAULT = "http://localhost:11434/v1"


@dataclass(frozen=True)
class Provider:
    """One place a model can come from, and the one command that connects it."""

    id: str
    # What a model name carries in front of it. "" where `co ai` routes by family
    # name alone (gpt-*, claude-*, gemini-*) instead of by prefix.
    prefix: str
    base_url: str
    # The setting that moves the endpoint, "" where it cannot move.
    base_url_env: str
    # Every setting that may hold the key, first is the one to write.
    credential: tuple[str, ...]
    # How the catalogue is asked: "ollama" (/api/tags), "openai" (/models, Bearer),
    # "anthropic" (/v1/models, x-api-key), "" where there is no list route.
    catalogue: str
    # What `co rem config models` tells the user to run when this provider does not answer.
    connect: str
    # Name families `co ai` routes here without a prefix (llm.py:1785-1792).
    families: tuple[str, ...] = ()

    @property
    def qualified(self) -> bool:
        """Does a model name say this provider? `ollama/x` does; `gpt-4.1` does not.

        These are also the providers `co ai` reaches through our own loop
        (co_ai/harness.py:32); Codex and Claude Code cannot be handed one.
        """
        return bool(self.prefix)


PROVIDERS: tuple[Provider, ...] = (
    Provider("ollama", "ollama/", OLLAMA_DEFAULT, OLLAMA_BASE_URL, (), "ollama", "ollama serve"),
    Provider("co", "co/", "", "", ("OPENONION_API_KEY",), "", "co auth"),
    Provider("openai", "", "https://api.openai.com/v1", "", ("OPENAI_API_KEY",), "openai",
             "co env set OPENAI_API_KEY <key>", ("gpt", "o1", "o3", "o4")),
    Provider("anthropic", "", "https://api.anthropic.com/v1", "", ("ANTHROPIC_API_KEY",), "anthropic",
             "co env set ANTHROPIC_API_KEY <key>", ("claude",)),
    Provider("google", "", "https://generativelanguage.googleapis.com/v1beta/openai/", "",
             ("GEMINI_API_KEY", "GOOGLE_API_KEY"), "openai", "co env set GEMINI_API_KEY <key>", ("gemini",)),
    Provider("groq", "groq/", "https://api.groq.com/openai/v1", "", ("GROQ_API_KEY",), "openai",
             "co env set GROQ_API_KEY <key>"),
    Provider("openrouter", "openrouter/", "https://openrouter.ai/api/v1", "", ("OPENROUTER_API_KEY",), "openai",
             "co env set OPENROUTER_API_KEY <key>"),
    Provider("grok", "grok/", "https://api.x.ai/v1", "", ("XAI_API_KEY",), "openai",
             "co env set XAI_API_KEY <key>"),
    Provider("mistral", "mistral/", "https://api.mistral.ai/v1", "", ("MISTRAL_API_KEY",), "openai",
             "co env set MISTRAL_API_KEY <key>"),
    Provider("bedrock", "bedrock/", "", "", (), "", "pip install 'connectonion[bedrock]'"),
    Provider("azure", "azure/", "", "", AZURE_KEYS, "",
             "co env set AZURE_OPENAI_ENDPOINT <endpoint> && co env set AZURE_OPENAI_API_KEY <key>"),
)

BY_ID = {provider.id: provider for provider in PROVIDERS}
PREFIXES = {provider.prefix: provider for provider in PROVIDERS if provider.prefix}


class ProviderUnreachable(Exception):
    """Why nothing answered, in a code the caller can word itself: reason, detail, status."""

    def __init__(self, reason: str, detail: str = "", status: int | None = None):
        self.reason = reason
        self.detail = detail
        self.status = status
        super().__init__(detail or reason)


@dataclass
class ProviderState:
    """What one provider looks like right now: asked, and what came back."""

    provider: Provider
    endpoint: str
    connected: bool
    reachable: bool
    models: list[dict] = field(default_factory=list)
    reason: str = ""
    detail: str = ""

    def names(self) -> set[str]:
        return {model["id"] for model in self.models}


def provider_for(model: str) -> Provider | None:
    """The provider a model id names: its prefix first, then `co ai`'s own family routing.

    A bare `gpt-6-luna` answers openai here because that is what create_llm would
    do with it; whether the name exists there is a separate question, and one a
    Codex notebook never asks (its runner has its own catalogue).
    """
    if not isinstance(model, str) or not model.strip():
        return None
    for prefix, provider in PREFIXES.items():
        if model.startswith(prefix):
            return provider
    name = model.strip()
    for provider in PROVIDERS:
        if any(name.startswith(family) for family in provider.families):
            return provider
    return None


def bare(model: str) -> str:
    """The model name without the provider prefix — what the provider lists."""
    provider = provider_for(model)
    return model.removeprefix(provider.prefix) if provider and provider.prefix else model


def endpoint(provider: Provider) -> str:
    """The chat API base this provider will actually be used at, override included.

    `OLLAMA_BASE_URL` is read from the process, not from the selected env file:
    OllamaLLM reads os.environ, and a listing command that honoured a different
    source would show an endpoint the run never uses.
    """
    if provider.id == "co":
        from .backend import backend_url
        return backend_url().rstrip("/") + "/v1"
    if provider.id == "azure":
        return azure_endpoint_from_env()
    if provider.base_url_env:
        return os.environ.get(provider.base_url_env) or provider.base_url
    return provider.base_url


def _key(provider: Provider) -> str:
    """The first credential this provider has a value for, "" when it has none."""
    from .environment import setting
    for name in provider.credential:
        value = setting(name)
        if value:
            return str(value)
    return ""


def _api_root(address: str) -> str:
    """The server root a provider's native routes hang off (Ollama's /api/tags).

    `OLLAMA_BASE_URL` may or may not carry the /v1 the chat API needs; the native
    API does not. Either spelling is accepted, as OpenAICompatibleLLM accepts it.
    """
    root = address.rstrip("/")
    return root[:-3] if root.endswith("/v1") else root


def _get(url: str, headers: dict, timeout: float):
    import httpx
    try:
        response = httpx.get(url, headers=headers, timeout=timeout, follow_redirects=True)
    except httpx.HTTPError as error:
        raise ProviderUnreachable("no-answer", str(error).strip() or type(error).__name__) from error
    return response


def _listed(provider: Provider, address: str, key: str, timeout: float) -> list[dict]:
    """One provider's model list, normalised to id/parameters/quantization/context."""
    if provider.catalogue == "ollama":
        response = _get(_api_root(address) + "/api/tags", {}, timeout)
        shape = "models"
    elif provider.catalogue == "anthropic":
        response = _get(address.rstrip("/") + "/models",
                        {"x-api-key": key, "anthropic-version": "2023-06-01"}, timeout)
        shape = "data"
    else:
        response = _get(address.rstrip("/") + "/models", {"Authorization": f"Bearer {key}"}, timeout)
        shape = "data"
    if response.status_code in (401, 403):
        raise ProviderUnreachable("auth", f"HTTP {response.status_code}", response.status_code)
    if response.status_code != 200:
        raise ProviderUnreachable("http", f"HTTP {response.status_code}", response.status_code)
    try:
        body = response.json()
    except ValueError as error:
        raise ProviderUnreachable("http", "not JSON", response.status_code) from error
    rows = body.get(shape) if isinstance(body, dict) else None
    if not isinstance(rows, list):
        raise ProviderUnreachable("http", "no model list in the reply", response.status_code)
    return [_entry(row) for row in rows if isinstance(row, dict) and (row.get("id") or row.get("name"))]


def _entry(row: dict) -> dict:
    """One model as every provider is reported: the facts worth showing, under the names a UI reads.

    `params` and `context` are the two a reader can act on (763B, 1M); the key
    names are the contract PR 2 draws from, so they do not drift to
    `parameter_size`/`context_length` of whichever server answered.
    """
    details = row.get("details") if isinstance(row.get("details"), dict) else {}
    context = details.get("context_length") or row.get("context_length")
    return {"id": str(row.get("id") or row.get("name") or ""),
            "params": str(details.get("parameter_size") or ""),
            "quantization": str(details.get("quantization_level") or ""),
            "context": context if isinstance(context, int) and context > 0 else None}


def state(provider: Provider, *, timeout: float = DEFAULT_TIMEOUT) -> ProviderState:
    """Ask one provider what it holds. Never raises: a failure is a reason on the state.

    A provider with no credential is "not connected" without a request, which is
    also the fastest thing to say. Ollama needs none.
    """
    address = endpoint(provider)
    if provider.id == "bedrock":
        # IAM roles can require network calls. Leave credential resolution to boto3 at execution.
        from importlib.util import find_spec
        installed = find_spec("boto3") is not None
        return ProviderState(provider, address, connected=installed, reachable=installed,
                             reason="" if installed else "not-connected", detail="AWS credentials checked at runtime")
    if provider.id == "azure" and not address:
        return ProviderState(provider, address, connected=False, reachable=False, reason="not-connected")
    key = _key(provider)
    if provider.credential and not key:
        return ProviderState(provider, address, connected=False, reachable=False, reason="not-connected")
    if not provider.catalogue:
        # The managed catalogue has no list route of its own: a key is all we can check.
        return ProviderState(provider, address, connected=True, reachable=True, detail="managed" if provider.id == "co" else "configured")
    try:
        models = _listed(provider, address, key, timeout)
    except ProviderUnreachable as error:
        return ProviderState(provider, address, connected=True, reachable=False,
                             reason=error.reason, detail=error.detail or str(error))
    return ProviderState(provider, address, connected=True, reachable=True, models=models)


def shown(model: str, runner: str) -> str:
    """The provider name `co rem status` puts before a model: what will really supply the tokens.

    A Codex or Claude Code model comes from that harness's catalogue, whatever
    family its name looks like — `gpt-6-luna` is not an OpenAI model. Only a
    prefixed id names a provider outright, and only our own loop routes by family.
    """
    provider = provider_for(model)
    if provider and provider.qualified:
        return provider.id
    if model == "default" or runner != "coai":
        return runner
    return provider.id if provider else "unknown"
