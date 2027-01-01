"""co garmin, offline: invented keys, invented answers, and a ZIP as Garmin sends it."""

import base64
import io
import json
import time
import zipfile

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import garmin
from connectonion.cli.main import app

runner = CliRunner()


def token(hours):
    part = base64.urlsafe_b64encode(json.dumps({"exp": time.time() + hours * 3600}).encode()).decode().rstrip("=")
    return f"e30.{part}.invented"


def packed(**files):
    file = io.BytesIO()
    with zipfile.ZipFile(file, "w") as archive:
        for name, text in files.items():
            archive.writestr(name.replace("_", "."), text)
    return file.getvalue()


@pytest.fixture
def server(monkeypatch, tmp_path):
    said = {"asked": [], "tokens": [httpx.Response(200, text=token(24)), httpx.Response(200, text=token(24))],
            "answers": [httpx.Response(200, json=[{"activityId": 1}])]}

    def respond(method, url, headers=None, params=None, **kwargs):
        said["asked"].append((method, url.removeprefix(garmin.API), params, headers))
        return said["tokens" if method == "POST" else "answers"].pop(0)

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: said.get("key", "invented-key"))
    monkeypatch.setattr(environment, "global_config_dir", lambda: tmp_path / "co")
    return said


def run(*args):
    return runner.invoke(app, ["garmin", *args])


@pytest.mark.parametrize("args,path,params", [
    (["activities", "--since", "2026-12-01", "--type", "running"], "/activitylist-service/activities/search/activities",
     {"start": 0, "limit": 20, "startDate": "2026-12-01", "activityType": "running"}),
    (["activity", "12"], "/activity-service/activity/12", {}),
    (["sleep", "--since", "2026-12-01", "--until", "2026-12-07"], "/sleep-service/sleep/dailySleepSummariesByDate",
     {"startDate": "2026-12-01", "endDate": "2026-12-07"}),
    (["health", "--day", "2026-12-24"], "/usersummary-service/v2/dailysummaries",
     {"startDate": "2026-12-24", "endDate": "2026-12-24"}),
    (["heart", "--day", "2026-12-24"], "/wellness-service/wellness/dailyHeartRate", {"date": "2026-12-24"}),
])
def test_each_command_asks_the_path_of_garmins_own_client(server, args, path, params):
    result = run(*args)
    assert result.exit_code == 0, result.output
    assert server["asked"][-1][:3] == ("GET", path, params)
    assert json.loads(result.stdout) == [{"activityId": 1}]


def test_the_key_is_traded_once_and_never_shown(server):
    server["answers"] *= 2
    output = run("activity", "1").output + run("activity", "1").output
    assert [method for method, *_ in server["asked"]] == ["POST", "GET", "GET"]
    assert server["asked"][0][3]["Authorization"] == "ApiKey invented-key"
    assert "invented-key" not in output and ".invented" not in output


def test_a_token_that_garmin_took_back_is_replaced_once(server):
    server["answers"].insert(0, httpx.Response(401))
    assert run("activity", "1").exit_code == 0
    assert [method for method, *_ in server["asked"]] == ["POST", "GET", "POST", "GET"]


@pytest.mark.parametrize("status", [400, 401, 403])
def test_a_key_that_ended_names_the_page_for_a_new_one(server, status):
    server["tokens"] = [httpx.Response(status, json={"message": "invented-key"})]
    said = str(run("activity", "1").exception)
    assert garmin.KEYS in said and "invented-key" not in said


def test_a_short_token_means_the_key_itself_is_ending(server):
    server["tokens"] = [httpx.Response(200, text=token(5))]
    assert "key ends in 5 hours" in run("activity", "1").stderr


def test_a_page_instead_of_a_token_is_one_line(server):
    server["tokens"] = [httpx.Response(200, text="<html>Back soon</html>")]
    assert "no token" in str(run("activity", "1").exception)


def test_a_page_instead_of_data_is_one_line(server):
    server["answers"] = [httpx.Response(200, text="<html>Back soon</html>")]
    assert "run it again later" in str(run("activity", "1").exception)


@pytest.mark.parametrize("args", [
    ["activity", "../1"], ["activity", "one"], ["activities", "--since", "last week"], ["heart", "--day", "2026-02-30"],
    ["sleep", "--since", "2026-12-07", "--until", "2026-12-01"]])
def test_what_is_no_day_or_number_is_refused_before_garmin_is_asked(server, args):
    assert run(*args).exit_code == 2
    assert not server["asked"]


def test_a_full_page_says_how_to_go_on(server):
    server["answers"] = [httpx.Response(200, json=[{"activityId": n} for n in range(3)])]
    assert "--start 6" in run("activities", "-n", "3", "--start", "3").stderr


def test_a_night_without_the_watch_is_an_empty_list_with_a_reason(server):
    server["answers"] = [httpx.Response(204)]
    result = run("sleep", "--since", "2026-12-01")
    assert json.loads(result.stdout) == [] and "synced" in result.stderr


def test_the_recording_is_taken_out_of_the_zip(server, tmp_path):
    server["answers"] = [httpx.Response(200, content=packed(run_fit="heartbeats"))]
    target = tmp_path / "morning.fit"
    result = run("activity", "1", "--output", str(target))
    assert target.read_text() == "heartbeats"
    assert json.loads(result.stdout) == {"saved": str(target), "original": "run.fit", "bytes": 10}


@pytest.mark.parametrize("content,name,said", [
    (packed(run_gpx="x"), "run.fit", "run.gpx"), (packed(a_fit="x", b_fit="y"), "run.fit", "a.fit, b.fit"),
    (packed(), "run.fit", "nothing"), (b"<html>", "run.fit", "not a ZIP")])
def test_a_recording_of_another_kind_is_not_saved_under_a_false_name(server, tmp_path, content, name, said):
    server["answers"] = [httpx.Response(200, content=content)]
    assert said in str(run("activity", "1", "--output", str(tmp_path / name)).exception)
    assert not (tmp_path / name).exists()


def test_a_file_that_is_there_is_kept_and_garmin_is_not_asked(server, tmp_path):
    (tmp_path / "run.fit").write_text("mine")
    assert "--force" in str(run("activity", "1", "--output", str(tmp_path / "run.fit")).exception)
    assert (tmp_path / "run.fit").read_text() == "mine" and not server["asked"]


def test_no_key_yet_names_the_setting(server):
    server["key"] = ""
    assert "co env set GARMIN_PERSONAL_API_KEY" in str(run("heart", "--day", "2026-12-24").exception)
