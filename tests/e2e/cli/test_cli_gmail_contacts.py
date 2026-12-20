"""CLI routing tests for `co gmail contact` (#813)."""

from unittest.mock import patch

from typer.testing import CliRunner

from connectonion.cli.main import app

runner = CliRunner()
HANDLERS = "connectonion.cli.commands.google_contacts_commands"


def test_gmail_contact_add_routes_arguments():
    with patch(f"{HANDLERS}.handle_gmail_contact_add") as handler:
        result = runner.invoke(app, ["gmail", "contact", "add", "Nadia Marsh", "marsh@example.com"])
    assert result.exit_code == 0
    handler.assert_called_once_with("Nadia Marsh", "marsh@example.com", json_output=False)


def test_gmail_contact_list_routes_limit_and_json():
    with patch(f"{HANDLERS}.handle_gmail_contact_list") as handler:
        result = runner.invoke(app, ["gmail", "contact", "list", "--last", "50", "--json"])
    assert result.exit_code == 0
    handler.assert_called_once_with(last=50, json_output=True)


def test_gmail_contact_search_routes_query_and_limit():
    with patch(f"{HANDLERS}.handle_gmail_contact_search") as handler:
        result = runner.invoke(app, ["gmail", "contact", "search", "nadia", "-n", "5"])
    assert result.exit_code == 0
    handler.assert_called_once_with("nadia", last=5, json_output=False)
