"""Settings → Models: one mapping, saved atomically, undone exactly (#3496 PR 2)."""

import asyncio
import json
from urllib.parse import urlencode

import pytest

from connectonion import model_providers
from connectonion.network.host import rem_http
from connectonion.rem import models
from connectonion.rem.config import LEVEL_MODELS, default_config, prepare, read_config
from connectonion.rem.files import state_path
from connectonion.rem.inquiry import routing, set_route


def _notebook(tmp_path):
    root = tmp_path / "rem"
    prepare(root)
    return root


def _listed(monkeypatch, ids=("deepseek-v4.1-flash:cloud", "qwen3.5-9b-wiki128k:latest")):
    """Every provider answers with what the models are asked about, unless a test says otherwise."""
    def state(provider, *, timeout=model_providers.DEFAULT_TIMEOUT):
        rows = [{"id": name, "params": "", "quantization": "", "context": None} for name in ids] \
            if provider.id == "ollama" else []
        return model_providers.ProviderState(provider, model_providers.endpoint(provider), connected=True,
                                             reachable=True, models=rows,
                                             detail="managed" if provider.id == "co" else "")
    monkeypatch.setattr(model_providers, "state", state)


def _bytes(root):
    return (root / "config.yaml").read_bytes()


def test_the_mapping_the_sheet_draws_is_the_saved_config_with_its_routes(tmp_path):
    root = _notebook(tmp_path)
    value = models.mapping(read_config(root), {"translate": {"runner": "coai", "model": "ollama/deepseek-v4.1-flash:cloud"}})
    assert value["runner"] in ("codex", "claude-code")
    assert [row["level"] for row in value["levels"]] == ["level 1", "level 2", "level 3", "level 4", "investigate"]
    assert {runner["id"] for runner in value["runners"]} == {"codex", "claude-code", "antigravity", "coai"}
    assert [runner["local"] for runner in value["runners"]] == [False, False, False, True]
    assert value["routes"] == {"translate": {"model": "ollama/deepseek-v4.1-flash:cloud", "run_on": "ollama/deepseek-v4.1-flash:cloud"}}
    assert value["cloud"] == {"runner": "codex", "levels": dict(LEVEL_MODELS)}
    assert value["levels"][0]["stages"][:2] == ["tag", "tag-node"]


def test_use_ollama_for_every_level_switches_the_runner_too(tmp_path, monkeypatch):
    _listed(monkeypatch)
    root = _notebook(tmp_path)
    set_route(root, "translate", "codex", "gpt-6.1-terra")
    reply = models.apply(root, {"action": "preset", "name": "ollama", "model": "ollama/deepseek-v4.1-flash:cloud"})
    config = read_config(root)
    assert config["runner"] == "coai"
    assert set(config["models"].values()) == {"ollama/deepseek-v4.1-flash:cloud"}
    assert routing(root) == {}  # "every level" means every level: an override would speak for one stage
    assert reply["can_undo"] and reply["mapping"]["levels"][0]["run_on"] == "ollama/deepseek-v4.1-flash:cloud"


def test_undo_puts_back_the_exact_previous_file(tmp_path, monkeypatch):
    _listed(monkeypatch)
    root = _notebook(tmp_path)
    set_route(root, "translate", "codex", "gpt-6.1-terra")
    config_before, routing_before = _bytes(root), state_path(root, "routing.json").read_bytes()
    models.apply(root, {"action": "preset", "name": "ollama", "model": "ollama/qwen3.5-9b-wiki128k:latest"})
    assert _bytes(root) != config_before
    models.apply(root, {"action": "undo"})
    assert _bytes(root) == config_before
    assert state_path(root, "routing.json").read_bytes() == routing_before
    assert read_config(root)["runner"] in ("codex", "claude-code")
    assert models.can_undo(root) is False


def test_the_cloud_preset_restores_the_cloud_defaults(tmp_path, monkeypatch):
    _listed(monkeypatch)
    root = _notebook(tmp_path)
    models.apply(root, {"action": "preset", "name": "ollama", "model": "ollama/qwen3.5-9b-wiki128k:latest"})
    reply = models.apply(root, {"action": "preset", "name": "cloud"})
    config = read_config(root)
    assert config["runner"] == "codex"
    assert config["models"] == LEVEL_MODELS
    assert reply["mapping"]["levels"][3]["run_on"] == "codex · gpt-6.1-sol"


def test_switching_to_codex_moves_every_local_level_to_its_default(tmp_path, monkeypatch):
    _listed(monkeypatch)
    root = _notebook(tmp_path)
    models.apply(root, {"action": "preset", "name": "ollama", "model": "ollama/qwen3.5-9b-wiki128k:latest"})
    models.apply(root, {"action": "runner", "runner": "codex"})
    config = read_config(root)
    assert config["runner"] == "codex" and config["models"] == LEVEL_MODELS


def test_switching_to_connectonion_does_not_leave_codex_names_it_cannot_run(tmp_path, monkeypatch):
    _listed(monkeypatch)
    root = _notebook(tmp_path)
    models.apply(root, {"action": "runner", "runner": "coai"})
    config = read_config(root)
    assert config["runner"] == "coai"
    assert set(config["models"].values()) == {"default"}


def test_one_stage_can_carry_its_own_model(tmp_path, monkeypatch):
    _listed(monkeypatch)
    root = _notebook(tmp_path)
    reply = models.apply(root, {"action": "save", "runner": "coai",
                                "routes": {"translate": "ollama/qwen3.5-9b-wiki128k:latest"}})
    assert routing(root)["translate"] == {"runner": "coai", "model": "ollama/qwen3.5-9b-wiki128k:latest"}
    assert reply["mapping"]["routes"]["translate"]["model"] == "ollama/qwen3.5-9b-wiki128k:latest"
    models.apply(root, {"action": "save", "clear_routes": ["translate"]})
    assert routing(root) == {}


def test_a_stage_override_the_runner_cannot_run_is_refused_and_rolled_back(tmp_path, monkeypatch):
    _listed(monkeypatch)
    root = _notebook(tmp_path)
    set_route(root, "plan", "codex", "gpt-6.1-terra")
    before = _bytes(root), state_path(root, "routing.json").read_bytes()
    with pytest.raises(models.RemError, match="only runner coai"):
        models.apply(root, {"action": "save", "routes": {"translate": "ollama/qwen3.5-9b-wiki128k:latest"}})
    assert (_bytes(root), state_path(root, "routing.json").read_bytes()) == before
    assert models.can_undo(root) is False


def test_a_model_the_runner_cannot_run_is_refused_and_nothing_is_written(tmp_path):
    root = _notebook(tmp_path)
    before = _bytes(root)
    with pytest.raises(models.RemError, match="only runner coai"):
        models.apply(root, {"action": "save", "levels": {"level1": "ollama/qwen3"}})
    assert _bytes(root) == before and not models.can_undo(root)


@pytest.mark.parametrize("body", [
    {"action": "wat"}, {"action": "save", "levels": {"level5": "x"}},
    {"action": "save", "routes": {"nonsense": "x"}}, {"action": "save", "levels": {"level1": "a\nb"}},
    {"action": "runner", "runner": "gpt"}, {"action": "preset", "name": "local"},
])
def test_a_body_that_names_something_rem_does_not_run_is_refused(tmp_path, body):
    root = _notebook(tmp_path)
    with pytest.raises(models.RemError):
        models.apply(root, body)


def test_undo_with_nothing_to_undo_says_so(tmp_path):
    root = _notebook(tmp_path)
    with pytest.raises(models.RemError, match="Nothing to undo"):
        models.apply(root, {"action": "undo"})


def request(root, path, *, method="GET", payload=None):
    scope = {"type": "http", "method": method, "path": path, "client": ("127.0.0.1", 10),
             "headers": [[b"host", b"localhost:8123"], [b"content-type", b"application/json"],
                         [b"cookie", b"co_rem=reader-test-token"]], "query_string": urlencode({}).encode()}
    sent = []

    async def receive():
        return {"body": json.dumps(payload or {}).encode(), "more_body": False}

    async def send(message):
        sent.append(message)

    asyncio.run(rem_http.handle_rem_http(scope, receive, send, {"rem_root": root, "identity_dir": root.parent}))
    return sent[0]["status"], json.loads(sent[1]["body"])


def test_the_route_serves_the_cli_document_and_saves_through_it(tmp_path, monkeypatch):
    _listed(monkeypatch)
    root = _notebook(tmp_path)
    monkeypatch.setattr("connectonion.rem.live_host.reader_token", lambda directory: "reader-test-token")
    status, payload = request(root, "/rem/models")
    assert status == 200 and payload["can_undo"] is False
    assert {row["provider"] for row in payload["providers"]} >= {"ollama", "openai"}
    assert payload["providers"][0]["prefix"] == "ollama/"
    status, reply = request(root, "/rem/models", method="POST",
                            payload={"action": "preset", "name": "ollama", "model": "ollama/deepseek-v4.1-flash:cloud"})
    assert status == 200 and reply["can_undo"] is True
    status, reply = request(root, "/rem/models", method="POST", payload={"action": "undo"})
    assert status == 200 and reply["can_undo"] is False
    assert read_config(root)["runner"] in ("codex", "claude-code")


def test_a_refusal_reaches_the_sheet_as_its_own_words(tmp_path):
    root = _notebook(tmp_path)
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr("connectonion.rem.live_host.reader_token", lambda directory: "reader-test-token")
    try:
        status, reply = request(root, "/rem/models", method="POST",
                                payload={"action": "save", "levels": {"level1": "ollama/qwen3"}})
    finally:
        monkeypatch.undo()
    assert status == 409 and "only runner coai" in reply["error"]


def test_the_page_carries_the_mapping_so_a_snapshot_can_show_it(tmp_path):
    from connectonion.rem.reader import snapshot
    root = _notebook(tmp_path)
    page = snapshot(root, local=True)
    assert page["models"]["levels"][2]["model"] == read_config(root)["models"]["level3"]
    assert page["models"]["can_undo"] is False
    shared = snapshot(root, local=False)
    assert "models" not in shared  # a shared page says nothing about this machine's models
