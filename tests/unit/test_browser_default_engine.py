"""
LLM-Note: Tests for `co browser config` and the configured default engine.
The setting lives in the selected env file as CO_BROWSER_ENGINE, so `co env`
answers where it came from; `--engine` overrides it for one run, in both
directions. Also `wtf` as the paid engine's name, with `onion` as the alias.
"""

import pytest
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.useful_tools.browser_tools import engine as engine_module

runner = CliRunner()


class TestTheNameIsWtf:
    def test_wtf_is_the_paid_engine(self):
        assert engine_module.WTF == "wtf"

    def test_onion_still_resolves_to_it(self):
        assert engine_module.normalize_mode("onion") == engine_module.WTF

    def test_the_modes_a_person_may_type(self):
        assert set(engine_module.ACCEPTED_MODES) == {"auto", "system", "wtf", "onion"}

    def test_an_unknown_name_is_refused(self):
        with pytest.raises(ValueError):
            engine_module.normalize_mode("chrome")


@pytest.fixture(autouse=True)
def outside_ci(monkeypatch):
    monkeypatch.delenv("CI", raising=False)


class TestTheConfiguredDefault:
    def test_unset_is_no_choice(self, monkeypatch):
        monkeypatch.delenv("CO_BROWSER_ENGINE", raising=False)
        assert engine_module.configured_mode() is None

    def test_it_reads_the_env_file_value(self, monkeypatch):
        monkeypatch.setenv("CO_BROWSER_ENGINE", "wtf")
        assert engine_module.configured_mode() == "wtf"

    def test_the_old_spelling_is_accepted_there_too(self, monkeypatch):
        monkeypatch.setenv("CO_BROWSER_ENGINE", "onion")
        assert engine_module.configured_mode() == "wtf"

    def test_a_nonsense_value_is_ignored_rather_than_fatal(self, monkeypatch):
        # A typo in a config file must not make every browser command fail.
        monkeypatch.setenv("CO_BROWSER_ENGINE", "definitely-not-an-engine")
        assert engine_module.configured_mode() is None

    def test_case_and_spacing_do_not_matter(self, monkeypatch):
        monkeypatch.setenv("CO_BROWSER_ENGINE", "  WTF  ")
        assert engine_module.configured_mode() == "wtf"


class TestWhichOneWins:
    def test_a_flag_beats_the_config(self, monkeypatch):
        monkeypatch.setenv("CO_BROWSER_ENGINE", "wtf")
        assert engine_module.effective_mode("system") == "system"

    def test_the_config_is_used_when_no_flag_was_given(self, monkeypatch):
        monkeypatch.setenv("CO_BROWSER_ENGINE", "wtf")
        assert engine_module.effective_mode(None) == "wtf"

    def test_with_neither_it_is_auto(self, monkeypatch):
        monkeypatch.delenv("CO_BROWSER_ENGINE", raising=False)
        assert engine_module.effective_mode(None) == "auto"

    def test_a_saved_auto_keeps_the_free_chrome_it_was_saved_for(self, monkeypatch):
        monkeypatch.setenv("CO_BROWSER_ENGINE", "auto")
        assert engine_module.effective_mode(None) == "system"

    def test_a_ci_job_keeps_free_chrome_unless_it_chooses(self, monkeypatch):
        monkeypatch.delenv("CO_BROWSER_ENGINE", raising=False)
        monkeypatch.setenv("CI", "true")
        assert engine_module.effective_mode(None) == "system"
        assert engine_module.effective_mode("wtf") == "wtf"
        monkeypatch.setenv("CO_BROWSER_ENGINE", "wtf")
        assert engine_module.effective_mode(None) == "wtf"

    def test_system_can_always_be_asked_for(self, monkeypatch):
        # There has to be a way to not spend money that needs no file edit.
        monkeypatch.setenv("CO_BROWSER_ENGINE", "wtf")
        assert engine_module.effective_mode("system") == "system"


class TestAConfiguredPaidSessionSaysSo:
    def test_the_reason_distinguishes_it_from_a_requested_one(self):
        # When an unexpected charge shows up, the first question is which
        # invocations were a standing choice rather than a request.
        assert engine_module.Reason.WTF_CONFIGURED != engine_module.Reason.WTF_READY


class TestTheCommand:
    def test_config_is_a_browser_subcommand(self):
        result = runner.invoke(app, ["browser", "config", "--help"])
        assert result.exit_code == 0, result.output

    def test_with_no_argument_it_shows_the_default_and_where_it_came_from(self, monkeypatch):
        monkeypatch.setenv("CO_BROWSER_ENGINE", "wtf")
        result = runner.invoke(app, ["browser", "config"])
        assert result.exit_code == 0, result.output
        assert "wtf" in result.output.lower()

    def test_unset_says_what_that_opens_and_what_it_costs(self, monkeypatch):
        monkeypatch.delenv("CO_BROWSER_ENGINE", raising=False)
        result = runner.invoke(app, ["browser", "config"])
        assert result.exit_code == 0
        assert "WTF Browser" in result.output
        assert "$0.0" in result.output
        assert "co browser config system" in result.output

    def test_auto_goes_back_to_the_default(self, monkeypatch, tmp_path):
        env = tmp_path / "keys.env"
        env.write_text("CO_BROWSER_ENGINE=system\nOTHER=1\n")
        monkeypatch.setattr("connectonion.cli.commands.browser_config.selected_env_file", lambda: env)
        result = runner.invoke(app, ["browser", "config", "auto"])
        assert result.exit_code == 0, result.output
        assert env.read_text() == "OTHER=1\n"

    def test_a_bad_value_is_refused_with_the_ones_that_work(self):
        result = runner.invoke(app, ["browser", "config", "chrome"])
        assert result.exit_code == 2
        assert "wtf" in result.output.lower() and "system" in result.output.lower()

    def test_it_names_what_a_paid_default_costs_before_writing_one(self, monkeypatch, tmp_path):
        written = {}
        monkeypatch.setattr("connectonion.cli.commands.browser_config.upsert_env",
                            lambda path, values: written.update(values))
        result = runner.invoke(app, ["browser", "config", "wtf"])
        assert result.exit_code == 0, result.output
        assert written.get("CO_BROWSER_ENGINE") == "wtf"
        assert "paid" in result.output.lower() or "charge" in result.output.lower()

    @pytest.mark.parametrize("chosen,open_now,next_step", [
        ("system", "onion", "co browser close"),
        ("wtf", "system", "co browser close"),
        ("system", "system", "co browser status"),
        ("system", None, "co browser status"),
    ])
    def test_a_browser_on_the_other_engine_has_to_close_first(
        self, monkeypatch, chosen, open_now, next_step
    ):
        config = "connectonion.cli.commands.browser_config"
        monkeypatch.setattr(f"{config}.upsert_env", lambda path, values: None)
        monkeypatch.setattr("connectonion.cli.browser_agent.client._owner_alive",
                            lambda address: open_now is not None)
        monkeypatch.setattr("connectonion.cli.browser_agent.client._request",
                            lambda line: (0, str({"resolved_engine": open_now})))
        result = runner.invoke(app, ["browser", "config", chosen])
        assert result.exit_code == 0, result.output
        assert result.output.strip().endswith(f"Next: {next_step}")
