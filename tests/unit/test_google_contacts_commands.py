"""`co gmail contact` handlers: the reconnect hint, the three output shapes, and add without duplicates (#813)."""

import json
import os
from unittest.mock import MagicMock, patch

import pytest
import typer

from connectonion.cli.commands import google_contacts_commands as commands

CONNECTED = {"GOOGLE_ACCESS_TOKEN": "test-token", "GOOGLE_REFRESH_TOKEN": "test-refresh"}
ROWS = [{"id": "people/c1", "name": "Nadia Marsh", "email": "marsh@example.com", "source": "saved"},
        {"id": "otherContacts/c9", "name": "Samira Khan", "email": "samira@example.com", "source": "other"}]


def test_not_connected_exits_with_the_auth_command(capsys):
    with patch.dict(os.environ, {"GOOGLE_ACCESS_TOKEN": "", "GOOGLE_REFRESH_TOKEN": ""}, clear=False):
        with pytest.raises(typer.Exit):
            commands._contacts(commands._READ)
    assert "co auth google" in capsys.readouterr().out


def test_a_login_without_contacts_names_the_permission_and_the_reconnect(capsys):
    with patch.dict(os.environ, {**CONNECTED, "GOOGLE_SCOPES": "gmail.readonly,drive"}, clear=False):
        with pytest.raises(typer.Exit):
            commands._contacts(commands._READ)
    output = capsys.readouterr().out
    assert "contacts.readonly" in output and "co auth google" in output


def test_add_needs_the_write_permission_even_with_read(capsys):
    with patch.dict(os.environ, {**CONNECTED, "GOOGLE_SCOPES": "contacts.readonly"}, clear=False):
        with pytest.raises(typer.Exit):
            commands._contacts(commands._WRITE)
    assert "Google Contacts permission missing" in capsys.readouterr().out


def with_tool(**methods):
    tool = MagicMock(**{f"{name}.return_value": value for name, value in methods.items()})
    return patch.object(commands, "_contacts", return_value=tool), tool


def test_search_json_carries_full_ids_and_where_each_came_from(capsys):
    patcher, tool = with_tool(search_contacts=ROWS)
    with patcher:
        commands.handle_gmail_contact_search("sam", last=5, json_output=True)
    tool.search_contacts.assert_called_once_with("sam", max_results=5)
    assert json.loads(capsys.readouterr().out) == {"contacts": ROWS}


def test_piped_list_prints_tab_separated_rows(capsys):
    patcher, _ = with_tool(list_contacts=ROWS[:1])
    with patcher:
        commands.handle_gmail_contact_list(last=25)
    first = capsys.readouterr().out.splitlines()[0]
    assert first == "Nadia Marsh\tmarsh@example.com\tpeople/c1\tsaved"


def test_no_saved_contacts_points_to_search(capsys):
    patcher, _ = with_tool(list_contacts=[])
    with patcher:
        commands.handle_gmail_contact_list()
    assert "co gmail contact search" in capsys.readouterr().out


def test_add_reports_an_address_already_saved_without_writing(capsys):
    existing = {**ROWS[0], "created": False}
    patcher, tool = with_tool(add_contact=existing)
    with patcher:
        commands.handle_gmail_contact_add("Nadia", "marsh@example.com")
    tool.add_contact.assert_called_once_with("Nadia", "marsh@example.com")
    assert "Already saved" in capsys.readouterr().out


def test_add_confirms_a_new_contact(capsys):
    patcher, _ = with_tool(add_contact={**ROWS[0], "created": True})
    with patcher:
        commands.handle_gmail_contact_add("Nadia Marsh", "marsh@example.com")
    assert "Saved contact" in capsys.readouterr().out
