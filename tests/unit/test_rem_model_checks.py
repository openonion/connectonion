"""A model refused when it is saved, not at 01:00 (#3496)."""

import json

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import model_providers
from connectonion.cli.main import app
from connectonion.rem.config import prepare, read_config

runner = CliRunner()


def _rem(root, *args):
    return runner.invoke(app, ["rem", "--root", str(root), "--json", *args])


def _notebook(tmp_path):
    root = tmp_path / "rem"
    root.mkdir()
    prepare(root)
    return root


def _no_tier(monkeypatch):
    """The tier check calls a model; these tests are about the provider list."""
    monkeypatch.setattr("connectonion.rem.tier.check_and_record", lambda *args, **kwargs: {"tier": "agent"})


def _listed(monkeypatch, ids=("deepseek-v4.1-flash:cloud",)):
    """Every provider answers with these models."""
    def state(provider, *, timeout=model_providers.DEFAULT_TIMEOUT):
        models = [{"id": name, "parameters": "", "quantization": "", "context": None} for name in ids]
        return model_providers.ProviderState(provider, model_providers.endpoint(provider), connected=True,
                                             reachable=True, models=models,
                                             detail="managed" if provider.id == "co" else "")
    monkeypatch.setattr(model_providers, "state", state)


def test_a_provider_qualified_model_is_refused_while_the_runner_is_codex(tmp_path, monkeypatch):
    """`ollama/x` under runner codex cannot run, and used to fail in the night; the fix is both keys."""
    _no_tier(monkeypatch)
    root = _notebook(tmp_path)
    before = read_config(root)["models"]["level1"]
    result = _rem(root, "config", "set", "models.level1", "ollama/deepseek-v4.1-flash:cloud")
    assert result.exit_code != 0
    assert "only runner coai" in result.output
    assert "co rem config set runner coai models.level1 ollama/deepseek-v4.1-flash:cloud" in result.output
    assert read_config(root)["models"]["level1"] == before


def test_the_same_command_saves_when_it_switches_the_runner_too(tmp_path, monkeypatch):
    _listed(monkeypatch)
    _no_tier(monkeypatch)
    root = _notebook(tmp_path)
    result = _rem(root, "config", "set", "runner", "coai",
                  "models.level1", "ollama/deepseek-v4.1-flash:cloud", "models.level4", "co/gemini-3.8-flash")
    assert result.exit_code == 0, result.output
    config = read_config(root)
    assert config["models"]["level1"] == "ollama/deepseek-v4.1-flash:cloud"
    assert config["models"]["level4"] == "co/gemini-3.8-flash"


def test_a_dead_ollama_base_url_is_refused_and_names_the_variable_and_the_command(tmp_path, monkeypatch):
    _no_tier(monkeypatch)

    def refused(url, headers=None, timeout=None, follow_redirects=True):
        raise httpx.ConnectError("connection refused")
    monkeypatch.setattr(httpx, "get", refused)
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:9/v1")
    root = _notebook(tmp_path)
    result = _rem(root, "config", "set", "runner", "coai", "models.level1", "ollama/qwen3")
    assert result.exit_code != 0
    assert "OLLAMA_BASE_URL" in result.output and "ollama serve" in result.output
    assert "http://127.0.0.1:9/v1" in result.output


def test_a_model_the_provider_does_not_list_is_refused_with_the_pull_command(tmp_path, monkeypatch):
    _listed(monkeypatch, ids=("qwen3.5-9b-wiki128k:latest",))
    _no_tier(monkeypatch)
    root = _notebook(tmp_path)
    result = _rem(root, "config", "set", "runner", "coai", "models.level1", "ollama/not-there")
    assert result.exit_code != 0
    assert "does not list not-there" in result.output
    assert "ollama pull not-there" in result.output


def test_no_check_saves_a_model_without_asking_any_provider(tmp_path, monkeypatch):
    def never(provider, *, timeout=None):
        pytest.fail("--no-check asked a provider")
    monkeypatch.setattr(model_providers, "state", never)
    root = _notebook(tmp_path)
    result = _rem(root, "config", "set", "runner", "coai", "models.level1", "ollama/anything", "--no-check")
    assert result.exit_code == 0, result.output
    assert read_config(root)["models"]["level1"] == "ollama/anything"


def test_each_level_keeps_its_own_provider(tmp_path, monkeypatch):
    _listed(monkeypatch)
    _no_tier(monkeypatch)
    root = _notebook(tmp_path)
    assert _rem(root, "config", "set", "runner", "coai",
                "models.level1", "ollama/deepseek-v4.1-flash:cloud",
                "models.investigate", "co/gemini-3.8-flash").exit_code == 0
    config = read_config(root)
    assert config["models"]["level1"] == "ollama/deepseek-v4.1-flash:cloud"
    assert config["models"]["investigate"] == "co/gemini-3.8-flash"


def test_status_shows_the_provider_before_each_level_s_model(tmp_path, monkeypatch):
    _listed(monkeypatch)
    _no_tier(monkeypatch)
    root = _notebook(tmp_path)
    _rem(root, "config", "set", "runner", "coai", "models.level1", "ollama/deepseek-v4.1-flash:cloud")
    data = json.loads(_rem(root, "status").output)["data"]
    level1 = next(line for line in data["models"] if line.startswith("level 1"))
    assert level1.startswith("level 1 ollama/deepseek-v4.1-flash:cloud at medium")


def test_a_codex_notebook_still_says_codex_and_saves_without_asking_anyone(tmp_path, monkeypatch):
    """Acceptance 7: a notebook that never names a provider behaves exactly as today."""
    _no_tier(monkeypatch)

    def never(provider, *, timeout=None):
        pytest.fail("a Codex model name was sent to a provider")
    monkeypatch.setattr(model_providers, "state", never)
    root = _notebook(tmp_path)
    assert _rem(root, "config", "set", "runner", "codex", "models.level3", "gpt-6.1-sol").exit_code == 0
    data = json.loads(_rem(root, "status").output)["data"]
    assert any(line.startswith("level 3 codex · gpt-6.1-sol at") for line in data["models"])
