"""Who pays for a model (#3496 PR3).

`co rem config models` could say which provider a level runs on and whether it answers;
it could not say whose money that model spends or how much of it is left. That is
the question in front of every switch: a local Ollama model costs nothing, a
`:cloud` one bills an Ollama plan, `co/` spends OpenOnion credits, and an
`OPENAI_API_KEY` bills a project key whose remaining balance OpenAI does not
publish to it.

So each funding source says what it can and, where it cannot, says that instead
of inventing a number. Two are readable here:

- OpenOnion credits, from `GET /api/v1/auth/me` (`balance_usd`) with the key the
  provider is already using;
- the runner's own plan, through `rem.quota.read` — Codex reports used percent and
  the reset time without starting a model turn.

Everything else is a classification, not a measurement, and `unknown` carries the
reason.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from ..model_providers import Provider

# How a provider's bill arrives, and what a person calls it.
_NAMES = {"openai": "OpenAI", "anthropic": "Anthropic", "google": "Google", "groq": "Groq",
          "openrouter": "OpenRouter", "grok": "xAI", "mistral": "Mistral", "co": "OpenOnion"}

NO_BALANCE = ("a project key has no balance endpoint; the provider bills the key and REM can only name it")


def for_provider(provider: Provider, *, reachable: bool = False, timeout: float = 3.0) -> dict:
    """The funding behind one provider: local, credits, or the owner's own key."""
    if provider.id == "ollama":
        return {"kind": "local", "pays": "this Mac",
                "limit": None, "balance_usd": None,
                "unknown": "a model named :cloud runs on Ollama's service and bills to your Ollama plan, "
                           "which publishes no balance"}
    if provider.id == "co":
        balance = _balance(provider, timeout=timeout) if reachable else None
        return {"kind": "credits", "pays": "OpenOnion credits", "limit": None, "balance_usd": balance,
                "unknown": "" if balance is not None else "the balance needs a connected OpenOnion key"}
    name = _NAMES.get(provider.id, provider.id)
    return {"kind": "own-key", "pays": f"your {name} key", "limit": None, "balance_usd": None,
            "unknown": NO_BALANCE}


def for_runner(config: dict, *, reading: dict | None = None) -> dict:
    """The funding behind the runner itself: a plan, or whatever each level names."""
    runner = config.get("runner") or "codex"
    if runner == "codex":
        return _plan("your Codex plan", reading, "Codex reports its rate limits when it can be started outside "
                                                 "the sandbox; no current reading was available")
    if runner == "antigravity":
        return _plan("your Antigravity plan", None,
                     "Antigravity runs on your own Google account and publishes no per-session balance")
    if runner.startswith("claude"):
        return _plan("your Claude Code plan", None,
                     "Claude Code runs on your own subscription and publishes no per-session balance")
    return {"kind": "levels", "pays": "whatever each level names", "limit": None, "balance_usd": None,
            "unknown": ""}


def for_level(model: str, config: dict, providers: dict[str, dict]) -> dict:
    """Which funding a configured level spends, by the provider its model names."""
    from ..model_providers import provider_for
    provider = provider_for(model)
    # Only runner coai spends a provider's key. Codex and Claude Code run on their own plan even when the
    # model's name looks like OpenAI's or Anthropic's: `gpt-5` under Codex is the plan, not OPENAI_API_KEY.
    if provider is not None and config.get("runner") == "coai":
        return providers[provider.id]
    return for_runner(config)


def _plan(pays: str, reading: dict | None, unknown: str) -> dict:
    limit = None
    if reading and "used_percent" in reading:
        limit = {"used_percent": reading["used_percent"], "resets_at": reading.get("resets_at"),
                 "source": "the runner's own rate-limit report"}
        unknown = ""
    return {"kind": "plan", "pays": pays, "limit": limit, "balance_usd": None, "unknown": unknown}


def _balance(provider: Provider, *, timeout: float) -> float | None:
    """`balance_usd` from OpenOnion's own endpoint, or None when it cannot be read."""
    # The key from the selected env file, as `co status` resolves it: the Host's process environment
    # often does not carry it, and reading only os.environ left the balance blank (#3664).
    from .. import model_providers
    key = model_providers._key(provider)
    if not key:
        return None
    from ..backend import backend_url   # the one place the origin is decided, so a staging or local backend is honoured
    root = (provider.base_url or backend_url()).rstrip("/")
    request = urllib.request.Request(f"{root}/api/v1/auth/me", headers={"Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            value = json.loads(response.read().decode("utf-8") or "{}").get("balance_usd")
    except (urllib.error.URLError, OSError, ValueError):
        return None
    return round(float(value), 2) if isinstance(value, (int, float)) else None
