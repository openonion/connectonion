"""Account reads can recover without sending a second signed login."""
from unittest.mock import Mock

import pytest
import requests
from typer.testing import CliRunner

from connectonion import address
from connectonion.cli.commands import status_commands as status
from connectonion.cli.main import app


@pytest.fixture
def account(monkeypatch):
    monkeypatch.setattr(status, "_show_credentials", lambda **kwargs: None)
    monkeypatch.setattr(status, "_show_running_host", lambda: None)
    monkeypatch.setattr(status, "load_api_key", lambda: "private-example")
    monkeypatch.setattr(status, "project_identity", lambda: {"address": "0x1234"})
    monkeypatch.setattr(status, "account_in_token", lambda _: "0x1234")
    monkeypatch.setattr(address, "sign", lambda *args: b"synthetic")
    post = Mock(side_effect=requests.exceptions.SSLError("EOF"))
    get = Mock(return_value=Mock(status_code=200, json=lambda: {
        "public_key": "0x1234", "balance_usd": 3.25, "credits_usd": 4, "total_cost_usd": .75}))
    monkeypatch.setattr(status.requests, "post", post)
    monkeypatch.setattr(status.requests, "get", get)
    return post, get


def test_a_dropped_login_can_still_show_the_balance(account):
    post, get = account
    result = CliRunner().invoke(app, ["status"])
    assert result.exit_code == 0, result.exception
    assert "$3.2500" in result.output and "unavailable" in result.output
    assert "private-example" not in result.output
    post.assert_called_once()
    get.assert_called_once()
    assert get.call_args.args[0].endswith("/api/v1/auth/me")
    assert get.call_args.kwargs["allow_redirects"] is False


@pytest.mark.parametrize("claim", [None, "0x5678"])
def test_never_fall_back_to_an_unmatched_token(account, monkeypatch, claim):
    monkeypatch.setattr(status, "account_in_token", lambda _: claim)
    result = CliRunner().invoke(app, ["status"])
    assert result.exit_code == 1 and "co status" in result.output
    account[1].assert_not_called()


@pytest.mark.parametrize("data", [{"public_key": "0x5678", "balance_usd": 40}, {}, None,
                                  {"public_key": "0x1234", "balance_usd": "bad"}])
def test_no_fabricated_balance_when_the_profile_is_wrong(account, data):
    account[1].return_value.json = lambda: data
    result = CliRunner().invoke(app, ["status"])
    assert result.exit_code == 1 and "co status" in result.output
    assert "Balance:" not in result.output


def test_http_errors_do_not_echo_the_body_or_retry(account):
    post, get = account
    post.side_effect = None
    post.return_value = Mock(status_code=503, text="private-example")
    result = CliRunner().invoke(app, ["status"])
    assert result.exit_code == 1 and "503" in result.output
    assert "private-example" not in result.output
    get.assert_not_called()


def test_second_outage_stops_with_a_safe_next_step(account):
    post, get = account
    get.side_effect = requests.Timeout("private-example")
    result = CliRunner().invoke(app, ["status"])
    assert result.exit_code == 1 and "co status" in result.output
    assert "private-example" not in result.output
    post.assert_called_once()
    get.assert_called_once()


@pytest.mark.parametrize("fallback", [True, False])
@pytest.mark.parametrize("override", [
    {"public_key": "0x9999"}, {"credits_usd": True}, {"balance_usd": float("nan")},
    {"balance_usd": float("inf")}, {"total_cost_usd": 10 ** 400},
    {"email": {"address": 4}}, {"credits_usd": None},
])
def test_invalid_account_replies_are_rejected(account, fallback, override):
    post, get = account
    data = dict(get.return_value.json(), **override)
    if fallback:
        get.return_value.json = lambda: data
    else:
        post.side_effect = None
        post.return_value = Mock(status_code=200, json=lambda: {"user": data})
    result = CliRunner().invoke(app, ["status"])
    assert result.exit_code == 1 and "invalid" in result.output.lower()
    assert "Balance:" not in result.output


@pytest.mark.parametrize("code", [401, 403])
def test_access_errors_give_auth_guidance(account, code):
    post, get = account
    post.side_effect = None
    post.return_value = Mock(status_code=code, text="private-example")
    result = CliRunner().invoke(app, ["status"])
    assert result.exit_code == 1 and "co auth" in result.output
    assert "private-example" not in result.output
    get.assert_not_called()


@pytest.mark.parametrize("missing", ["load_api_key", "project_identity"])
def test_missing_credentials_are_a_failure(account, monkeypatch, missing):
    monkeypatch.setattr(status, missing, lambda: None)
    result = CliRunner().invoke(app, ["status"])
    assert result.exit_code == 1 and "co auth" in result.output
    account[0].assert_not_called()
