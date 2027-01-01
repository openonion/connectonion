"""`co flight` (#4349), offline: invented flights in the layouts that FlightAware and VariFlight document."""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
SYDNEY = {"code": "YSSY", "code_iata": "SYD", "timezone": "Australia/Sydney"}
SINGAPORE = {"code": "WSSS", "code_iata": "SIN", "timezone": "Asia/Singapore"}
# Tomorrow 20:00 UTC is the morning of the day after in Sydney, so the UTC date is the wrong one to compare.
LEAVES = (datetime.now(timezone.utc) + timedelta(days=1)).replace(hour=20, minute=0, second=0, microsecond=0)
DAY = str((LEAVES + timedelta(hours=10)).date())


def z(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def aware(late=None, leaves=LEAVES, **more):
    """One AeroAPI flight; late in minutes, or None when FlightAware has only the timetable."""
    lands = leaves + timedelta(hours=8)
    expected = {} if late is None else {"estimated_out": z(leaves + timedelta(minutes=late)), "estimated_in": z(lands + timedelta(minutes=late))}
    return {"ident": "XYZ12", "ident_iata": "XY12", "status": "Scheduled", "cancelled": False, "diverted": False, "origin": SYDNEY,
            "destination": SINGAPORE, "scheduled_out": z(leaves), "scheduled_in": z(lands), "terminal_origin": "1",
            "gate_origin": None, **expected, **more}


def vari(**more):
    return {"FlightNo": "XY34", "FlightDepcode": "PVG", "FlightArrcode": "SYD", "FlightState": "到达", "org_timezone": "28800",
            "dst_timezone": "39600", "FlightDeptimePlanDate": "2026-02-14 20:00:00", "FlightArrtimePlanDate": "2026-02-15 09:00:00",
            "FlightDeptimeReadyDate": "", "FlightArrtimeReadyDate": "2026-02-15 09:30:00", "FlightDeptimeDate": "2026-02-14 20:25:00",
            "FlightArrtimeDate": "", "CheckinTable": "A03-A11", "BoardGate": "C97", "BaggageID": "", "FlightHTerminal": "T2", **more}


@pytest.fixture
def sky(monkeypatch, tmp_path):
    """Both providers, with answers a test can replace. sky.calls holds what was asked."""
    sky = SimpleNamespace(calls=[], settings={"FLIGHTAWARE_API_KEY": "aware-key"}, flights=[aware()],
                          vari={"code": 200, "message": "Success", "data": [vari()]}, folder=tmp_path / "co")

    def respond(method, url, **kwargs):
        sky.calls.append((url, kwargs))
        return httpx.Response(200, json=sky.vari if method == "POST" else {"links": None, "num_pages": 1, "flights": sky.flights})

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: sky.settings.get(name))
    monkeypatch.setattr(environment, "global_config_dir", lambda: sky.folder)
    return sky


def ask(*args, day=DAY):
    result = runner.invoke(app, ["flight", *args, "--date", day])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args, day=DAY):
    error = runner.invoke(app, ["flight", *args, "--date", day]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_the_date_is_the_one_on_the_clock_of_the_airport_it_leaves_from(sky):
    sky.flights = [aware(late=25), aware(leaves=LEAVES - timedelta(days=1)), aware(leaves=LEAVES + timedelta(days=1))]
    [leg] = ask("status", "xy 12")["flights"]
    assert leg["departure_scheduled"].startswith(DAY) and leg["departure_scheduled"][19:] in ("+10:00", "+11:00")
    assert (leg["from"], leg["to"], leg["departure_late_minutes"], leg["arrival_late_minutes"]) == ("SYD", "SIN", 25, 25)
    url, sent = sky.calls[0]
    assert url.endswith("/flights/XY12") and sent["headers"]["x-apikey"] == "aware-key"


def test_only_a_timetable_is_not_told_as_on_time(sky):
    answer = ask("status", "XY12")
    assert answer["flights"][0]["departure_late_minutes"] is None
    assert "Nobody has said yet" in answer["note"]


@pytest.mark.parametrize("fields,state", [
    ({"status": "Cancelled", "cancelled": True}, "cancelled"),
    ({"status": "result unknown", "cancelled": True}, "unknown"),
    ({"status": "Scheduled", "cancelled": True}, "unknown"),
    ({"status": "Scheduled / Delayed"}, "delayed"),
    ({"status": "Taxiing / Left Gate", "actual_out": z(LEAVES)}, "departed"),
    ({"status": "En Route / On Time", "actual_off": z(LEAVES)}, "departed"),
    ({"status": "Arrived / Gate Arrival"}, "arrived"),
    ({"status": "En Route", "diverted": True}, "diverted"),
    ({"status": "A word nobody knows"}, "unknown"),
])
def test_a_flight_is_cancelled_only_when_flightaware_says_so_in_words(sky, fields, state):
    sky.flights = [aware(**fields)]
    answer = ask("status", "XY12")
    assert (answer["flights"][0]["state"], answer["flights"][0]["provider_says"]) == (state, fields["status"])
    assert ("does not mean on time" in answer.get("note", "")) == (state == "unknown")


def test_a_flight_still_called_scheduled_long_after_it_should_have_left_is_unknown(sky):
    left = datetime.now(timezone.utc) - timedelta(hours=3)
    sky.flights = [aware(leaves=left)]
    assert ask("status", "XY12", day=str(left.astimezone(ZoneInfo("Australia/Sydney")).date()))["flights"][0]["state"] == "unknown"


def test_a_flight_weeks_away_costs_no_look_up_at_flightaware(sky):
    answer = ask("status", "XY12", day=str((datetime.now(timezone.utc) + timedelta(days=20)).date()))
    assert answer["flights"] == [] and "says nothing about whether it flies" in answer["note"]
    assert sky.calls == []


def test_variflight_times_are_on_each_airports_own_clock(sky):
    sky.settings = {"VARIFLIGHT_API_KEY": "vari-key"}
    answer = ask("status", "XY34", day="2026-02-14")
    [leg] = answer["flights"]
    assert answer["provider"] == "variflight" and leg["state"] == "arrived" and leg["provider_says"] == "到达"
    assert leg["departure_actual"] == "2026-02-14T20:25:00+08:00" and leg["departure_late_minutes"] == 25
    assert leg["arrival_expected"] == "2026-02-15T09:30:00+11:00" and leg["arrival_late_minutes"] == 30
    assert (leg["departure_gate"], leg["check_in_desks"], leg["baggage_belt"]) == ("C97", "A03-A11", None)
    assert sky.calls[0][1]["json"] == {"endpoint": "flight", "params": {"fnum": "XY34", "date": "2026-02-14"}}


@pytest.mark.parametrize("said,state", [("提前取消", "cancelled"), ("登机结束", "unknown"), (None, "unknown")])
def test_a_variflight_state_without_a_translation_is_unknown(sky, said, state):
    sky.settings["VARIFLIGHT_API_KEY"] = "vari-key"
    sky.vari["data"] = [vari(FlightState=said)]
    assert ask("status", "XY34", "--provider", "variflight", day="2026-02-14")["flights"][0]["state"] == state


def test_a_variflight_refusal_is_an_error_and_no_data_is_not(sky):
    sky.settings = {"VARIFLIGHT_API_KEY": "vari-key"}
    sky.vari = {"code": 403, "message": "insufficient balance"}
    assert "insufficient balance" in failure("status", "XY34")
    sky.vari = {"error_code": 10, "error": "No data"}
    assert ask("status", "XY34")["flights"] == []


@pytest.mark.parametrize("args,said", [(["123"], "not a flight number"), (["XY12/../x"], "not a flight number"),
                                       (["XY12", "--provider", "ctrip"], "not one of flightaware")])
def test_wrong_input_is_refused_before_a_look_up_is_spent(sky, args, said):
    assert said in failure("status", *args)
    assert sky.calls == []


def test_no_key_names_the_setting(sky):
    sky.settings = {}
    assert "co env set FLIGHTAWARE_API_KEY" in failure("status", "XY12")


def test_a_change_is_told_once(sky):
    first = ask("watch", "XY12")
    assert first["changes"] == [] and first["first_look"][0]["flight"] == "XY12"
    sky.flights = [aware(late=45, gate_origin="24", status="Scheduled / Delayed")]
    second = ask("watch", "XY12")
    assert [(change["what"], change["now"]) for change in second["changes"][:2]] == [("state", "delayed"), ("departure_gate", "24")]
    assert second["changes"][2]["late_minutes"] == 45 and second["look_ups"] == 2
    assert ask("watch", "XY12")["changes"] == []


def test_small_moves_add_up_until_they_are_worth_telling(sky):
    ask("watch", "XY12")
    sky.flights = [aware(late=6)]
    assert ask("watch", "XY12")["changes"] == []
    sky.flights = [aware(late=12)]
    assert [change["late_minutes"] for change in ask("watch", "XY12")["changes"]] == [12, 12]


def test_a_flight_that_vanishes_from_the_answer_becomes_unknown_once(sky):
    ask("watch", "XY12")
    sky.flights = []
    answer = ask("watch", "XY12")
    assert [(change["was"], change["now"]) for change in answer["changes"]] == [("scheduled", "unknown")]
    assert "does not mean on time" in answer["note"]
    assert ask("watch", "XY12")["changes"] == []


def test_old_watches_are_dropped_from_the_file(sky):
    sky.folder.mkdir()
    path = sky.folder / "flight-watch.json"
    path.write_text(json.dumps({"2020-01-01 XY12 flightaware": {"legs": {}, "look_ups": 9}}), encoding="utf-8")
    ask("watch", "XY12")
    assert list(json.loads(path.read_text(encoding="utf-8"))) == [f"{DAY} XY12 flightaware"]
