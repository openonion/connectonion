"""The Sent CLI explains backend version skew instead of dumping a traceback."""

import hashlib
import importlib
from unittest.mock import MagicMock

import pytest
import requests
import typer
from rich.console import Console

from connectonion.cli.commands import email_commands

get_emails = importlib.import_module("connectonion.useful_tools.get_emails")
send_email = importlib.import_module("connectonion.useful_tools.send_email")


def _http_error(status):
    response = MagicMock(status_code=status)
    return requests.HTTPError(f"HTTP {status}", response=response)


def test_sent_list_explains_an_old_backend(monkeypatch, capsys):
    monkeypatch.setattr(email_commands, "_require_auth", lambda: True)
    monkeypatch.setattr(
        get_emails, "get_sent", lambda **kwargs: (_ for _ in ()).throw(_http_error(404))
    )

    with pytest.raises(typer.Exit):
        email_commands.handle_email_sent(last=0)

    output = capsys.readouterr().out
    assert "not available on this backend yet" in output
    assert "oo-api Sent endpoint" in output
    assert "deployed before this command" in output


def test_sent_read_hides_transport_tracebacks(monkeypatch, capsys):
    monkeypatch.setattr(email_commands, "_require_auth", lambda: True)
    monkeypatch.setattr(
        get_emails,
        "get_sent_email",
        lambda email_id: (_ for _ in ()).throw(requests.ConnectionError("secret host detail")),
    )

    with pytest.raises(typer.Exit):
        email_commands.handle_email_sent_read("7")

    output = capsys.readouterr().out
    assert "Could not reach the email service" in output
    assert "secret host detail" not in output


@pytest.mark.parametrize("failure,says", [
    (requests.ConnectionError("secret host detail"), "Could not reach the email service"),
    (_http_error(404), "No received email with that ID"),
])
@pytest.mark.parametrize("command", [
    lambda: email_commands.handle_email_inbox(),
    lambda: email_commands.handle_email_attachments("999"),
    lambda: email_commands.handle_email_download("999", "1", "."),
], ids=["inbox", "attachments", "download"])
def test_inbox_attachments_and_download_explain_a_failure(monkeypatch, capsys, command, failure, says):
    """These three ended in a traceback; read, search and sent already said it in a sentence."""
    monkeypatch.setattr(email_commands, "_require_auth", lambda: True)
    monkeypatch.setenv("OPENONION_API_KEY", "test-key")
    monkeypatch.setattr(requests, "get", MagicMock(side_effect=failure))

    with pytest.raises(typer.Exit) as stopped:
        command()

    output = capsys.readouterr().out
    assert stopped.value.exit_code == 1
    assert says in output and "Next: co email inbox" in output
    assert "secret host detail" not in output


def test_a_second_download_says_the_file_is_already_there(monkeypatch, capsys, tmp_path):
    from connectonion.useful_tools import email_attachments
    monkeypatch.setattr(email_commands, "_require_auth", lambda: True)
    row = {"id": 5, "filename": "a.txt", "size": 2, "sha256": hashlib.sha256(b"hi").hexdigest()}
    monkeypatch.setattr(email_attachments, "_get",
                        lambda path: MagicMock(content=b"hi", json=lambda: {"attachments": [row]}))
    email_commands.handle_email_download("7", "5", str(tmp_path))

    with pytest.raises(typer.Exit):
        email_commands.handle_email_download("7", "5", str(tmp_path))
    assert "File exists" in capsys.readouterr().out


def test_send_does_not_call_a_non_retryable_key_safe(monkeypatch, capsys):
    monkeypatch.setattr(email_commands, "_require_auth", lambda: True)
    monkeypatch.setattr(send_email, "send_email", lambda *args, **kwargs: {
        "success": False,
        "error": "The provider retry window expired.",
        "request_id": "req-old",
        "idempotency_key": "send-old",
        "retryable": False,
    })

    with pytest.raises(typer.Exit):
        email_commands.handle_email_send("to@example.com", "subject", "body")

    output = capsys.readouterr().out
    assert "provider retry window expired" in output
    assert "Request ID: req-old" in output
    assert "Safe retry key" not in output
    assert "--idempotency-key" not in output


@pytest.mark.parametrize('status,phrase',[(404,'No sent email'),(401,'co auth login')])
def test_direct_read_explains_not_found_and_expired_auth(monkeypatch,capsys,status,phrase):
    monkeypatch.setattr(email_commands,'_require_auth',lambda:True)
    monkeypatch.setattr(get_emails,'get_sent_email',lambda email_id:(_ for _ in ()).throw(_http_error(status)))
    with pytest.raises(typer.Exit):email_commands.handle_email_sent_read('7')
    assert phrase in capsys.readouterr().out

def test_sent_read_keeps_bracketed_content_literal(monkeypatch,capsys):
    monkeypatch.setattr(email_commands,'_require_auth',lambda:True)
    monkeypatch.setattr(get_emails,'get_sent_email',lambda email_id:{'subject':'[draft]','body':'[bold]Literal[/bold] https://example.com/a[b]'})
    email_commands.handle_email_sent_read('7')
    output=capsys.readouterr().out
    assert '[draft]' in output and '[bold]Literal[/bold]' in output and 'a[b]' in output


@pytest.mark.parametrize("text", ["clip [final].mp4", "a [/x] b"])
def test_brackets_in_rows_files_and_server_errors_stay(monkeypatch, capsys, text):
    """Rich reads [final] as a style and drops it, and [/x] as a closing tag with nothing open."""
    from connectonion.useful_tools import email_attachments
    monkeypatch.setattr(email_commands, "console", Console(force_terminal=True, color_system=None, width=160))
    monkeypatch.setattr(email_commands, "_require_auth", lambda: True)
    monkeypatch.setattr(email_commands, "load_api_key", lambda: "key")
    monkeypatch.setattr(get_emails, "get_emails", lambda **kwargs: [{"id": 1, "from": text, "subject": text}])
    monkeypatch.setattr(get_emails, "get_sent", lambda **kwargs: [{"id": 1, "to": text, "subject": text}])
    monkeypatch.setattr(email_attachments, "get_email_attachments", lambda email_id, sent: [
        {"id": 1, "filename": text, "content_type": "video/mp4", "size": 3}])
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: MagicMock(ok=False, headers={}, text=text))

    def refused():
        with pytest.raises(typer.Exit):
            email_commands.handle_email_addresses()

    for run, times in ((email_commands.handle_email_inbox, 2), (email_commands.handle_email_sent, 2),
                       (lambda: email_commands.handle_email_attachments("7"), 1), (refused, 1)):
        run()
        assert capsys.readouterr().out.count(text) == times
