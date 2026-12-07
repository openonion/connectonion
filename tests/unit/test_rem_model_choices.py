"""The picker offers what the runner can run, and credits say what is left (#3664).

On 1.9.8a5 the Codex notebook's picker listed 67 raw Google ids (TTS and image
models among them) that every save then refused, and left out `gpt-6.1-sol`, the
model level 4 was running. OpenOnion's funding line said only "OpenOnion credits",
although `co status` could read the balance.
"""

import io
import json

from connectonion import model_providers
from connectonion.rem import funding, models
from connectonion.rem.config import LEVEL_MODELS, default_config

GOOGLE = ["gemini-3.8-flash", "gemini-2.5-flash-preview-tts", "imagen-4.0-generate-001",
          "text-embedding-004", "veo-3.0-generate-preview", "gemini-2.5-flash-image", "gemini-4-hydrogen"]
CODEX = ["gpt-6.1-terra", "gpt-6.1-sol", "gpt-6-luna"]


def _rows(**listed):
    """Provider rows as `survey` builds them, each holding the ids given for it."""
    rows = []
    for provider in model_providers.PROVIDERS:
        ids = listed.get(provider.id, [])
        rows.append({"provider": provider.id, "prefix": provider.prefix, "reachable": True,
                     "models": [{"id": name, "params": "", "quantization": "", "context": None} for name in ids]})
    return rows


def _config(runner, **levels):
    """A notebook on `runner`, its levels as a runner switch leaves them (models.RUNNER_DEFAULT)."""
    config = default_config()
    config["runner"] = runner
    config["models"] = {**models.RUNNER_DEFAULT[runner], **levels}
    return config


def _ids(choices):
    return [choice["id"] for choice in choices]


def test_a_codex_notebook_is_offered_codex_models_first_and_nothing_codex_cannot_run():
    rows = _rows(google=GOOGLE, ollama=["qwen3:8b"])
    ids = _ids(models.choices(_config("codex"), rows, catalogue=CODEX))
    assert ids[:3] == CODEX
    assert "gpt-6.1-sol" in ids
    assert not [name for name in ids if name.startswith(("ollama/", "co/")) or "gemini" in name]


def test_codex_unreachable_still_offers_the_models_the_notebook_runs():
    ids = _ids(models.choices(_config("codex"), _rows(), catalogue=[]))
    assert set(LEVEL_MODELS.values()) <= set(ids)


def test_a_claude_code_notebook_is_offered_claude_models_only():
    ids = _ids(models.choices(_config("claude-code", level1="claude-sonnet-5-5"), _rows(google=GOOGLE, ollama=["qwen3:8b"]),
                              catalogue=CODEX))
    assert ids and all(name.startswith("claude-") for name in ids)
    assert "claude-sonnet-5-5" in ids


def test_a_connectonion_notebook_is_offered_managed_models_first_then_text_models_only():
    rows = _rows(google=GOOGLE, ollama=["qwen3:8b"])
    choices = models.choices(_config("coai", level1="co/gemini-4-hydrogen"), rows, catalogue=CODEX)
    ids = _ids(choices)
    assert ids[0].startswith("co/") and "co/gemini-4-hydrogen" in ids
    assert "ollama/qwen3:8b" in ids and "gemini-3.8-flash" in ids
    for media in ("tts", "imagen", "embedding", "veo", "-image"):
        assert not [name for name in ids if media in name], media
    assert not [name for name in ids if name in CODEX]
    assert [choice for choice in choices if choice["own"]] and all(choice["id"].startswith("co/")
                                                                    for choice in choices if choice["own"])


def test_the_configured_model_is_always_offered_even_when_nothing_lists_it():
    ids = _ids(models.choices(_config("codex", level2="gpt-5.6-luna"), _rows(), catalogue=CODEX))
    assert "gpt-5.6-luna" in ids


def test_survey_hands_the_sheet_its_choices(monkeypatch):
    def state(provider, *, timeout=model_providers.DEFAULT_TIMEOUT):
        rows = [{"id": name, "params": "", "quantization": "", "context": None} for name in GOOGLE] \
            if provider.id == "google" else []
        return model_providers.ProviderState(provider, model_providers.endpoint(provider), connected=True,
                                             reachable=True, models=rows)
    monkeypatch.setattr(model_providers, "state", state)
    monkeypatch.setattr(funding, "_balance", lambda provider, *, timeout: None)
    monkeypatch.setattr(models, "_codex_catalogue", lambda: CODEX)
    reply = models.survey(_config("codex"))
    assert _ids(reply["choices"])[:3] == CODEX


def test_credits_read_the_key_from_the_selected_env_file_like_co_status(monkeypatch):
    """`co status` resolves the key from the selected env file; the process environment may not carry it."""
    monkeypatch.delenv("OPENONION_API_KEY", raising=False)
    monkeypatch.setattr(model_providers, "_key", lambda provider: "from-the-env-file")
    seen = {}

    def urlopen(request, timeout):
        seen["auth"] = request.headers.get("Authorization")
        return io.BytesIO(json.dumps({"balance_usd": 4.2234}).encode())
    monkeypatch.setattr(funding.urllib.request, "urlopen", urlopen)
    assert funding._balance(model_providers.BY_ID["co"], timeout=1) == 4.22
    assert seen["auth"] == "Bearer from-the-env-file"
