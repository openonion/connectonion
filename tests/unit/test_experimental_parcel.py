"""`co parcel` (#4261), offline: a stand-in for kd100 that answers in the shapes its own guide documents."""

import json
import subprocess
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import parcel
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
SF = {"name": "顺丰速运", "com": "shunfeng", "sign": "sf", "totalprice": 18, "arriveTipsDate": "明天", "priceInfo": "18元"}
ZTO = {"name": "中通快递", "com": "zhongtong", "sign": "zt", "totalprice": 9.5, "arriveTipsDate": "后天", "priceInfo": "9.5元"}
UNPRICED = {"name": "某快递", "com": "other", "totalprice": None}
STEPS = [{"time": "2026-12-26 08:10:00", "context": "派件中"}, {"time": "2026-12-25 21:00:00", "context": "已揽收"}]


@pytest.fixture
def kd100(monkeypatch):
    """kd100.data is what it answers, kd100.failure what it prints on stderr instead; kd100.calls is what was run."""
    kd100 = SimpleNamespace(data=[], failure=None, calls=[])

    def run(command, **options):
        kd100.calls.append(command[1:])
        if isinstance(kd100.failure, Exception):
            raise kd100.failure
        if kd100.failure is not None:
            return SimpleNamespace(returncode=1, stdout="", stderr=kd100.failure)
        return SimpleNamespace(returncode=0, stdout=json.dumps({"status": 200, "message": "ok", "data": kd100.data}), stderr="")

    monkeypatch.setattr(parcel.shutil, "which", lambda name: name)
    monkeypatch.setattr(parcel.subprocess, "run", run)
    return kd100


def co(*args):
    result = runner.invoke(app, ["parcel", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def refused(*args):
    error = runner.invoke(app, ["parcel", *args]).exception
    assert isinstance(error, ExperimentError), error
    return str(error)


def test_price_lists_the_cheapest_first_and_what_has_no_price_last(kd100):
    kd100.data = [UNPRICED, SF, ZTO]
    answer = co("price", "深圳市", "北京市", "--weight", "0.5")
    assert [one["carrier"] for one in answer["carriers"]] == ["zhongtong", "shunfeng", "other"]
    assert answer["carriers"][0]["price_yuan"] == 9.5 and answer["weight_kg"] == 0.5 and answer["read_at"]
    assert kd100.calls == [["companies", "深圳市", "北京市", "0.5"]]


def test_a_weight_of_zero_is_refused_because_kd100_would_price_one_kilogram(kd100):
    assert runner.invoke(app, ["parcel", "price", "深圳市", "北京市", "--weight", "0"]).exit_code == 2
    assert not kd100.calls


@pytest.mark.parametrize("city", ["深圳&calc", "--base-url", "", "%PATH%"])
def test_what_is_not_a_city_is_refused_before_kd100_runs(kd100, city):
    assert "not a city name" in refused("price", "--", city, "北京市")
    assert not kd100.calls


def test_no_carrier_says_how_to_write_the_city(kd100):
    assert "深圳市" in refused("price", "Nowhere", "北京市")


def test_track_shows_the_state_in_words_and_every_step(kd100):
    kd100.data = {"com": "yuantong", "nu": "YT1234567890", "state": "5", "data": STEPS}
    answer = co("track", "YT1234567890")
    assert (answer["carrier"], answer["state"]) == ("yuantong", "out for delivery")
    assert answer["steps"][0] == {"time": "2026-12-26 08:10:00", "what": "派件中"}
    assert kd100.calls == [["order", "track", "YT1234567890"]]


def test_a_bare_list_of_steps_is_read_too_and_claims_no_state(kd100):
    kd100.data = STEPS
    answer = co("track", "YT1234567890", "--carrier", "yuantong")
    assert answer["state"] is None and len(answer["steps"]) == 2 and answer["carrier"] == "yuantong"
    assert kd100.calls[0][-2:] == ["--com", "yuantong"]


def test_a_state_code_nobody_documented_is_passed_on_as_it_is(kd100):
    kd100.data = {"state": "77", "data": STEPS}
    assert co("track", "YT1234567890")["state"] == "77"


@pytest.mark.parametrize("args", [["-x12345"], ["12"], ["SF 123 456"], ["SF1234567890", "--carrier", "SF Express"]])
def test_what_is_not_a_number_or_carrier_code_is_refused_before_kd100_runs(kd100, args):
    said = refused("track", "--", args[0]) if len(args) == 1 else refused("track", *args)
    assert "is not a" in said and not kd100.calls


def test_nothing_found_for_sf_names_the_phone_digits_and_for_others_the_carrier(kd100):
    kd100.data = {"com": "shunfeng", "data": []}
    assert "last four digits" in refused("track", "SF1234567890")
    said = refused("track", "YT1234567890")
    assert "last four digits" not in said and "--carrier" in said


def test_not_signed_in_names_the_login(kd100):
    kd100.failure = "Warning: old way\n" + json.dumps(
        {"status": 401, "message": "未登录，请先执行 kuaidi100-cli auth login", "keyRequired": True})
    assert "Next: kd100 auth login --open" in refused("track", "YT1234567890")


def test_a_refused_sign_in_logs_out_first_because_a_login_alone_does_nothing(kd100):
    kd100.failure = json.dumps({"status": 403, "message": "token expired"})
    assert "kd100 auth logout, then kd100 auth login --open" in refused("track", "YT1234567890")


@pytest.mark.parametrize("failure, said", [
    (json.dumps({"status": 500, "message": "socket hang up"}), "socket hang up"),
    ("SyntaxError: Unexpected token {", "SyntaxError"),
    ("", "exit code 1"),
    (subprocess.TimeoutExpired("kd100", 90), "No answer from kd100"),
])
def test_a_failure_is_one_line_with_a_next_step(kd100, failure, said):
    kd100.failure = failure
    message = refused("price", "深圳市", "北京市")
    assert said in message and "Next:" in message


@pytest.mark.parametrize("data", [{"list": []}, "text", ["text"], None])
def test_an_answer_of_a_strange_shape_shows_the_command_to_read_it_with(kd100, data):
    kd100.data = data
    assert "kd100 companies 深圳市 北京市 1.0" in refused("price", "深圳市", "北京市")


def test_without_kd100_the_error_is_its_install_command(monkeypatch):
    monkeypatch.setattr(parcel.shutil, "which", lambda name: None)
    assert "Next: npm install -g @kuaidi100-user/cli" in refused("price", "深圳市", "北京市")


def test_on_windows_node_runs_the_script_so_cmd_never_reads_the_input(monkeypatch, tmp_path):
    script = tmp_path / "node_modules/@kuaidi100-user/cli/dist/index.js"
    script.parent.mkdir(parents=True)
    script.touch()
    monkeypatch.setattr(parcel.shutil, "which", lambda name: str(tmp_path / f"{name}.CMD") if name == "kd100" else "node.exe")
    assert parcel._program() == ["node.exe", str(script)]
