

def test_a_notebook_made_with_old_defaults_runs_with_todays(tmp_path):
    """A notebook from 2026-09-20 kept gpt-5.3-codex-spark, which ChatGPT logins
    refuse, and failed every scheduled run for four days (#1714)."""
    import yaml
    from connectonion.rem.config import default_config, prepare, read_config
    prepare(tmp_path)
    old = default_config()
    old["model"] = "gpt-5.3-codex-spark"
    old["limits"].update(timeout_seconds=600, extract_chars_per_batch=300000, runner_calls_per_day=6)
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(old))
    config, now = read_config(tmp_path), default_config()
    assert config["model"] == now["model"]
    assert {k: config["limits"][k] for k in ("timeout_seconds", "extract_chars_per_batch", "runner_calls_per_day")} \
        == {k: now["limits"][k] for k in ("timeout_seconds", "extract_chars_per_batch", "runner_calls_per_day")}


def test_a_value_the_owner_set_is_kept_even_if_it_was_once_a_default(tmp_path):
    from connectonion.rem.config import prepare, read_config, set_config
    prepare(tmp_path)
    set_config(tmp_path, ["limits.timeout_seconds", "600"])
    assert read_config(tmp_path)["limits"]["timeout_seconds"] == 600


def test_the_daily_cap_leaves_room_for_a_manual_sync_after_a_full_night(tmp_path):
    """The owner's notebook used 26 of 30 attempts by 06:00 and a manual sync takes
    about 9, so a run during the day hit the cap. The owner chose a higher cap
    (Sprint 1): 200, and a notebook still on the old 30 reads as 200."""
    import yaml
    from connectonion.rem.config import default_config, prepare, read_config, set_config
    assert default_config()["limits"]["runner_calls_per_day"] == 200
    prepare(tmp_path)
    old = default_config()
    old["limits"]["runner_calls_per_day"] = 30
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(old))
    assert read_config(tmp_path)["limits"]["runner_calls_per_day"] == 200
    set_config(tmp_path, ["limits.runner_calls_per_day", "30"])
    assert read_config(tmp_path)["limits"]["runner_calls_per_day"] == 30


def test_generated_notes_move_to_run_logs_and_links_follow(tmp_path):
    """Before 1.9.1 the maps and skill run reports were written to notes/."""
    from connectonion.rem.config import prepare
    prepare(tmp_path)
    (tmp_path / "notes/people-map.md").write_text("# People map\n")
    (tmp_path / "notes/skill-runs-abc.md").write_text("# Run evidence: x\n")
    (tmp_path / "notes/idea.md").write_text("# An idea the owner wrote\n")
    (tmp_path / "skills/catalog/x.md").write_text("# x\n- [Run-by-run](../../notes/skill-runs-abc.md)\n")
    prepare(tmp_path)
    assert (tmp_path / "logs/people-map.md").is_file() and (tmp_path / "logs/skill-runs-abc.md").is_file()
    assert sorted(p.name for p in (tmp_path / "notes").iterdir()) == ["idea.md"]
    assert "../../logs/skill-runs-abc.md" in (tmp_path / "skills/catalog/x.md").read_text()


def test_a_new_notebook_runs_on_codex():
    """Owner's decision 2026-10-11: with both agents signed in, a fresh install chose
    Claude Code and announced ~460M input tokens on the user's Claude plan."""
    from connectonion.rem.config import default_config
    config = default_config()
    assert (config["runner"], config["model"]) == ("codex", "gpt-6-luna")


def test_a_new_notebook_uses_claude_code_when_codex_cannot_run(tmp_path, monkeypatch):
    from connectonion.rem.config import prepare, read_config
    monkeypatch.setattr("connectonion.rem.runner.ready", lambda config: (
        ("Codex is not installed", "npm i -g @openai/codex") if config["runner"] == "codex" else ("", "")))
    prepare(tmp_path / "rem")
    assert (read_config(tmp_path / "rem")["runner"], read_config(tmp_path / "rem")["model"]) == \
        ("claude-code", "claude-sonnet-5-5")


def test_the_notebook_language_is_a_setting_the_page_turns_are_told(tmp_path):
    from connectonion.rem.config import prepare, read_config, set_config
    from connectonion.rem.files import RemError
    from connectonion.rem.runner import language_note
    prepare(tmp_path)
    assert read_config(tmp_path)["language"] == "en"
    assert set_config(tmp_path, ["language", "zh"])["language"] == "zh"
    note = language_note(tmp_path)
    assert "`zh`" in note and "headings, Facts labels" in note and "original language" in note
    import pytest
    with pytest.raises(RemError, match="language tag"):
        set_config(tmp_path, ["language", "Chinese please"])


def test_a_config_saved_before_the_language_setting_reads_as_english(tmp_path):
    import yaml
    from connectonion.rem.config import default_config, read_config
    tmp_path.joinpath("config.yaml").write_text(
        yaml.safe_dump({k: v for k, v in default_config().items() if k != "language"}))
    assert read_config(tmp_path)["language"] == "en"


def test_speed_defaults_to_standard_for_new_and_existing_notebooks(tmp_path):
    """#3099: unattended nights have no one waiting; fast is Codex's priority tier."""
    import yaml
    from connectonion.rem.config import default_config, read_config
    assert read_config(tmp_path)["speed"] == "standard"
    old = default_config()
    old.pop("speed")
    saved = yaml.safe_dump(old)
    tmp_path.joinpath("config.yaml").write_text(saved)
    assert read_config(tmp_path)["speed"] == "standard"
    assert tmp_path.joinpath("config.yaml").read_text() == saved


def test_speed_override_is_saved_and_invalid_speed_saves_nothing(tmp_path):
    import pytest
    from connectonion.rem.config import read_config, set_config
    from connectonion.rem.files import RemError
    assert set_config(tmp_path, ["speed", "standard"])["speed"] == "standard"
    assert read_config(tmp_path)["speed"] == "standard"
    with pytest.raises(RemError, match="speed must be fast or standard"):
        set_config(tmp_path, ["speed", "turbo"])
    assert read_config(tmp_path)["speed"] == "standard"
    assert set_config(tmp_path, ["speed", "fast"])["speed"] == "fast"


def test_cli_can_set_speed_without_a_model_check(tmp_path, monkeypatch):
    import json
    import pytest
    from typer.testing import CliRunner
    from connectonion.cli.main import app
    from connectonion.rem.config import read_config
    monkeypatch.setattr("connectonion.rem.tier.check_and_record", lambda *args: pytest.fail("model called"))
    result = CliRunner().invoke(app, ["rem", "--root", str(tmp_path), "--json", "config", "set", "speed", "standard"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["config"]["speed"] == "standard"
    assert read_config(tmp_path)["speed"] == "standard"


def test_workers_must_be_between_one_and_32():
    import pytest
    from connectonion.rem.config import default_config, validate
    from connectonion.rem.files import RemError

    config = default_config()
    for workers in (0, 33):
        config["limits"]["workers"] = workers
        with pytest.raises(RemError):
            validate(config)
    for workers in (1, 32):
        config["limits"]["workers"] = workers
        assert validate(config)["limits"]["workers"] == workers


def test_cli_shows_and_sets_workers(tmp_path):
    import json
    from typer.testing import CliRunner
    from connectonion.cli.main import app
    from connectonion.rem.config import read_config

    runner = CliRunner()
    command = ["rem", "--root", str(tmp_path), "--json", "config"]
    initial = runner.invoke(app, command)
    assert initial.exit_code == 0, initial.output
    assert json.loads(initial.stdout)["data"]["config"]["limits"]["workers"] == 16
    changed = runner.invoke(app, [*command, "set", "limits.workers", "8"])
    assert changed.exit_code == 0, changed.output
    assert read_config(tmp_path)["limits"]["workers"] == 8
    shown = runner.invoke(app, command)
    assert shown.exit_code == 0, shown.output
    assert json.loads(shown.stdout)["data"]["config"]["limits"]["workers"] == 8


def test_daily_translations_limit_defaults_and_validates(tmp_path):
    import pytest
    import yaml
    from connectonion.rem.config import default_config, read_config, set_config
    from connectonion.rem.files import RemError
    old = default_config()
    del old['limits']['depth_slot_minutes']
    (tmp_path / 'config.yaml').write_text(yaml.safe_dump(old))
    assert read_config(tmp_path)['limits']['depth_slot_minutes'] == 60
    assert set_config(tmp_path, ['limits.depth_slot_minutes', '3'])['limits']['depth_slot_minutes'] == 3
    with pytest.raises(RemError, match='positive integers'):
        set_config(tmp_path, ['limits.depth_slot_minutes', '0'])


def test_old_luna_default_migrates_without_writing_and_explicit_choice_stays(tmp_path):
    import yaml
    from connectonion.rem.config import default_config, read_config, set_config
    old = default_config()
    old.pop("models", None)
    old["model"] = "gpt-6-luna"
    saved = yaml.safe_dump(old)
    (tmp_path / "config.yaml").write_text(saved)
    assert read_config(tmp_path)["model"] == "gpt-6-luna"
    assert read_config(tmp_path)["models"]["level1"] == "gpt-6-luna"
    assert (tmp_path / "config.yaml").read_text() == saved
    set_config(tmp_path, ["model", "gpt-6-luna"])
    assert read_config(tmp_path)["model"] == read_config(tmp_path)["models"]["level3"] == "gpt-6-luna"


def test_summary_model_setting_is_validated_and_does_not_check_page_tier(tmp_path, monkeypatch):
    import pytest
    from typer.testing import CliRunner
    from connectonion.cli.main import app
    from connectonion.rem.config import read_config, set_config
    from connectonion.rem.files import RemError
    monkeypatch.setattr("connectonion.rem.tier.check_and_record", lambda *a: pytest.fail("page tier check"))
    result = CliRunner().invoke(app, ["rem", "--root", str(tmp_path), "config", "set", "models.summary", "gpt-6-luna"])
    assert result.exit_code == 0, result.output
    assert read_config(tmp_path)["models"]["level1"] == "gpt-6-luna"
    with pytest.raises(RemError, match="level1 to models.level4"):
        set_config(tmp_path, ["models.summary", " "])


def test_config_and_status_show_model_roles(tmp_path):
    from typer.testing import CliRunner
    from connectonion.cli.main import app
    from connectonion.rem.config import set_config
    set_config(tmp_path, ["schedule.timezone", "UTC"])
    for command in ("config", "status"):
        result = CliRunner().invoke(app, ["rem", "--root", str(tmp_path), command])
        assert result.exit_code == 0, result.output
        assert any("gpt-6-luna" in line and "tag" in line
                   for line in result.output.splitlines()), result.output
        assert any("gpt-6.1-sol" in line and "investigate" in line
                   for line in result.output.splitlines()), result.output


def test_summary_default_stays_compatible_with_claude_fallback(tmp_path, monkeypatch):
    import yaml
    from connectonion.rem.config import default_config, prepare, read_config, set_config
    monkeypatch.setattr("connectonion.rem.runner.ready", lambda config: (
        ("Codex is not installed", "install codex") if config["runner"] == "codex" else ("", "")))
    root = tmp_path / "fresh"
    prepare(root)
    assert set(read_config(root)["models"].values()) == {"claude-sonnet-5-5"}
    old = default_config()
    old.update(runner="claude-code", model="claude-sonnet-5-5")
    old.pop("models")
    (root / "config.yaml").write_text(yaml.safe_dump(old))
    assert set(read_config(root)["models"].values()) == {"claude-sonnet-5-5"}
    set_config(root, ["models.summary", "default"])
    assert read_config(root)["models"]["level1"] == "default"


def test_runner_change_resets_levels_it_was_not_told(tmp_path):
    """A Claude model name cannot run on Codex: a runner change keeps only the
    levels named in the same command."""
    from connectonion.rem.config import LEVEL_MODELS, set_config
    settings = set_config(tmp_path, ["runner", "claude-code"])
    assert set(settings["models"].values()) == {"default"} and settings["model"] == "default"
    set_config(tmp_path, ["models.summary", "claude-sonnet-5-5"])
    settings = set_config(tmp_path, ["runner", "codex", "model", "gpt-6-astra"])
    assert settings["models"] == {**LEVEL_MODELS, "level3": "gpt-6-astra", "investigate": "gpt-6-astra"}


def test_abstract_round_limit_defaults_for_existing_notebooks(tmp_path):
    import yaml
    from connectonion.rem.config import default_config, read_config
    assert default_config()['limits'].get('abstract_rounds_per_night') == 6
    old = default_config()
    old['limits'].pop('abstract_rounds_per_night')
    saved = yaml.safe_dump(old)
    tmp_path.joinpath('config.yaml').write_text(saved)
    assert read_config(tmp_path)['limits']['abstract_rounds_per_night'] == 6
    assert tmp_path.joinpath('config.yaml').read_text() == saved


def test_abstract_round_limit_can_be_configured(tmp_path):
    from connectonion.rem.config import read_config, set_config
    assert set_config(tmp_path, ['limits.abstract_rounds_per_night', '3'])['limits']['abstract_rounds_per_night'] == 3
    assert read_config(tmp_path)['limits']['abstract_rounds_per_night'] == 3


def test_abstract_round_limit_rejects_nonpositive_and_noninteger_values():
    import pytest
    from connectonion.rem.config import default_config, validate
    from connectonion.rem.files import RemError
    for value in (0, -1, True, 1.5, '6'):
        config = default_config()
        config['limits']['abstract_rounds_per_night'] = value
        with pytest.raises(RemError, match='Limits must be positive integers'):
            validate(config)


def test_the_help_names_the_limits_a_new_notebook_really_gets():
    import re
    from pathlib import Path

    import connectonion
    from connectonion.rem.config import default_config

    page = (Path(connectonion.__file__).parent / "cli/commands/rem_help.md").read_text(encoding="utf-8")
    said = {name: int(value) for name, value in re.findall(r"^ +limits\.(\w+) +(\d+)\b", page, re.M)}
    limits = default_config()["limits"]
    assert {"runner_calls_per_day", "timeout_seconds"} <= said.keys()
    assert said == {name: limits[name] for name in said}
