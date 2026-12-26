"""`co credit` opens the sign-in the server hands it, and says only what the server said."""
import pytest
import requests
from typer.testing import CliRunner

from connectonion.cli.commands import credit_commands
from connectonion.cli.main import app

URL = "https://accounts.google.com/o/oauth2/v2/auth?state=" + "s" * 200


class Answer:
    headers = {"content-type": "application/json"}

    def __init__(self, status_code, body):
        self.status_code, self.ok, self._body = status_code, status_code < 400, body

    def json(self):
        return self._body


@pytest.fixture
def run(monkeypatch):
    opened, asked = [], []

    def go(kind, answer=Answer(200, {"auth_url": URL, "amount_usd": 1}), remote=False, token="tok"):
        def get(url, headers, timeout):
            asked.append((url, headers))
            if isinstance(answer, Exception):
                raise answer
            return answer
        monkeypatch.setattr(credit_commands.requests, "get", get)
        monkeypatch.setattr(credit_commands.webbrowser, "open", opened.append)
        monkeypatch.setattr(credit_commands, "_remote_session", lambda: remote)
        monkeypatch.setattr("connectonion.cli.commands.transfer_commands.load_api_key", lambda: token)
        return CliRunner().invoke(app, ["credit", kind]), opened, asked
    return go


def test_it_opens_the_sign_in_and_names_the_amount_the_server_gave(run):
    result, opened, asked = run("gmail")
    assert result.exit_code == 0 and opened == [URL]
    assert asked[0][0].endswith("/api/v1/promo/connect/gmail/start")
    assert asked[0][1] == {"Authorization": "Bearer tok"}
    assert "$1 of credit for signing in with Gmail" in result.output
    assert URL in result.output, "the address must be copyable, unwrapped"
    assert "Next: co status" in result.output
    # The page says how it went; this command cannot know.
    assert "added." in result.output and "star" not in result.output


def test_the_star_is_asked_for_and_never_a_condition(run):
    output = run("github")[0].output
    assert "If you like ConnectOnion, a star helps" in output and "verified" not in output


def test_over_ssh_the_address_is_printed_and_nothing_is_opened(run):
    result, opened, _ = run("outlook", remote=True)
    assert result.exit_code == 0 and opened == [] and URL in result.output


@pytest.mark.parametrize("answer, says", [
    (Answer(503, {"detail": "Connecting github is not configured yet"}), "not configured yet"),
    (Answer(404, {"detail": "Not Found"}), "Not Found"),
    (requests.ConnectionError("down"), "Could not reach"),
])
def test_a_refusal_opens_nothing(run, answer, says):
    result, opened, _ = run("github", answer)
    assert result.exit_code == 1 and opened == [] and says in result.output


def test_an_unknown_account_or_no_sign_in_asks_nothing(run):
    result, opened, asked = run("myspace")
    assert result.exit_code == 2 and "github, gmail, outlook" in result.output
    assert run("github", token=None)[0].exit_code == 1
    assert opened == asked == []
