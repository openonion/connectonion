"""Who pays for a model, and what the answer is worth (#3496 PR3)."""

import pytest

from connectonion import model_providers
from connectonion.rem import funding
from connectonion.rem.config import prepare, read_config
from connectonion.rem.models import survey


def _notebook(tmp_path):
    root = tmp_path / "rem"
    root.mkdir()
    prepare(root)
    return root


def _listed(monkeypatch):
    """Every provider answers, so `survey` classifies instead of saying it could not ask."""
    def state(provider, *, timeout=model_providers.DEFAULT_TIMEOUT):
        return model_providers.ProviderState(provider, model_providers.endpoint(provider), connected=True,
                                             reachable=True, models=[], detail="")
    monkeypatch.setattr(model_providers, "state", state)


def test_a_local_ollama_model_costs_nothing_and_a_cloud_one_names_the_plan():
    ollama = model_providers.BY_ID["ollama"]
    row = funding.for_provider(ollama)
    assert row["kind"] == "local" and row["pays"] == "this Mac"
    assert row["limit"] is None and row["balance_usd"] is None
    # The one thing a local row must not hide: `:cloud` models are not local.
    assert ":cloud" in row["unknown"] and "Ollama plan" in row["unknown"]


def test_an_own_key_says_it_cannot_read_a_balance_instead_of_showing_zero():
    row = funding.for_provider(model_providers.BY_ID["openai"])
    assert row["kind"] == "own-key" and row["pays"] == "your OpenAI key"
    assert row["limit"] is None and row["balance_usd"] is None
    assert row["unknown"] == funding.NO_BALANCE


def test_credits_read_the_balance_from_openonion_when_it_answers(monkeypatch):
    monkeypatch.setattr(funding, "_balance", lambda provider, *, timeout: 4.22)
    row = funding.for_provider(model_providers.BY_ID["co"], reachable=True)
    assert row["kind"] == "credits" and row["pays"] == "OpenOnion credits"
    assert row["balance_usd"] == 4.22 and row["unknown"] == ""


def test_credits_that_cannot_be_read_say_what_is_missing(monkeypatch):
    monkeypatch.setattr(funding, "_balance", lambda provider, *, timeout: None)
    row = funding.for_provider(model_providers.BY_ID["co"], reachable=True)
    assert row["balance_usd"] is None
    assert "connected OpenOnion key" in row["unknown"]


def test_the_codex_plan_reports_its_percentage_and_where_it_came_from():
    row = funding.for_runner({"runner": "codex"},
                             reading={"used_percent": 62, "resets_at": 1_800_000_000, "plan": "plus"})
    assert row["kind"] == "plan" and row["pays"] == "your Codex plan"
    assert row["limit"]["used_percent"] == 62
    assert row["limit"]["resets_at"] == 1_800_000_000
    assert row["limit"]["source"] and row["unknown"] == ""


def test_a_plan_with_no_reading_says_why_rather_than_guessing():
    claude = funding.for_runner({"runner": "claude"})
    assert claude["limit"] is None and "no per-session balance" in claude["unknown"]
    codex = funding.for_runner({"runner": "codex"})
    assert codex["limit"] is None and "no current reading" in codex["unknown"]


def test_survey_gives_every_provider_and_every_level_a_funding_source(tmp_path, monkeypatch):
    _listed(monkeypatch)
    monkeypatch.setattr(funding, "_balance", lambda provider, *, timeout: None)
    config = read_config(_notebook(tmp_path))
    config["runner"] = "codex"  # the plan a Codex notebook is on; the machine's own default is claude-code
    value = survey(config, reading=None)

    assert [row["provider"] for row in value["providers"]]
    assert all(row["funding"]["pays"] for row in value["providers"])
    assert value["runner_funding"]["pays"] == "your Codex plan"
    # A level says whose money it spends in words, never empty: "default" belongs to the runner's plan.
    assert all(level["pays"] for level in value["levels"])


@pytest.mark.parametrize("provider_id, model, pays", [("openai", "gpt-5", "your OpenAI key"),
                                                     ("co", "co/gemini-2.5-pro", "OpenOnion credits"),
                                                     ("ollama", "ollama/qwen", "this Mac")])
def test_a_level_names_the_funding_of_the_provider_its_model_names(provider_id, model, pays):
    row = funding.for_provider(model_providers.BY_ID[provider_id])
    assert funding.for_level(model, {"runner": "coai"}, {provider_id: row})["pays"] == pays


def test_a_bare_model_name_is_paid_by_the_runners_plan():
    row = funding.for_level("gpt-5", {"runner": "codex"}, {})
    assert row["kind"] == "plan" and row["pays"] == "your Codex plan"
