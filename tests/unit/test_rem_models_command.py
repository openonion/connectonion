"""`co rem config models`: what REM can reach, where each provider answers, and how to connect it (#3496)."""

import json

from typer.testing import CliRunner

from connectonion import model_providers
from connectonion.cli.main import app
from connectonion.rem.config import prepare

runner = CliRunner()


def _rem(root, *args):
    return runner.invoke(app, ["rem", "--root", str(root), "--json", *args])


def _notebook(tmp_path):
    root = tmp_path / "rem"
    root.mkdir()
    prepare(root)
    return root


def _answer(monkeypatch, *, ids=("deepseek-v4.1-flash:cloud",), reachable="ollama"):
    """The named provider answers with `ids`; every other one is not connected."""
    def state(provider, *, timeout=model_providers.DEFAULT_TIMEOUT):
        if provider.id != reachable:
            return model_providers.ProviderState(provider, model_providers.endpoint(provider), connected=False,
                                                 reachable=False, reason="not-connected")
        models = [{"id": name, "params": "", "quantization": "", "context": None} for name in ids]
        return model_providers.ProviderState(provider, model_providers.endpoint(provider), connected=True,
                                             reachable=True, models=models)
    monkeypatch.setattr(model_providers, "state", state)


def test_models_lists_a_reachable_provider_its_endpoint_and_what_it_holds(tmp_path, monkeypatch):
    _answer(monkeypatch)
    root = _notebook(tmp_path)
    result = _rem(root, "config", "models")
    assert result.exit_code == 0, result.output
    ollama = next(row for row in json.loads(result.output)["data"]["providers"] if row["provider"] == "ollama")
    assert ollama["reachable"] and ollama["endpoint"] == "http://localhost:11434/v1"
    assert [model["id"] for model in ollama["models"]] == ["deepseek-v4.1-flash:cloud"]


def test_models_gives_the_one_command_that_connects_an_unconnected_provider(tmp_path, monkeypatch):
    _answer(monkeypatch, reachable="none")
    root = _notebook(tmp_path)
    rows = {row["provider"]: row for row in json.loads(_rem(root, "config", "models").output)["data"]["providers"]}
    assert rows["ollama"]["reachable"] is False and rows["ollama"]["endpoint"] == "http://localhost:11434/v1"
    assert rows["openai"]["connect_command"] == "co env set OPENAI_API_KEY <key>"
    assert rows["co"]["connect_command"] == "co auth"


def test_models_plain_output_names_the_endpoint_and_the_fix(tmp_path, monkeypatch):
    _answer(monkeypatch, reachable="none")
    root = _notebook(tmp_path)
    plain = runner.invoke(app, ["rem", "--root", str(root), "config", "models"]).output
    assert "http://localhost:11434/v1" in plain
    assert "ollama serve" in plain
    assert "co env set OPENAI_API_KEY" in plain


def test_json_is_the_contract_a_ui_reads_without_parsing_prose(tmp_path, monkeypatch):
    """PR 2 draws this straight from the payload: provider, endpoint, reachable, models, connect_command."""
    _answer(monkeypatch)
    root = _notebook(tmp_path)
    data = json.loads(_rem(root, "config", "models").output)["data"]
    ollama = next(row for row in data["providers"] if row["provider"] == "ollama")
    assert set(ollama) >= {"provider", "endpoint", "reachable", "models", "connect_command"}
    assert ollama["connect_command"] == ""
    assert ollama["models"] == [{"id": "deepseek-v4.1-flash:cloud", "params": "", "quantization": "", "context": None}]


def test_json_says_which_command_connects_each_provider_it_could_not_reach(tmp_path, monkeypatch):
    _answer(monkeypatch, reachable="none")
    root = _notebook(tmp_path)
    rows = {row["provider"]: row for row in json.loads(_rem(root, "config", "models").output)["data"]["providers"]}
    assert rows["openai"]["connect_command"] == "co env set OPENAI_API_KEY <key>"
    assert rows["ollama"]["connect_command"] == "ollama serve"
    assert all(row["models"] == [] for row in rows.values())


def test_json_after_the_command_prints_the_same_document(tmp_path, monkeypatch):
    """`co rem config models --json` is how people type it; the flag lives before the command too."""
    _answer(monkeypatch)
    root = _notebook(tmp_path)
    result = runner.invoke(app, ["rem", "--root", str(root), "config", "models", "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)["data"]
    assert [row["provider"] for row in data["providers"]][:2] == ["ollama", "co"]
