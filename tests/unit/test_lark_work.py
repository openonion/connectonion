"""co lark work / co feishu work hand lark-cli one call per command, on a profile of the right brand (#351)."""

import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api, lark_work, native
from connectonion.cli.main import app

runner = CliRunner()
LARK = {"name": "acme", "brand": "lark", "active": True}
FEISHU = {"name": "acme-cn", "brand": "feishu", "active": False}


@pytest.fixture
def cli(monkeypatch):
    """lark-cli as a stand-in: `profiles` is what it lists, `calls` what it was asked to do."""
    fake = SimpleNamespace(profiles=[LARK, FEISHU], calls=[])

    def answer(args, **kwargs):
        if args[1:] == ["profile", "list"]:
            return SimpleNamespace(returncode=0, stdout=json.dumps(fake.profiles), stderr="")
        fake.calls.append(args[1:])
        return SimpleNamespace(returncode=0)

    for module in (native, lark_work):
        monkeypatch.setattr(module.shutil, "which", lambda name: "/bin/" + name)
    monkeypatch.setattr(native.subprocess, "run", answer)
    return fake


def here(text):
    return datetime.fromisoformat(text).astimezone().isoformat()


ME = ["--profile", "acme", "--as", "user"]
ANY = ["--profile", "acme"]
JSON = ["--format", "json"]
BASE = "https://example.larksuite.com/base/BAS1?table=tbl2&view=v"


@pytest.mark.parametrize("args, expected", [
    (["people", "Ann; no shell"], ["contact", "+search-user", *ME, "--query", "Ann; no shell"]),
    (["calendar", "--from", "2027-01-04", "--to", "2027-01-08"],
     ["calendar", "+agenda", *ME, "--start", here("2027-01-04T00:00:00"), "--end", here("2027-01-08T23:59:59")]),
    (["calendar", "--from", "2027-01-04"],
     ["calendar", "+agenda", *ME, "--start", here("2027-01-04T00:00:00"), "--end", here("2027-01-04T23:59:59")]),
    (["tasks"], ["task", "+get-my-tasks", "--complete=false", *ME]),
    (["tasks", "--done", "--search", "x"], ["task", "+get-my-tasks", "--complete=true", *ME, "--query", "x"]),
    (["docs", "plan"], ["docs", "+search", *ME, "--query", "plan", "--page-size", "15"]),
    (["doc", "D1"], ["docs", "+fetch", *ANY, "--doc", "D1", "--doc-format", "markdown"]),
    (["base", BASE], ["base", "+record-list", *ANY, "--base-token", "BAS1", "--table-id", "tbl2",
                      "--limit", "100", "--offset", "0"]),
    (["base", "BAS1", "--table", "Leads"], ["base", "+record-list", *ANY, "--base-token", "BAS1", "--table-id", "Leads",
                                            "--limit", "100", "--offset", "0"]),
    (["base", BASE, "--tables"], ["base", "+table-list", *ANY, "--base-token", "BAS1", "--limit", "100", "--offset", "0"]),
    (["base", "BAS1"], ["base", "+table-list", *ANY, "--base-token", "BAS1", "--limit", "100", "--offset", "0"]),
])
def test_a_read_is_one_call(args, expected, cli):
    result = runner.invoke(app, ["lark", "work", *args])
    assert result.exit_code == 0, result.output
    assert cli.calls == [expected + JSON]


NOON = str(int(datetime(2027, 1, 5, 12, tzinfo=timezone.utc).timestamp() * 1000))


@pytest.mark.parametrize("args, expected", [
    (["event-create", "Review", "--start", "2027-01-05 14:00", "--end", "2027-01-05 15:00", "--invite", "ou_1",
      "--invite", "oc_2", "--input-file", "-"],
     ["calendar", "+create", *ME, "--summary", "Review", "--start", here("2027-01-05T14:00:00"),
      "--end", here("2027-01-05T15:00:00"), "--attendee-ids", "ou_1,oc_2", "--description", "details"]),
    (["task-create", "Send it", "--due", "2027-01-05"],
     ["task", "+create", *ME, "--summary", "Send it",
      "--data", json.dumps({"due": {"timestamp": NOON, "is_all_day": True}})]),
    (["task-create", "Send it", "--due", "2027-01-05 18:00", "--assign", "ou_1", "--input-file", "-"],
     ["task", "+create", *ME, "--summary", "Send it", "--assignee", "ou_1", "--description", "details",
      "--due", here("2027-01-05T18:00:00")]),
    (["task-done", "G1"], ["task", "+complete", *ME, "--task-id", "G1"]),
    (["base-add", BASE, "--record", '{"名称": "Acme"}'],
     ["base", "+record-upsert", *ANY, "--base-token", "BAS1", "--table-id", "tbl2", "--json", '{"名称": "Acme"}']),
])
def test_a_write_previews_and_calls_only_with_yes(args, expected, cli):
    preview = runner.invoke(app, ["lark", "work", *args], input="details")
    assert preview.exit_code == 0, preview.output
    assert "preview" in json.loads(preview.stdout) and not cli.calls
    if "--due" in args:
        assert json.loads(preview.stdout)["body"]["due"] == args[args.index("--due") + 1]
    assert runner.invoke(app, ["lark", "work", *args, "--yes"], input="details").exit_code == 0
    assert cli.calls == [expected + JSON]


@pytest.mark.parametrize("args", [
    ["event-create", "x", "--start", "2027-01-05", "--end", "2027-01-05 15:00"],
    ["event-create", "x", "--start", "2027-01-05 15:00", "--end", "2027-01-05 14:00"],
    ["task-create", "x", "--due", "Tuesday"],
    ["task-create", "x", "--due", "2027-13-45"],
    ["base", "https://example.larksuite.com/wiki/W1"],
    ["base", "https://example.larksuite.com/docx/D1"],
    ["base-add", "BAS1", "--record", '{"Name": "x"}'],
    ["base-add", BASE, "--record", "Name=x"],
    ["base-add", BASE, "--record", "[]"],
])
def test_an_unclear_request_is_refused_before_lark_cli_is_called(args, cli):
    assert runner.invoke(app, ["lark", "work", *args]).exit_code == 2
    assert not cli.calls


def test_each_brand_uses_its_own_profile_even_when_the_other_is_active(cli):
    assert runner.invoke(app, ["feishu", "work", "tasks"]).exit_code == 0
    assert cli.calls[0][3:5] == ["--profile", "acme-cn"]


def test_several_profiles_of_one_brand_are_listed_not_guessed(cli):
    cli.profiles = [LARK, FEISHU, {**FEISHU, "name": "other-cn"}]
    failure = runner.invoke(app, ["feishu", "work", "tasks"]).exception
    assert isinstance(failure, api.ExperimentError) and "acme-cn, other-cn" in str(failure) and not cli.calls
    assert runner.invoke(app, ["feishu", "work", "tasks", "--profile", "other-cn"]).exit_code == 0
    assert cli.calls[0][3:5] == ["--profile", "other-cn"]


def test_no_profile_of_the_brand_never_falls_back_to_the_other(cli):
    cli.profiles = [LARK]
    failure = runner.invoke(app, ["feishu", "work", "tasks"]).exception
    assert isinstance(failure, api.ExperimentError) and "no feishu profile" in str(failure) and not cli.calls


def test_missing_lark_cli_is_one_line(monkeypatch):
    monkeypatch.setattr(lark_work.shutil, "which", lambda name: None)
    failure = runner.invoke(app, ["lark", "work", "tasks"]).exception
    assert isinstance(failure, api.ExperimentError) and "npm install" in str(failure)
