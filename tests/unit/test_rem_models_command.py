"""`co rem models`: what REM can reach, where each provider answers, and how to connect it (#3496)."""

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
        models = [{"id": name, "parameters": "", "quantization": "", "context": None} for name in ids]
        return model_providers.ProviderState(provider, model_providers.endpoint(provider), connected=True,
                                             reachable=True, models=models)
    monkeypatch.setattr(model_providers, "state", state)


def test_models_lists_a_reachable_provider_its_endpoint_and_what_it_holds(tmp_path, monkeypatch):
    _answer(monkeypatch)
    root = _notebook(tmp_path)
    result = _rem(root, "models")
    assert result.exit_code == 0, result.output
    ollama = next(row for row in json.loads(result.output)["data"]["providers"] if row["provider"] == "ollama")
    assert ollama["reachable"] and ollama["endpoint"] == "http://localhost:11434/v1"
    assert [model["id"] for model in ollama["models"]] == ["deepseek-v4.1-flash:cloud"]


def test_models_gives_the_one_command_that_connects_an_unconnected_provider(tmp_path, monkeypatch):
    _answer(monkeypatch, reachable="none")
    root = _notebook(tmp_path)
    rows = {row["provider"]: row for row in json.loads(_rem(root, "models").output)["data"]["providers"]}
    assert rows["ollama"]["reachable"] is False and rows["ollama"]["endpoint"] == "http://localhost:11434/v1"
    assert rows["openai"]["connect"] == "co env set OPENAI_API_KEY <key>"
    assert rows["co"]["connect"] == "co auth"


def test_models_plain_output_names_the_endpoint_and_the_fix(tmp_path, monkeypatch):
    _answer(monkeypatch, reachable="none")
    root = _notebook(tmp_path)
    plain = runner.invoke(app, ["rem", "--root", str(root), "models"]).output
    assert "http://localhost:11434/v1" in plain
    assert "ollama serve" in plain
    assert "co env set OPENAI_API_KEY" in plain
