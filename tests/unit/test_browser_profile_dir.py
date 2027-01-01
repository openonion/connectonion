"""`co browser --profile-dir DIR` drives a browser of its own, with its own profile (#1662)."""

import pytest
from typer.testing import CliRunner

from connectonion.cli.browser_agent import transport
from connectonion.cli.main import _browser_verb, app
from connectonion.useful_tools.browser_tools import _async_browser


@pytest.fixture
def seen(monkeypatch):
    """What each command would reach: (endpoint, free profile, paid profile)."""
    # Set, then deleted: monkeypatch restores both even though the command writes them itself.
    for name in ("CO_BROWSER_PROFILE_DIR", "CO_BROWSER_SOCK"):
        monkeypatch.setenv(name, "x")
        monkeypatch.delenv(name)
    calls = []

    def handle(args, headless=False, engine_mode="auto"):
        calls.append((transport.running_address(), _async_browser._profile_dir(), _async_browser._paid_profile_dir()))
        return 0

    monkeypatch.setattr("connectonion.cli.commands.browser_commands.handle_browser", handle)
    return calls


def _browser(*args):
    result = CliRunner().invoke(app, ["browser", *args])
    assert result.exit_code == 0, result.output


def test_a_named_folder_is_the_profile_of_both_engines(seen, tmp_path):
    _browser("--engine", "system", "--profile-dir", str(tmp_path / "robot"), "status")
    _, free, paid = seen[0]
    assert free == (tmp_path / "robot").resolve()
    assert paid == free / "onion"


def test_each_folder_has_its_own_daemon_and_the_usual_one_is_left_alone(seen, tmp_path, monkeypatch):
    usual = transport.default_address()
    for folder in ("robot", "robot", "other"):
        monkeypatch.setenv("CO_BROWSER_SOCK", "/tmp/somebody-elses.sock")   # the option wins
        _browser("--profile-dir", str(tmp_path / folder), "status")
    first, again, other = (endpoint for endpoint, _, _ in seen)
    assert first == again
    assert len({usual, first, other, "/tmp/somebody-elses.sock"}) == 4


def test_the_folder_is_not_taken_for_the_verb():
    assert _browser_verb(["--profile-dir", "history", "import", "--help"]) == "import"
