"""`co fliggy` (#4241), offline: a stand-in for flyai that answers as Fliggy's own command pages document."""

import json
import subprocess
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import fliggy
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
SOON, LATER = [(date.today() + timedelta(days=days)).isoformat() for days in (10, 12)]
LEG = {"depStationName": "北京南", "depDateTime": f"{SOON} 08:00:00", "arrStationName": "上海虹桥", "arrDateTime": f"{SOON} 12:28:00",
       "marketingTransportNo": "G11", "seatClassName": "二等座"}
TICKET = {"adultPrice": "¥553.0", "journeys": [{"journeyType": "直达", "segments": [LEG], "totalDuration": "268分钟"}],
          "jumpUrl": "https://a.feizhu.com/0abc"}
HOTEL = {"name": "杭州望湖宾馆", "price": "¥618", "star": "豪华型", "score": "5.0", "address": "环城西路2号",
         "interestsPoi": "近西湖", "detailUrl": "https://a.feizhu.com/0hotel", "mainPic": "https://img.example/x.png"}


@pytest.fixture
def flyai(monkeypatch):
    """flyai.items is what Fliggy finds, or flyai.output the whole answer; flyai.failure is printed on stderr instead."""
    flyai = SimpleNamespace(items=[TICKET], output=None, failure=None, calls=[], settings={})

    def run(command, env, **options):
        flyai.calls.append(command[1:])
        flyai.key = env.get("FLYAI_API_KEY")
        if isinstance(flyai.failure, Exception):
            raise flyai.failure
        if flyai.failure is not None:
            return SimpleNamespace(returncode=1, stdout="", stderr=flyai.failure)
        answer = {"data": {"itemList": flyai.items}, "message": "success", "systemMessage": "hint", "status": 0}
        return SimpleNamespace(returncode=0, stdout=flyai.output or json.dumps(answer), stderr="")

    monkeypatch.delenv("FLYAI_API_KEY", raising=False)
    monkeypatch.setattr(fliggy.shutil, "which", lambda name: name)
    monkeypatch.setattr(fliggy.subprocess, "run", run)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: flyai.settings.get(name))
    return flyai


def co(*args):
    result = runner.invoke(app, ["fliggy", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def refused(*args):
    error = runner.invoke(app, ["fliggy", *args]).exception
    assert isinstance(error, ExperimentError), error
    return str(error)


def test_a_train_comes_with_price_times_booking_link_and_the_12306_check(flyai):
    answer = co("train", "北京", "上海", SOON, "--direct", "--seat", "second class", "--max-price", "600")
    [found] = answer["results"]
    assert (found["price_one_adult"], found["book_at"]) == ("¥553.0", "https://a.feizhu.com/0abc")
    assert found["ways"][0]["legs"][0]["number"] == "G11"
    assert "12306.cn" in answer["check"] and answer["read_at"] and "note" not in answer
    [asked] = flyai.calls
    assert asked == ["search-train", "--origin", "北京", "--destination", "上海", "--dep-date", SOON, "--journey-type", "1",
                     "--seat-class-name", "second class", "--max-price", "600", "--sort-type", "2"]


def test_a_return_flight_sorted_by_price_uses_flyais_numbers(flyai):
    co("flight", "Beijing", "Shanghai", SOON, "--back", LATER, "--sort", "cheapest")
    [asked] = flyai.calls
    assert asked[asked.index("--back-date") + 1] == LATER and asked[-2:] == ["--sort-type", "3"]


def test_a_hotel_keeps_what_helps_to_choose_and_drops_the_pictures(flyai):
    flyai.items = [HOTEL]
    answer = co("hotel", "杭州", "--from", SOON, "--to", LATER, "--near", "西湖", "--stars", "4")
    assert answer["results"][0]["price_one_night"] == "¥618" and "https://img" not in json.dumps(answer)
    assert (answer["from"], answer["to"]) == (SOON, LATER)


def test_ten_results_are_said_to_be_perhaps_not_all(flyai):
    flyai.items = [TICKET] * 10
    assert "10 at most" in co("train", "北京", "上海", SOON)["note"]


def test_nothing_found_is_not_told_as_nothing_there(flyai):
    flyai.items = []
    assert "does not prove" in co("flight", "北京", "上海", SOON)["note"]


@pytest.mark.parametrize("output", [
    '{"data": null, "message": "参数错误", "status": 1001}',
    '{"isError": true, "content": [{"type": "text", "text": "quota used up"}]}',
    '{"tool": "search_flight", "arguments": {}}',
    '{"data": {"itemList": ["text"]}, "status": 0}',
    "null", "<html>",
])
def test_a_refusal_is_an_error_although_flyai_exits_with_zero(flyai, output):
    flyai.output = output
    said = refused("flight", "北京", "上海", SOON)
    assert "refused this search" in said and output[:20] in said and "Next:" in said


@pytest.mark.parametrize("failure, said", [
    ("TypeError: fetch failed\n    at node:internal/x", "Cannot reach Fliggy"),
    ("MCP error: limit reached\n", "limit reached"),
    ("", "it gave no reason"),
    (subprocess.TimeoutExpired("flyai", 90), "No answer from Fliggy"),
])
def test_a_failure_is_one_line_with_a_next_step(flyai, failure, said):
    flyai.failure = failure
    message = refused("train", "北京", "上海", SOON)
    assert said in message and "Next:" in message and "node:internal" not in message


def test_the_saved_key_reaches_flyai_and_no_error(flyai):
    flyai.settings["FLYAI_API_KEY"] = "fake-secret"
    co("train", "北京", "上海", SOON)
    assert flyai.key == "fake-secret" and "fake-secret" not in str(flyai.calls)
    flyai.failure = "MCP HTTP 401: key fake-secret unknown"
    said = refused("train", "北京", "上海", SOON)
    assert "fake-secret" not in said and "co env unset FLYAI_API_KEY" in said


@pytest.mark.parametrize("args, said", [
    (["flight", "北京", "上海", "friday"], "not a date"),
    (["flight", "北京", "上海", "2020-01-08"], "in the past"),
    (["flight", "北京", "上海 & calc", SOON], "not a name"),
    (["train", "北京", "上海", SOON, "--number", "G1;ls"], "not a name"),
    (["flight", "北京", "上海", LATER, "--back", SOON], "is before the flight there"),
    (["hotel", "上海", "--from", LATER, "--to", SOON], "is not after"),
])
def test_input_that_cannot_work_is_refused_before_flyai_runs(flyai, args, said):
    message = refused(*args)
    assert said in message and "Next:" in message and not flyai.calls


def test_without_flyai_the_error_is_its_install_command(flyai, monkeypatch):
    monkeypatch.setattr(fliggy.shutil, "which", lambda name: None)
    assert "Next: npm install -g @fly-ai/flyai-cli" in refused("train", "北京", "上海", SOON)


def test_on_windows_node_runs_the_script_so_cmd_never_reads_the_input(monkeypatch, tmp_path):
    script = tmp_path / "node_modules/@fly-ai/flyai-cli/dist/flyai-bundle.cjs"
    script.parent.mkdir(parents=True)
    script.touch()
    monkeypatch.setattr(fliggy.shutil, "which", lambda name: str(tmp_path / f"{name}.CMD") if name == "flyai" else "node.exe")
    assert fliggy._program() == ["node.exe", str(script)]
