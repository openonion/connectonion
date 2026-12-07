"""Which provider each level will really run on, and whether it can be reached (#3496).

Two questions, both answered before anything is saved or run:

- `survey` — everything a provider list needs: the endpoint, whether it answers,
  what it holds, and the one command that connects it.
- `check_models` — the refusal a save makes when a level names a model its runner
  cannot reach. The old failure woke nobody: a saved `ollama/x` in a Codex
  notebook failed at 01:00, hours after the mistake.

A model name that names no provider of ours (`gpt-6-luna`, `claude-sonnet-5-5`)
belongs to the runner's own catalogue, and REM cannot ask about it; only a
prefixed id, or a bare one under `runner: coai` where `co ai` routes by family,
is checked.
"""

from __future__ import annotations

import os

from .. import model_providers
from ..model_providers import OLLAMA_BASE_URL, Provider, ProviderState, bare
from . import funding
from .config import LEVEL_MODELS, level_rows
from .files import RemError


def survey(config: dict, *, timeout: float = model_providers.DEFAULT_TIMEOUT, reading: dict | None = None) -> dict:
    """Every provider, asked once, with what each level is set to run on.

    The shape is a contract: `co rem models --json` is read by the reader's
    Models sheet, so every row carries the same keys whether or not the
    provider answered — `provider`, `endpoint`, `reachable`, `connected`,
    `models` (each `id`, `params`, `quantization`, `context`) and
    `connect_command`, empty when there is nothing to fix.
    """
    rows = []
    for provider in model_providers.PROVIDERS:
        state = model_providers.state(provider, timeout=timeout)
        rows.append({"provider": provider.id, "endpoint": state.endpoint, "reachable": state.reachable,
                     "connected": state.connected, "reason": state.reason, "detail": state.detail,
                     "models": state.models,
                     "funding": funding.for_provider(provider, reachable=state.reachable),
                     "connect_command": "" if state.reachable else _connect(provider, state)})
    levels = level_rows(config)
    pays = {row["provider"]: row["funding"] for row in rows}
    for level in levels:
        level["pays"] = funding.for_level(level["model"], config, pays)["pays"]
    return {"runner": config["runner"], "runner_funding": funding.for_runner(config, reading=reading),
            "levels": levels, "providers": rows,
            "note": ("A provider-qualified model (ollama/<model>, co/<model>, groq/<model>, openrouter/<model>, "
                     "grok/<model>, mistral/<model>) runs on runner coai only.")}


def _connect(provider: Provider, state: ProviderState) -> str:
    """The one command that makes this provider answer, said for the reason it did not."""
    if provider.id == "ollama" and state.reason == "no-answer":
        return "ollama serve"
    return provider.connect


def check_models(config: dict, keys: set[str], *, timeout: float = model_providers.DEFAULT_TIMEOUT) -> None:
    """Refuse a level's model that the configured runner cannot reach, naming the fix.

    Only the keys this save touched are checked: a notebook on Codex defaults is
    never sent to the network by an unrelated `config set`.
    """
    models = config.get("models") if isinstance(config.get("models"), dict) else {}
    for key in sorted(keys):
        section, _, level = key.partition(".")
        if section == "models" and level in LEVEL_MODELS and level in models:
            _check_one(config, key, str(models[level]), timeout=timeout)


def _check_one(config: dict, key: str, model: str, *, timeout: float) -> None:
    if model == "default":
        return
    provider = model_providers.provider_for(model)
    if provider is None:
        if config["runner"] != "coai":
            return  # the runner's own catalogue; REM does not know its names
        raise RemError(f"{key} {model}: co ai does not know which provider serves that name. Name one: "
                       "ollama/<model>, co/<model>, groq/<model>, openrouter/<model>, grok/<model> or "
                       "mistral/<model>. `co rem models` lists what is reachable")
    if provider.qualified and config["runner"] != "coai":
        raise RemError(f"{key} {model}: runner {config['runner']} runs on its own model catalogue and cannot "
                       f"reach {provider.id}; only runner coai can. Save both: "
                       f"`co rem config set runner coai {key} {model}`")
    if not provider.qualified and config["runner"] != "coai":
        return  # the runner's own catalogue; only co ai routes a bare name by family
    state = model_providers.state(provider, timeout=timeout)
    if not state.reachable:
        raise RemError(f"{key} {model}: {_why(provider, state)}")
    if not provider.catalogue:
        return  # no list route of its own: a provider that answers is all we can check
    names = state.names()
    if not names:
        raise RemError(f"{key} {model}: {provider.id} lists no models"
                       + (f". Pull one: `ollama pull {bare(model)}`" if provider.id == "ollama" else ""))
    if bare(model) not in names:
        raise RemError(f"{key} {model}: {provider.id} does not list {bare(model)} at {state.endpoint}. "
                       "`co rem models` lists what it has"
                       + (f"; pull it with `ollama pull {bare(model)}`" if provider.id == "ollama" else ""))


def _why(provider: Provider, state: ProviderState) -> str:
    """Why the provider did not answer, in the words of the person who fixes it."""
    if state.reason == "not-connected":
        return (f"{provider.id} is not connected. Connect it with `{provider.connect}`, "
                "then run `co rem models`")
    if state.reason == "auth":
        return (f"{provider.id} refused the key in {provider.credential[0]}. Replace it with "
                f"`{provider.connect}`")
    if state.reason == "http":
        return (f"{provider.id} answered {state.detail} at {state.endpoint}; `co rem models` shows the "
                "endpoint in use")
    if provider.id == "ollama":
        if os.environ.get(OLLAMA_BASE_URL):
            return (f"nothing answers at {state.endpoint} ({state.detail}) and {OLLAMA_BASE_URL} points there. "
                    "Start that server with `ollama serve`, or point "
                    f"{OLLAMA_BASE_URL} at the one that has the model")
        return (f"nothing answers at {state.endpoint} ({state.detail}). Start Ollama with `ollama serve`, "
                f"or point {OLLAMA_BASE_URL} at the server that has the model")
    return (f"nothing answers at {state.endpoint} ({state.detail}). Check the network and try again; "
            "to save it anyway, add --no-check to `co rem config set`")
