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
from ..model_providers import OLLAMA_BASE_URL, Provider, ProviderState, bare, shown
from . import funding
from .config import LEVEL_MODELS, RUNNERS, level_rows, run_on
from .files import RemError

# The mapping "use my cloud models" goes back to: what a notebook starts with.
CLOUD = {"runner": "codex", "levels": dict(LEVEL_MODELS)}
# The sheet's order for the runner row: the two that bring their own catalogue first, then
# the one that runs ours (and therefore the one a local model needs).
RUNNER_ORDER = ("codex", "claude-code", "antigravity", "coai")
# What a level runs when its model cannot follow the runner it is being switched to.
RUNNER_DEFAULT = {"codex": dict(LEVEL_MODELS), "claude-code": dict.fromkeys(LEVEL_MODELS, "claude-sonnet-5-5"),
                  "antigravity": dict.fromkeys(LEVEL_MODELS, "default"), "coai": dict.fromkeys(LEVEL_MODELS, "default")}


def mapping(config: dict, routes: dict | None = None) -> dict:
    """The saved model mapping, without asking any provider: what the reader draws and saves.

    `levels` is one row per level with the provider that will really supply the
    tokens; `routes` are the stage overrides (`route.<stage>`); `runners` says
    what each runner can run. The reader needs all three to show a row, and to
    say what a switch will do before it is clicked.
    """
    routes = routes or {}
    return {"runner": config["runner"],
            "runners": [{"id": runner, "local": runner == "coai"} for runner in RUNNER_ORDER],
            "levels": level_rows(config),
            "routes": {stage: {"model": route["model"], "run_on": run_on(route["runner"], route["model"])}
                       for stage, route in sorted(routes.items())},
            "cloud": {"runner": CLOUD["runner"], "levels": dict(CLOUD["levels"])}}


def survey(config: dict, *, routes: dict | None = None, timeout: float = model_providers.DEFAULT_TIMEOUT,
           reading: dict | None = None) -> dict:
    """Every provider, asked once, with the saved mapping the reader draws and whose money each spends.

    The shape is a contract: `co rem config models --json` is read by the reader's
    Models sheet, so every row carries the same keys whether or not the
    provider answered — `provider`, `prefix`, `endpoint`, `reachable`,
    `connected`, `models` (each `id`, `params`, `quantization`, `context`) and
    `connect_command`, empty when there is nothing to fix.
    """
    rows = []
    for provider in model_providers.PROVIDERS:
        state = model_providers.state(provider, timeout=timeout)
        rows.append({"provider": provider.id, "prefix": provider.prefix, "endpoint": state.endpoint,
                     "reachable": state.reachable, "connected": state.connected, "reason": state.reason,
                     "detail": state.detail, "models": state.models or _managed(provider, state),
                     "funding": funding.for_provider(provider, reachable=state.reachable),
                     "connect_command": "" if state.reachable else _connect(provider, state)})
    saved = {**mapping(config, routes), "choices": choices(config, rows, routes=routes, catalogue=_codex_catalogue())}
    pays = {row["provider"]: row["funding"] for row in rows}
    for level in saved["levels"]:
        level["pays"] = funding.for_level(level["model"], config, pays)["pays"]
    return {**saved, "runner_funding": funding.for_runner(config, reading=reading), "providers": rows,
            "note": ("A provider-qualified model (ollama/<model>, co/<model>, groq/<model>, openrouter/<model>, "
                     "grok/<model>, mistral/<model>, bedrock/<model>, azure/<deployment>) runs on runner coai only.")}


# The Claude Code aliases a notebook can name; it publishes no catalogue to ask.
CLAUDE_MODELS = ("claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5")
# Raw provider ids that are not chat models: speech, images, video, embeddings (#3664).
NOT_TEXT = ("tts", "imagen", "image", "embedding", "veo", "audio", "whisper", "transcribe", "realtime", "moderation", "aqa")


def choices(config: dict, rows: list[dict], *, routes: dict | None = None, catalogue: list[str] = ()) -> list[dict]:
    """What a picker offers: only models the notebook's runner can run, its own first (#3664).

    Codex offers its own catalogue (`codex debug models`), Claude Code its aliases,
    Antigravity what `agy models` lists,
    ConnectOnion our managed `co/` models, then every reachable provider's text
    models. Whatever the notebook already runs is always offered, so a picker
    never hides the current choice.
    """
    from ..core.usage import FREE_MANAGED_MODELS, PAID_MANAGED_MODELS
    runner = config["runner"]
    if runner == "antigravity":
        from ..useful_tools.antigravity import models as antigravity_models
        own = antigravity_models()
    else:
        own = {"codex": list(catalogue) or sorted(set(LEVEL_MODELS.values())), "claude-code": list(CLAUDE_MODELS),
               "coai": [*FREE_MANAGED_MODELS, *PAID_MANAGED_MODELS]}[runner]
    found = [{"id": name, "provider": runner if runner != "coai" else "co", "own": True} for name in own]
    if runner == "coai":
        for row in rows:
            if row["provider"] == "co" or not row["reachable"]:
                continue
            found += [{"id": row["prefix"] + model["id"], "provider": row["provider"], "own": False}
                      for model in row["models"] if not any(word in model["id"].lower() for word in NOT_TEXT)]
    current = [str(model) for model in (config.get("models") or {}).values()]
    current += [str(route["model"] if isinstance(route, dict) else route) for route in (routes or {}).values()]
    seen, unique = set(), []
    for choice in found + [{"id": name, "provider": shown(name, runner), "own": False} for name in current if name != "default"]:
        if choice["id"] not in seen:
            seen.add(choice["id"])
            unique.append(choice)
    return unique


def _managed(provider: Provider, state: ProviderState) -> list[dict]:
    """OpenOnion's managed models: it has no list route, so a connected `co` showed "0 models" (#3664)."""
    if provider.id != "co" or not state.reachable:
        return []
    from ..core.usage import FREE_MANAGED_MODELS, PAID_MANAGED_MODELS
    return [{"id": name.removeprefix("co/"), "params": "", "quantization": "", "context": None}
            for name in (*FREE_MANAGED_MODELS, *PAID_MANAGED_MODELS)]


def _codex_catalogue() -> list[str]:
    """Codex's own listed models, or [] when Codex cannot be asked: the defaults then stand in."""
    import json
    import shutil
    import subprocess
    if not shutil.which("codex"):
        return []
    try:
        listed = subprocess.run(["codex", "debug", "models"], capture_output=True, text=True, timeout=5)
        return [model["slug"] for model in json.loads(listed.stdout)["models"] if model.get("visibility") == "list"]
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        return []


def _connect(provider: Provider, state: ProviderState) -> str:
    """The one command that makes this provider answer, said for the reason it did not."""
    if provider.id == "ollama" and state.reason == "no-answer":
        return "ollama serve"
    return provider.connect


def check_models(config: dict, keys: set[str], *, routes: dict | None = None,
                 timeout: float = model_providers.DEFAULT_TIMEOUT) -> None:
    """Refuse a level's model that the configured runner cannot reach, naming the fix.

    Only the keys this save touched are checked: a notebook on Codex defaults is
    never sent to the network by an unrelated `config set`. A stage override is
    checked the same way, against the runner its own route names — it is the
    same night-time failure, one stage narrower (#3496 PR 2).
    """
    models = config.get("models") if isinstance(config.get("models"), dict) else {}
    for key in sorted(keys):
        section, _, level = key.partition(".")
        if section == "models" and level in LEVEL_MODELS and level in models:
            _check_one(config, key, str(models[level]), runner=config["runner"], timeout=timeout)
    for stage, route in sorted((routes or {}).items()):
        # A route saved by `co rem config set route.X` carries no runner of its own: the notebook's.
        model = route["model"] if isinstance(route, dict) else str(route)
        runner = route["runner"] if isinstance(route, dict) else config["runner"]
        _check_one(config, f"route.{stage}", str(model), runner=str(runner), timeout=timeout)


def _check_one(config: dict, key: str, model: str, *, runner: str, timeout: float) -> None:
    if model == "default":
        return
    provider = model_providers.provider_for(model)
    if provider is None:
        if runner != "coai":
            return  # the runner's own catalogue; REM does not know its names
        raise RemError(f"{key} {model}: co ai does not know which provider serves that name. Name one: "
                       "ollama/<model>, co/<model>, groq/<model>, openrouter/<model>, grok/<model>, bedrock/<model>, azure/<deployment> or "
                       "mistral/<model>. `co rem config models` lists what is reachable")
    if provider.qualified and runner != "coai":
        raise RemError(f"{key} {model}: runner {runner} runs on its own model catalogue and cannot "
                       f"reach {provider.id}; only runner coai can. Save both: "
                       f"`co rem config set runner coai {key} {model}`")
    if not provider.qualified and runner != "coai":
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
                       "`co rem config models` lists what it has"
                       + (f"; pull it with `ollama pull {bare(model)}`" if provider.id == "ollama" else ""))


def _why(provider: Provider, state: ProviderState) -> str:
    """Why the provider did not answer, in the words of the person who fixes it."""
    if state.reason == "not-connected":
        return (f"{provider.id} is not connected. Connect it with `{provider.connect}`, "
                "then run `co rem config models`")
    if state.reason == "auth":
        return (f"{provider.id} refused the key in {provider.credential[0]}. Replace it with "
                f"`{provider.connect}`")
    if state.reason == "http":
        return (f"{provider.id} answered {state.detail} at {state.endpoint}; `co rem config models` shows the "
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


# The mapping in force before this reader's last change, held in memory: Undo is
# "the thing I just did", not a history, and it goes when the Host does.
_UNDO: dict[str, dict] = {}


def apply(root, body: dict, *, timeout: float = model_providers.DEFAULT_TIMEOUT) -> dict:
    """Save one model change from the reader: a mapping, a runner, a preset, or its undo.

    Every write goes through `set_config(check=True)` — the same refusal the CLI
    gives — so nothing here knows which models a runner can run; it only knows
    what to ask for. The three files a model change touches are kept byte for
    byte, so Undo puts back the exact previous mapping instead of a re-serialised
    one (a saved value equal to a superseded default would otherwise be rewritten
    as today's default).
    """
    from .config import read_config, set_config
    from .inquiry import clear_route, routing, set_route

    action = body.get("action")
    if action == "undo":
        return undo(root)
    config = read_config(root)
    routes = routing(root)
    runner = config["runner"]
    if action == "save":
        runner = body.get("runner") or runner
        if runner not in RUNNERS:
            raise RemError(f"runner must be one of {', '.join(RUNNERS)}")
        pairs = [(key, model) for key, model in _levels(body)
                 if config["models"][key.rsplit(".", 1)[-1]] != model]
        if runner != config["runner"]:
            pairs.insert(0, ("runner", runner))
        new_routes, clear = _routes(body.get("routes")), _cleared(body.get("clear_routes"))
    elif action == "runner":
        # A level whose model cannot follow the new runner takes that runner's
        # default, and stage overrides go: "Codex" must mean every level, not most.
        if body.get("runner") not in RUNNERS:
            raise RemError(f"runner must be one of {', '.join(RUNNERS)}")
        runner = body["runner"]
        pairs = [("runner", runner), *((f"models.{level}", _follows(runner, config["models"][level], level))
                                       for level in LEVEL_MODELS)]
        new_routes, clear = {}, list(routes)
    elif action == "preset":
        pairs, new_routes, clear = _preset(body, config, routes, timeout=timeout)
        runner = pairs[0][1]
    else:
        raise RemError("Unknown model action: save, runner, preset or undo")
    before = _files(root)
    try:
        if pairs:
            config = set_config(root, [part for pair in pairs for part in pair])
        for stage in clear:
            clear_route(root, stage)
        for stage, model in new_routes.items():
            set_route(root, stage, runner, model)
        check_models(config, set(), routes={stage: {"runner": runner, "model": model}
                                            for stage, model in new_routes.items()}, timeout=timeout)
    except Exception:
        _put(before)
        raise
    _UNDO[str(root)] = before
    return {"mapping": {**mapping(read_config(root), routing(root)), "can_undo": True}, "can_undo": True}


def can_undo(root) -> bool:
    """Has a model changed in this reader since it started, so there is one thing to put back?"""
    return bool(_UNDO.get(str(root)))


def undo(root) -> dict:
    """Put back the exact files the last change replaced, or say there is nothing to undo."""
    from .config import read_config
    from .inquiry import routing

    before = _UNDO.pop(str(root), None)
    if before is None:
        raise RemError("Nothing to undo: no model has changed in this reader since it started. "
                       "`co rem config` shows the saved mapping")
    _put(before)
    return {"mapping": {**mapping(read_config(root), routing(root)), "can_undo": False}, "can_undo": False}


def _levels(body: dict) -> list[tuple[str, str]]:
    """The levels a save names, as `models.<level>` and its model, refused before anything is written."""
    levels = body.get("levels")
    if levels is None:
        return []
    if not isinstance(levels, dict) or set(levels) - set(LEVEL_MODELS):
        raise RemError("A model change names level1 to level4 or investigate")
    return [(f"models.{level}", _model_name(model)) for level, model in levels.items()]


def _routes(routes) -> dict:
    """A stage override per stage name, so a body cannot write a stage REM does not run."""
    if routes is None:
        return {}
    from .inquiry import ROUTABLE
    if not isinstance(routes, dict) or set(routes) - set(ROUTABLE):
        raise RemError(f"A stage override names one of {', '.join(ROUTABLE)}")
    return {stage: _model_name(model) for stage, model in routes.items()}


def _cleared(stages) -> list[str]:
    if stages is None:
        return []
    from .inquiry import ROUTABLE
    if not isinstance(stages, list) or set(stages) - set(ROUTABLE):
        raise RemError(f"A cleared override names one of {', '.join(ROUTABLE)}")
    return list(stages)


def _model_name(model) -> str:
    """One model id, never a command line or a path: it is written to config.yaml."""
    if not isinstance(model, str) or not model.strip() or len(model) > 200 or "\n" in model:
        raise RemError("A model name is one line of text")
    return model.strip()


def _follows(runner: str, model: str, level: str) -> str:
    """This level's model under a new runner: kept when it can follow, else that runner's default.

    A bare name (`gpt-6-luna`, `claude-sonnet-5-5`) is the previous runner's own
    catalogue name. Our loop routes a bare name by family to a provider the old
    runner never used, so moving to `coai` keeps only a default or a prefixed id
    and lets every other level fall back to co's default model.
    """
    provider = model_providers.provider_for(model)
    qualified = bool(provider and provider.qualified)
    if runner == "coai":
        return model if model == "default" or qualified else RUNNER_DEFAULT["coai"][level]
    if runner == "antigravity":
        # agy names its own models gemini-*; a Codex or Claude name means nothing to it.
        return model if model == "default" or model.startswith("gemini-") else RUNNER_DEFAULT[runner][level]
    return model if not qualified else RUNNER_DEFAULT[runner][level]


def _preset(body: dict, config: dict, routes: dict, *, timeout: float):
    """The two one-click switches: every level on one local model, or back to the cloud defaults."""
    name = body.get("name")
    if name == "ollama":
        model = _model_name(body.get("model")) if body.get("model") else _first_local(timeout=timeout)
        if not model.startswith("ollama/"):
            raise RemError("The local preset runs an ollama/<model> model")
        return ([("runner", "coai"), *((f"models.{level}", model) for level in LEVEL_MODELS)], {}, list(routes))
    if name == "cloud":
        return ([("runner", CLOUD["runner"]), *((f"models.{level}", model) for level, model in CLOUD["levels"].items())],
                {}, list(routes))
    raise RemError("The presets are ollama and cloud")


def _first_local(*, timeout: float) -> str:
    """The local model a one-click switch picks: the first Ollama has loaded, or why there is none."""
    provider = model_providers.BY_ID["ollama"]
    state = model_providers.state(provider, timeout=timeout)
    if not state.reachable:
        raise RemError(f"Ollama has no model to run: {_why(provider, state)}")
    if not state.models:
        raise RemError("Ollama lists no models. Pull one with `ollama pull <model>`, then try again")
    return "ollama/" + state.models[0]["id"]


def _files(root) -> dict[str, str | None]:
    """The three files a model change writes, exactly as they are now (None: it does not exist)."""
    from .config import EXPLICIT
    from .files import safe_path, state_path
    paths = [safe_path(root, "config.yaml"), state_path(root, EXPLICIT), state_path(root, "routing.json")]
    return {str(path): path.read_text(encoding="utf-8") if path.is_file() else None for path in paths}


def _put(files: dict[str, str | None]) -> None:
    """Write those files back unchanged; a file that did not exist is removed again."""
    from pathlib import Path
    from .files import atomic_write
    for name, text in files.items():
        path = Path(name)
        if text is None:
            path.unlink(missing_ok=True)
        else:
            atomic_write(path, text)
