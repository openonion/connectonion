"""`co rem config models` as a small card: every provider, its endpoint, and what each level runs on (#3496).

The same layout as the status card (rem_status.py) and no more: a row per
provider, its models under it, the one command that connects a provider that
did not answer, then the levels. The point of the command is the line a person
cannot get anywhere else — that Ollama is reachable here, with these models,
and that a provider-qualified model needs runner coai.
"""

from . import rem_look
from .rem_look import highlight


def card(value: dict, spell) -> str:
    """The survey as markup (plain text is the same markup read without its styles)."""
    lines = [rem_look.section("Provider", "endpoint")]
    for row in value["providers"]:
        lines += _provider(row, spell)
    lines += ["", rem_look.section("Levels", "provider · model at effort")]
    for row in value["levels"]:
        lines.append(rem_look.row(row["level"], f"{row['run_on']} at {row['effort']} · {row['pays']}"))
    lines += ["", rem_look.section("Funding", "whose money, and what is left of it")]
    lines += _runner_funding(value["runner_funding"])
    lines += ["", highlight(value["note"]),
              rem_look.follow(highlight(spell(["config", "set", "runner", "coai",
                                                "models.level1", "ollama/<model>"])))]
    return "\n".join([*lines, ""])


def _provider(row: dict, spell) -> list[str]:
    """One provider, the models it holds, and the fix under it when it did not answer."""
    mark = rem_look.FINE if row["reachable"] else rem_look.BROKEN
    lines = [rem_look.row(row["provider"], f"{row['endpoint']} · {_state(row)} · {row['funding']['pays']}", mark=mark)]
    if not row["reachable"]:
        return lines + [rem_look.follow(highlight(row["connect_command"]))]
    return lines + [rem_look.follow(_model(model), glyph="") for model in row["models"]]


def _state(row: dict) -> str:
    if not row["connected"]:
        return "not connected"
    if row["detail"] == "managed":
        return "connected, managed catalogue"
    if row["reachable"]:
        count = len(row["models"])
        return f"{count} model{'s' if count != 1 else ''}" if count else "no models loaded"
    return {"auth": "the key was refused", "http": f"no list ({row['detail']})"}.get(
        row["reason"], f"no answer ({row['detail']})" if row["detail"] else "no answer")


def _model(model: dict) -> str:
    """One model with the facts Ollama publishes: size, quantisation, context."""
    facts = [fact for fact in (model["params"], model["quantization"]) if fact]
    if model["context"]:
        facts.append(f"{_context(model['context'])} ctx")
    return model["id"] + (f"  {' · '.join(facts)}" if facts else "")


def _context(tokens: int) -> str:
    """A context window a person reads at a glance: 262k, 1M."""
    if tokens >= 1_000_000:
        return f"{round(tokens / 1_000_000, 1):g}M"
    return f"{round(tokens / 1000)}k"


def _runner_funding(funding: dict) -> list[str]:
    """The runner's plan: a percentage when it reports one, its own reason when it does not."""
    limit = funding.get("limit")
    if limit:
        line = f"{funding['pays']} · {limit['used_percent']}% used"
        return [rem_look.row("plan", line)]
    unknown = funding.get("unknown") or ""
    return [rem_look.row("plan", funding["pays"])] + ([rem_look.follow(highlight(unknown))] if unknown else [])
