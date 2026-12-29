"""A value saved with `co env set NAME value --secret` reaches the command that needs it.

`co env set --help` shows `co env set GITHUB_TOKEN ghp_... --secret`, and the
encrypted store worked: `co env get` opened it. Nothing else did. Every command
read os.environ, which holds the process and keys.env and never the store, so a
key saved exactly as the help shows was "not set" to the command it was for.
The first commands to say "save it with --secret" (co linear, co canny) each
grew a private copy of `co env get`'s lookup to work around that.
"""

import pytest

from connectonion import address, secret_store
from connectonion.environment import setting

PHRASE = "legal winner thank year wave sausage worth useful legal winner thank yellow"


@pytest.fixture
def co_dir(tmp_path, monkeypatch):
    keys = tmp_path / "keys"
    keys.mkdir()
    (keys / "agent.key").write_bytes(bytes(address.recover(PHRASE)["signing_key"]))
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path))
    monkeypatch.delenv("DEMO_API_KEY", raising=False)
    return tmp_path


def test_a_value_saved_with_secret_is_found(co_dir):
    secret_store.put(co_dir, "DEMO_API_KEY", "from-the-store")

    assert setting("DEMO_API_KEY") == "from-the-store"


def test_the_process_still_wins(co_dir, monkeypatch):
    secret_store.put(co_dir, "DEMO_API_KEY", "from-the-store")
    monkeypatch.setenv("DEMO_API_KEY", "from-the-shell")

    assert setting("DEMO_API_KEY") == "from-the-shell"


def test_a_name_saved_nowhere_is_none(co_dir):
    assert setting("DEMO_API_KEY") is None


def test_a_stored_value_that_will_not_open_says_so(co_dir):
    secret_store.put(co_dir, "DEMO_API_KEY", "from-the-store")
    (co_dir / "keys" / "agent.key").write_bytes(bytes(address.recover(
        "letter advice cage absurd amount doctor acoustic avoid letter advice cage above")["signing_key"]))

    with pytest.raises(secret_store.Undecryptable):
        setting("DEMO_API_KEY")


@pytest.mark.parametrize("platform, names", [
    ("telegram", ["TELEGRAM_BOT_TOKEN"]),
    ("discord", ["DISCORD_BOT_TOKEN"]),
    ("discord", ["DISCORD_USER_TOKEN"]),
    ("feishu", ["FEISHU_APP_ID", "FEISHU_APP_SECRET"]),
    ("lark", ["LARK_APP_ID", "LARK_APP_SECRET"]),
])
def test_a_chat_platform_finds_its_saved_secrets(co_dir, monkeypatch, platform, names):
    from connectonion.inbox import provider

    for name in names:
        monkeypatch.delenv(name, raising=False)
    assert provider(platform).missing()

    for name in names:
        secret_store.put(co_dir, name, "from-the-store")

    assert provider(platform).missing() == []


def test_a_telegram_message_goes_out_with_the_saved_token(co_dir, monkeypatch):
    from connectonion.useful_tools import telegram

    asked = []
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.setattr(telegram.requests, "post",
                        lambda url, **_: asked.append(url) or type("R", (), {
                            "status_code": 200, "json": lambda self: {"ok": True, "result": {"message_id": 7}}})())
    secret_store.put(co_dir, "TELEGRAM_BOT_TOKEN", "from-the-store")

    assert telegram.send_telegram("42", "hello")["success"]
    assert "/botfrom-the-store/" in asked[0]


@pytest.mark.parametrize("model, name", [
    ("gpt-5", "OPENAI_API_KEY"),
    ("claude-sonnet-4-5", "ANTHROPIC_API_KEY"),
    ("gemini-2.5-pro", "GEMINI_API_KEY"),
    ("groq/llama-3.3-70b", "GROQ_API_KEY"),
    ("grok/grok-4", "XAI_API_KEY"),
    ("openrouter/openai/gpt-5", "OPENROUTER_API_KEY"),
    ("mistral/mistral-large", "MISTRAL_API_KEY"),
])
def test_a_model_runs_on_its_saved_key_and_the_host_says_which(co_dir, monkeypatch, model, name):
    from connectonion.core.llm import create_llm
    from connectonion.network.host.server import _model_key_source

    for variable in (name, "GOOGLE_API_KEY"):
        monkeypatch.delenv(variable, raising=False)
    secret_store.put(co_dir, name, "from-the-store")

    llm = create_llm(model)

    assert llm.api_key == "from-the-store"
    assert _model_key_source(llm) == f"{name}, saved with co env set --secret"


def test_a_recording_is_transcribed_with_the_saved_key(co_dir, monkeypatch):
    from connectonion.transcribe import _get_api_key

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    secret_store.put(co_dir, "GEMINI_API_KEY", "from-the-store")

    assert _get_api_key("gemini-2.5-flash") == "from-the-store"
