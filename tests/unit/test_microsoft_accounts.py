"""Several Microsoft accounts on one machine, one of them the default (#3100, #3148)."""

from datetime import datetime, timedelta, timezone

import pytest

from connectonion import environment as env
from connectonion import microsoft_accounts as accounts
from connectonion import provider_credentials as credentials
from connectonion.provider_credentials import resolve_provider_credentials, save_authorization


@pytest.fixture
def home(tmp_path, monkeypatch):
    for provider in env.PROVIDER_PREFIXES:
        for key in env.provider_keys(provider):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path / "co"))
    monkeypatch.setattr(env, "_loaded", {})
    monkeypatch.setattr(env, "_selected", None)
    monkeypatch.setattr(credentials, "_RECORD_FILES", {})
    (tmp_path / "co").mkdir()
    keys = tmp_path / "co" / "keys.env"
    keys.write_text("OPENONION_API_KEY=keep-me\n")
    yield keys
    for key in env.provider_keys("microsoft"):
        env.os.environ.pop(key, None)


def grant(email, token="access"):
    return {"access_token": f"{token}-{email}", "refresh_token": f"refresh-{email}",
            "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
            "scopes": "Mail.ReadWrite", "microsoft_email": email}


def connect(email, *, add):
    save_authorization("microsoft", accounts.saved_path_for(email, add=add), grant(email))


def test_the_first_account_is_the_default_even_with_add(home):
    connect("me@example.test", add=True)
    assert accounts.saved_path_for("me@example.test", add=True) == home
    assert [row["email"] for row in accounts.accounts()] == ["me@example.test"]
    assert not accounts.store_dir().exists()


def test_add_keeps_the_default_and_stores_the_second_account(home):
    connect("me@example.test", add=False)
    connect("Sam@Partner.example", add=True)
    rows = accounts.accounts()
    assert [(row["email"], row["default"]) for row in rows] == [
        ("me@example.test", True), ("sam@partner.example", False)]
    assert "MICROSOFT_EMAIL=me@example.test" in home.read_text()
    assert "OPENONION_API_KEY=keep-me" in home.read_text()
    stored = accounts.account_file("sam@partner.example").read_text()
    assert "OPENONION" not in stored and "refresh-Sam@Partner.example" in stored


def test_account_picks_the_record_for_the_command_and_names_its_own_sign_in(home):
    connect("me@example.test", add=False)
    connect("sam@partner.example", add=True)
    assert resolve_provider_credentials("microsoft").get("EMAIL") == "me@example.test"
    accounts.use("sam@partner.example")
    record = resolve_provider_credentials("microsoft")
    assert record.get("EMAIL") == "sam@partner.example"
    assert record.path == accounts.account_file("sam@partner.example").resolve()
    assert record.auth_command == "co auth microsoft --add"
    accounts.use("ME@example.test")
    assert resolve_provider_credentials("microsoft").get("EMAIL") == "me@example.test"


def test_an_account_that_is_not_connected_is_refused(home):
    connect("me@example.test", add=False)
    with pytest.raises(accounts.AccountError, match="co auth microsoft --add"):
        accounts.use("nobody@example.test")
    with pytest.raises(accounts.AccountError, match="Not an email"):
        accounts.use("../keys")


def test_default_swaps_the_two_records_and_loses_neither(home):
    connect("me@example.test", add=False)
    connect("sam@partner.example", add=True)
    assert accounts.set_default("sam@partner.example") == "me@example.test"
    assert resolve_provider_credentials("microsoft").get("REFRESH_TOKEN") == "refresh-sam@partner.example"
    assert "OPENONION_API_KEY=keep-me" in home.read_text()
    assert [(row["email"], row["default"]) for row in accounts.accounts()] == [
        ("sam@partner.example", True), ("me@example.test", False)]
    assert "refresh-me@example.test" in accounts.account_file("me@example.test").read_text()
    assert not accounts.account_file("sam@partner.example").exists()


def test_remove_keeps_the_default_and_drops_only_the_other(home):
    connect("me@example.test", add=False)
    connect("sam@partner.example", add=True)
    with pytest.raises(accounts.AccountError, match="co outlook accounts default sam@partner.example"):
        accounts.remove("me@example.test")
    accounts.remove("sam@partner.example")
    assert [row["email"] for row in accounts.accounts()] == ["me@example.test"]
    assert resolve_provider_credentials("microsoft").get("EMAIL") == "me@example.test"


def test_signing_in_again_with_add_renews_the_default(home):
    connect("me@example.test", add=False)
    save_authorization("microsoft", accounts.saved_path_for("me@example.test", add=True),
                       grant("me@example.test", token="renewed"))
    assert resolve_provider_credentials("microsoft").get("ACCESS_TOKEN") == "renewed-me@example.test"
    assert accounts.stored_accounts() == []


def test_accounts_listing_marks_the_default(home, capsys):
    from connectonion.cli.commands.outlook_commands import handle_outlook_accounts
    connect("me@example.test", add=False)
    connect("sam@partner.example", add=True)
    handle_outlook_accounts()
    out = capsys.readouterr().out
    assert "* me@example.test  (default)" in out
    assert "  sam@partner.example" in out
    assert "co outlook --account sam@partner.example inbox" in out
