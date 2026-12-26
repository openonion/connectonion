"""`co kaggle` (#4288), offline: Kaggle's program is a stand-in with invented datasets."""

import json
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import kaggle
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
REVIEWS = {"ref": "ada/reviews", "title": "Reviews", "size": 20017, "lastUpdated": "2026-11-02T00:00:00",
           "downloadCount": 812, "voteCount": 31, "usabilityRating": 0.94}


@pytest.fixture
def program(monkeypatch):
    """Kaggle's program. answers maps a word of the command to (exit code, stdout, stderr); calls holds what ran."""
    fake = SimpleNamespace(calls=[], installed=True, env=None, answers={
        "list": (0, json.dumps([REVIEWS]), ""),
        "files": (0, json.dumps([{"name": "reviews.csv", "size": 20017}]), ""),
        "download": (0, "Dataset URL: https://www.kaggle.com/datasets/ada/reviews\nLicense(s): CC0-1.0\n", ""),
        "submission-limits": (0, '{"numToday": 1, "numTotal": 7, "numAllowedNow": 4}', ""),
        "submit": (0, "Submission ref: 4711\nSuccessfully submitted to Demo", ""),
    })

    def run(words, **kwargs):
        fake.calls.append(words)
        fake.env = kwargs["env"]
        answer = next(answer for word, answer in fake.answers.items() if word in words)
        code, out, err = answer.pop(0) if isinstance(answer, list) else answer
        return SimpleNamespace(returncode=code, stdout=out, stderr=err)

    monkeypatch.setattr(kaggle.shutil, "which", lambda name: name if fake.installed else None)
    monkeypatch.setattr(kaggle.subprocess, "run", run)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", {"KAGGLE_API_TOKEN": "from-co-env"}.get)
    return fake


def ask(*words):
    result = runner.invoke(app, ["kaggle", *map(str, words)])
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout.splitlines()[0])


def refused(*words):
    result = runner.invoke(app, ["kaggle", *map(str, words)])
    assert isinstance(result.exception, ExperimentError), result.output
    return str(result.exception)


def test_the_line_before_the_json_is_read_as_more_pages(program):
    program.answers["list"] = (0, "Next Page Token = a[b\n" + json.dumps([REVIEWS]), "")
    found = ask("datasets", "customer reviews")
    assert found["there_are_more"] and found["datasets"][0]["dataset"] == "ada/reviews"
    assert found["datasets"][0]["size"] == "20 KB" and program.env["KAGGLE_API_TOKEN"] == "from-co-env"


def test_the_sentence_for_nothing_found_is_an_empty_list(program):
    program.answers["list"] = (0, "No datasets found\n", "")
    assert ask("datasets", "zzz") == {"datasets": [], "there_are_more": False}


def test_an_error_that_comes_as_a_success_is_still_an_error(program):
    program.answers["files"] = (0, "Dataset is being processed", "")
    assert "Dataset is being processed" in refused("get", "ada/reviews", "--output", "data")


def test_a_missing_program_says_how_to_get_it(program):
    program.installed = False
    assert "Next: pip install kaggle" in refused("datasets", "x")


def test_signed_out_is_two_lines_and_not_the_whole_lecture(program):
    program.answers["list"] = (1, "", "Authentication required to call the Kaggle API.\n\nFirst, you will need a Kaggle account.")
    assert refused("datasets", "x") == \
        "kaggle answered: Authentication required to call the Kaggle API. Next: kaggle auth login"


def test_an_old_kaggle_is_told_to_upgrade(program):
    program.answers["list"] = (2, "", "kaggle: error: unrecognized arguments: --format json")
    assert "pip install --upgrade kaggle" in refused("datasets", "x")


def test_get_adds_up_every_page_and_names_the_license(program, tmp_path):
    program.answers["files"] = [(0, 'Next Page Token = p2\n[{"name": "a.csv", "size": 1500000}]', ""),
                                (0, '[{"name": "b/c.csv", "size": 500000}]', "")]
    found = ask("get", "ada/reviews", "--output", tmp_path / "new")
    assert found["size"] == "2 MB" and found["files"] == 2 and found["license"] == "CC0-1.0"
    assert "--page-token=p2" in program.calls[1] and f"--path={tmp_path / 'new'}" in program.calls[2]


def test_a_dry_run_downloads_nothing(program, tmp_path):
    assert ask("get", "ada/reviews", "--output", tmp_path, "--dry-run")["names"] == ["reviews.csv"]
    assert not any("download" in words for words in program.calls)


def test_a_file_that_is_there_is_not_replaced(program, tmp_path):
    (tmp_path / "reviews.csv").write_text("mine", encoding="utf-8")
    assert "is already there" in refused("get", "ada/reviews", "--output", tmp_path)
    assert not any("download" in words for words in program.calls)


def test_a_dataset_that_would_fill_the_disk_is_not_started(program, tmp_path, monkeypatch):
    monkeypatch.setattr(kaggle.shutil, "disk_usage", lambda path: SimpleNamespace(free=30000))
    assert "30 KB are free" in refused("get", "ada/reviews", "--output", tmp_path / "not" / "made")
    assert not any("download" in words for words in program.calls)


@pytest.mark.parametrize("name", ["reviews", "--help/x", "a/b/c", "https://www.kaggle.com/datasets/ada/reviews"])
def test_what_is_no_dataset_name_is_refused_before_kaggle_is_asked(program, name):
    result = runner.invoke(app, ["kaggle", "get", "--output", "data", "--", name])
    assert "is not a dataset name" in str(result.exception) and program.calls == []


def test_submit_shows_the_tries_left_and_sends_nothing(program, tmp_path):
    result = tmp_path / "result.csv"
    result.write_text("id,x", encoding="utf-8")
    shown = ask("submit", "titanic", result)
    assert shown["body"]["tries_left_today"] == 4 and "cannot be taken back" in shown["note"]
    assert not any("submit" in words for words in program.calls)


def test_submit_with_yes_sends_the_file_under_its_name(program, tmp_path):
    result = tmp_path / "result.csv"
    result.write_text("id,x", encoding="utf-8")
    assert "Submission ref: 4711" in ask("submit", "titanic", result, "--yes")["kaggle_says"]
    assert program.calls[-1][-1] == "--message=result.csv" and f"--file={result}" in program.calls[-1]


def test_a_missing_result_file_is_said_before_kaggle_is_asked(program, tmp_path):
    assert "no such file" in refused("submit", "titanic", tmp_path / "result.csv") and program.calls == []
