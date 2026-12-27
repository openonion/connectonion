"""The three tip gaps found by the cli-skill-design tip test (#1011).

1. Piped listings printed no tip — the `if console.is_terminal:` guard hid the
   next step from exactly the AI/script callers who need it.
2. The idempotency retry hint said "the same command" without restating it, so
   there was nothing in the output to reconstruct the retry from.
3. The stale-number message stopped one step short of the goal ("run co gmail
   to refresh" — then what?).

Under pytest the Rich console is not a terminal, so calling the handlers here
exercises the piped branch — the branch a human tester never sees.
"""

import re
import sys
from unittest.mock import Mock, patch

import pytest
import typer
from rich.console import Console

from connectonion.cli.commands import email_commands, gdrive_commands, gmail_commands, outlook_commands
import connectonion.useful_tools.send_email  # noqa: F401 — the real modules, past the package re-exports
import connectonion.useful_tools.get_emails  # noqa: F401

_send_module = sys.modules["connectonion.useful_tools.send_email"]
_get_module = sys.modules["connectonion.useful_tools.get_emails"]

EMAILS = [{"id": "18f2a", "from": "a@x.com", "subject": "hi", "date": "Unknown", "unread": False}]


@pytest.fixture(autouse=True)
def piped_consoles(monkeypatch):
    # FORCE_COLOR in CI must not turn this pipe-contract test into a terminal test.
    for module in (email_commands, gdrive_commands, gmail_commands, outlook_commands):
        monkeypatch.setattr(module, "console", Console(force_terminal=False, width=200))


def test_gmail_piped_listing_still_names_the_next_step(tmp_path, capsys):
    gmail = Mock()
    gmail.get_account_email.return_value = "sender@example.invalid"
    gmail._format_dicts.return_value = "1. a@x.com  hi  ID: 18f2a"
    with patch.object(gmail_commands, "INBOX_CACHE", tmp_path / "gmail.json"):
        gmail_commands._print_listing(gmail, EMAILS, "inbox")
    assert "Read one with: co gmail read 18f2a" in capsys.readouterr().out


def test_outlook_piped_listing_still_names_the_next_step(tmp_path, capsys):
    outlook = Mock()
    outlook._format_dicts.return_value = "1. a@x.com  hi  ID: 18f2a"
    with patch.object(outlook_commands, "LISTINGS", tmp_path / "outlook-listings"), \
         patch.object(outlook_commands, "_account", return_value="a@x.com"):
        outlook_commands._print_listing(outlook, EMAILS, "inbox")
    assert re.search(r"Read one with: co outlook read 1 --listing [a-f0-9]{32}", capsys.readouterr().out)


def test_outlook_piped_scheduled_still_names_the_next_step(tmp_path, capsys):
    outlook = Mock()
    outlook.get_scheduled.return_value = [
        {"id": "s1", "to": "a@x.com", "subject": "hi", "send_at": "2026-08-15T10:00:00Z"},
    ]
    with patch.object(outlook_commands, "INBOX_CACHE", tmp_path / "outlook.json"), \
         patch.object(outlook_commands, "_outlook", return_value=outlook):
        outlook_commands.handle_outlook_scheduled()
    assert "Cancel one with: co outlook cancel <#>" in capsys.readouterr().out


def test_gdrive_piped_listing_still_names_the_next_step(tmp_path, capsys):
    files = [{"id": "f1", "name": "report.pdf", "type": "application/pdf", "size": "10", "modified": ""}]
    with patch.object(gdrive_commands, "LIST_CACHE", tmp_path / "gdrive.json"):
        drive = Mock()
        drive.get_account_email.return_value = 'owner@example.test'
        gdrive_commands._print_listing(drive, files, "drive")
    assert "Download one with: co gdrive get f1" in capsys.readouterr().out


def test_retry_hint_restates_the_full_command(capsys):
    failed = {
        "success": False, "error": "Request timed out.",
        "retryable": True, "idempotency_key": "k-123", "request_id": "r-1",
    }
    with patch.object(email_commands, "load_api_key", return_value="tok"), \
         patch.object(_send_module, "send_email", return_value=failed):
        with pytest.raises(typer.Exit):
            email_commands.handle_email_send("bob@example.com", "Hello", "Body text")
    out = capsys.readouterr().out
    # The whole command, not just the flag — the output is all a fresh agent has.
    assert "co email send bob@example.com Hello 'Body text' --idempotency-key k-123" in out


def test_stale_gmail_number_names_the_refresh_command(capsys):
    with patch.object(gmail_commands, "_gmail", return_value=Mock()), \
         patch.object(gmail_commands, "_resolve_email_id", return_value=""):
        with pytest.raises(typer.Exit):
            gmail_commands.handle_gmail_read("3")
    assert "Refresh the listing: co gmail inbox" in capsys.readouterr().out


def test_stale_email_id_names_the_step_after_the_refresh(capsys):
    import requests
    missing=requests.HTTPError(response=Mock(status_code=404))
    with patch.object(email_commands, "load_api_key", return_value="tok"), \
         patch.object(_get_module, "get_email", side_effect=missing):
        with pytest.raises(typer.Exit):
            email_commands.handle_email_read("999")
    out = " ".join(capsys.readouterr().out.split())  # Rich wraps at 80 columns
    assert "run co email inbox, then co email read <#>" in out


def test_send_success_names_the_sent_listing(capsys):
    ok = {"success": True, "message_id": "m1", "from": "x@mail.openonion.ai"}
    with patch.object(email_commands, "load_api_key", return_value="tok"), \
         patch.object(_send_module, "send_email", return_value=ok):
        email_commands.handle_email_send("a@b.com", "s", "m")
    assert "co email sent" in capsys.readouterr().out


# A pipe is 80 columns to Rich. An id or a link cut in two there is no use to the script or agent that reads it.
LONG_ID = "AAkALgAAAAAAHYQDEapmEc2byACqAC-EWg0A" + "x" * 110 + "AAA="
LINK = "https://drive.example.com/file/d/" + "Q" * 90 + "/view"


@pytest.fixture
def narrow(monkeypatch):
    from connectonion.cli.commands import onedrive_commands
    monkeypatch.delenv("COLUMNS", raising=False)
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    for module in (email_commands, gdrive_commands, gmail_commands, outlook_commands, onedrive_commands):
        monkeypatch.setattr(module, "console", Console(force_terminal=False, width=80))
    monkeypatch.setattr(email_commands, "_require_auth", lambda: True)


def _tool(monkeypatch, module, builder, **returns):
    """Replace the function that builds a command's mail, calendar or drive client."""
    tool = Mock(**{f"{name}.return_value": value for name, value in returns.items()})
    monkeypatch.setattr(module, builder, lambda *_, **__: tool)
    return tool


def test_outlook_keeps_ids_and_links_whole(narrow, monkeypatch, tmp_path, capsys):
    outlook = _tool(monkeypatch, outlook_commands, "_outlook", get_sent_emails=f"1. To: a@x.com\n   ID: {LONG_ID}",
                    _format_dicts=f"1. From: a@x.com\n   ID: {LONG_ID}",
                    get_scheduled=[{"id": LONG_ID, "to": "a@x.com", "subject": "hi", "send_at": "2026-08-15T10:00:00Z"}],
                    get_email_body=f"From: a@x.com\n--- Email Body ---\nOpen {LINK}")
    monkeypatch.setattr(outlook_commands, "LISTINGS", tmp_path / "listings")
    monkeypatch.setattr(outlook_commands, "INBOX_CACHE", tmp_path / "outlook.json")
    monkeypatch.setattr(outlook_commands, "_account", lambda _: "a@x.com")

    outlook_commands._print_listing(outlook, EMAILS, "inbox")
    assert LONG_ID in capsys.readouterr().out
    outlook_commands.handle_outlook_sent()
    assert LONG_ID in capsys.readouterr().out
    outlook_commands.handle_outlook_scheduled()
    assert LONG_ID in capsys.readouterr().out
    outlook_commands.handle_outlook_read(LONG_ID)
    assert LINK in capsys.readouterr().out


def test_gmail_read_keeps_a_link_whole(narrow, monkeypatch, capsys):
    _tool(monkeypatch, gmail_commands, "_gmail", get_email_body=f"From: a@x.com\n--- Email Body ---\nOpen {LINK}")
    monkeypatch.setattr(gmail_commands, "_resolve_email_id", lambda *_, **__: "18f2a")
    gmail_commands.handle_gmail_read("18f2a")
    assert LINK in capsys.readouterr().out


@pytest.mark.parametrize("name", ["gcalendar_commands", "outlook_calendar_commands"])
def test_calendars_keep_event_ids_whole(narrow, monkeypatch, capsys, name):
    import importlib
    module = importlib.import_module(f"connectonion.cli.commands.{name}")
    _tool(monkeypatch, module, "_client", get_upcoming_meetings=f"- Standup\n   ID: {LONG_ID}\n   Meet: {LINK}")
    module._run("get_upcoming_meetings")
    out = capsys.readouterr().out
    assert LONG_ID in out and LINK in out


def test_onedrive_rows_keep_their_tabs_and_links(narrow, monkeypatch, capsys):
    from connectonion.cli.commands import onedrive_commands
    name = "a very long file name that a film studio could easily use for the final cut v12.mp4"
    item = {"name": name, "size": 2048, "lastModifiedDateTime": "2026-12-01T00:00:00Z", "webUrl": LINK}
    drive = Mock(**{"list_shared.return_value": [item], "upload_to_shared.return_value": item})
    monkeypatch.setattr("connectonion.useful_tools.onedrive.OneDrive", lambda: drive)

    onedrive_commands.handle_onedrive_ls(LINK)
    assert f"{name}\t2.0 KB\t2026-12-01T00:00\n" in capsys.readouterr().out
    onedrive_commands.handle_onedrive_put("cut.mp4", LINK)
    assert LINK in capsys.readouterr().out


def test_gdrive_put_prints_a_link_that_opens(narrow, monkeypatch, tmp_path, capsys):
    _tool(monkeypatch, gdrive_commands, "_gdrive", upload={"name": "a.txt", "link": LINK, "id": "f1", "size": 1})
    (tmp_path / "a.txt").write_text("x")
    gdrive_commands.handle_gdrive_put(str(tmp_path / "a.txt"))
    assert LINK in capsys.readouterr().out


def test_email_listings_are_tab_separated_rows(narrow, monkeypatch, capsys):
    sender = "bob.the.longname@some-long-company.example.com"
    mail = {"id": 7, "from": sender, "to": "a@mail.openonion.ai", "subject": "clip [final].mp4 with a long subject line",
            "timestamp": "2026-12-26T01:00:00", "read": False, "status": "delivered"}
    monkeypatch.setattr(_get_module, "get_emails", lambda **_: [mail])
    monkeypatch.setattr(_get_module, "get_sent", lambda **_: [mail])
    monkeypatch.setattr("connectonion.useful_tools.email_attachments.get_email_attachments",
                        lambda *_: [{"id": 1, "filename": "clip [final].mp4", "content_type": "video/mp4", "size": 3}])

    email_commands.handle_email_inbox()
    out = capsys.readouterr().out
    assert out.startswith(f"7\t{sender}\ta@mail.openonion.ai\t{mail['subject']}\t2026-12-26T01:00:00\tunread\n")
    assert "co email read <#>" in out
    email_commands.handle_email_sent()
    assert capsys.readouterr().out.startswith(f"7\ta@mail.openonion.ai\t{mail['subject']}\tdelivered\t2026-12-26T01:00:00\n")
    email_commands.handle_email_attachments("7")
    assert capsys.readouterr().out.startswith("1\tclip [final].mp4\tvideo/mp4\t3\n")
    key = "0x" + "a" * 64
    email_commands._print_shares_table("Shared", [{"address": sender, "grantee_public_key": key, "can_read": True}], "grantee_public_key")
    assert f"{sender}\t{key}\tread\n" in capsys.readouterr().out
