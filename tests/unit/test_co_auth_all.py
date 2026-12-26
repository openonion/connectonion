"""`co auth all` guides through the missing sign-ins and tells the truth about each."""
import pytest
import typer
from typer.testing import CliRunner

from connectonion.cli.commands import auth_all, auth_commands, notion_auth
from connectonion.cli.main import app


@pytest.fixture
def services(monkeypatch):
    """Three fake sign-ins over one state table; each records that it ran."""
    state = {'Google OAuth': 'missing', 'Microsoft OAuth': 'missing', 'Notion OAuth': 'missing'}
    ran = []

    def flow(provider):
        def run():
            ran.append(provider)
            state[provider] = 'connected'
        return run
    monkeypatch.setattr(auth_all, '_states', lambda: dict(state))
    monkeypatch.setattr(auth_commands, '_interactive', lambda: True)
    monkeypatch.setattr(auth_commands, 'handle_google_auth', flow('Google OAuth'))
    monkeypatch.setattr(auth_commands, 'handle_microsoft_auth', flow('Microsoft OAuth'))
    monkeypatch.setattr(notion_auth, 'handle_notion_auth', flow('Notion OAuth'))
    monkeypatch.setattr('connectonion.cli.commands.project_cmd_lib.load_api_key', lambda: 'token')
    return state, ran


def run(answers):
    return CliRunner().invoke(app, ['auth', 'all'], input=answers)


def test_enter_connects_mail_and_leaves_notion(services):
    _state, ran = services
    result = run('\n\n\n')
    assert result.exit_code == 0 and ran == ['Google OAuth', 'Microsoft OAuth']
    assert 'Google: connected now' in result.output and 'Notion: skipped   (co auth notion)' in result.output


def test_what_works_already_is_not_asked_about(services):
    state, ran = services
    state.update({'Google OAuth': 'connected', 'Microsoft OAuth': 'refresh available'})
    result = run('n\n')
    assert result.exit_code == 0 and ran == []
    assert 'Connect Google?' not in result.output and 'Google: already connected' in result.output


@pytest.mark.parametrize('stop', [typer.Exit(1), typer.Abort(), KeyboardInterrupt()])
def test_one_refusal_does_not_stop_the_next(services, monkeypatch, stop):
    _state, ran = services

    def refused():
        raise stop
    monkeypatch.setattr(auth_commands, 'handle_google_auth', refused)
    result = run('y\ny\nn\n')
    assert ran == ['Microsoft OAuth'] and result.exit_code == 1
    assert 'Google: not connected   (co auth google)' in result.output
    assert 'Microsoft: connected now' in result.output


def test_a_sign_in_that_saved_nothing_is_not_called_connected(services, monkeypatch):
    monkeypatch.setattr(auth_commands, 'handle_google_auth', lambda: None)
    result = run('y\nn\nn\n')
    assert 'Google: not connected' in result.output and result.exit_code == 1


def test_openonion_comes_first_and_ends_it_when_refused(services, monkeypatch):
    _state, ran = services

    def refused():
        raise typer.Exit(1)
    monkeypatch.setattr('connectonion.cli.commands.project_cmd_lib.load_api_key', lambda: None)
    monkeypatch.setattr(auth_commands, 'handle_auth', refused)
    result = run('y\ny\ny\n')
    assert result.exit_code == 1 and ran == [] and 'Connect Google?' not in result.output


def test_without_a_terminal_it_asks_nothing(services, monkeypatch):
    _state, ran = services
    monkeypatch.setattr(auth_commands, '_interactive', lambda: False)
    result = run('')
    assert result.exit_code == 2 and ran == [] and 'co auth status' in result.output
