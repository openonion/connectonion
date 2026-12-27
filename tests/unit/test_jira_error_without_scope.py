"""A Jira error with no scope does not print `(scope: {})`."""
import pytest

from connectonion.cli.commands import jira_commands
from connectonion.useful_tools.jira import JiraConfigError


def test_an_error_without_scope_prints_only_its_reason(capsys):
    with pytest.raises(SystemExit):
        jira_commands._handle_error(JiraConfigError("JIRA_URL is not set."), False)
    err = capsys.readouterr().err
    assert "scope: {}" not in err and "JIRA_URL is not set." in err


def test_an_error_with_a_scope_still_names_it(capsys):
    with pytest.raises(SystemExit):
        jira_commands._handle_error(JiraConfigError("boom"), False, scope={"project": "OPS"})
    assert '"project": "OPS"' in capsys.readouterr().err
