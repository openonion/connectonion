"""`co twilio hold` (#4399), offline: Twilio's command line replaced by a small account, with invented numbers."""

import json
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import twilio_hold
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
QUEUE, ME, OURS = "+61255500100", "+61400000000", "+15017122661"
HOLD = ["+61 2 5550 0100", "--call-me", "+61 400 000 000"]
RUN = {"sid": "FN1", "status": "active", "contactChannelAddress": QUEUE, "dateCreated": "2026-12-26T10:00:00.000Z"}


def call(status, sid="CA1", date="2026-12-26T10:00:01.000Z", **more):
    return {"sid": sid, "status": status, "dateCreated": date, "duration": None, "price": None, "priceUnit": "USD", **more}


@pytest.fixture
def twilio(monkeypatch):
    """An account. twilio.asked holds the commands it got; the lists are what it has."""
    account = SimpleNamespace(asked=[], flows=[], runs=[], calls=[], mine=[], numbers=[OURS], prices=[{"current_price": "0.0140"}])

    def answer(command, *args, unknown=""):
        account.asked.append((command, *args))
        return {
            "api:core:incoming-phone-numbers:list": [{"phoneNumber": one, "capabilities": {"voice": True}} for one in account.numbers],
            "api:pricing:v2:voice:numbers:fetch": [{"outboundCallPrices": account.prices, "priceUnit": "usd"}],
            "api:studio:v2:flows:list": account.flows, "api:studio:v2:flows:executions:list": account.runs,
            "api:core:calls:list": account.mine if "--parent-call-sid" in args else account.calls,
        }.get(command, [{"sid": "FW9"}])

    monkeypatch.setattr(twilio_hold, "_twilio", answer)
    return account


def waiting(account, *calls, mine=(), **run):
    account.flows, account.runs = [{"sid": "FW1", "friendlyName": "co twilio hold"}], [{**RUN, **run}]
    account.calls, account.mine = list(calls), list(mine)


def changes(account):
    return [one for one in account.asked if one[0].endswith((":create", ":update"))]


def co(*args):
    result = runner.invoke(app, ["twilio", "hold", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def refused(*args):
    result = runner.invoke(app, ["twilio", "hold", *args])
    assert isinstance(result.exception, ExperimentError), (result.output, result.exception)
    return str(result.exception)


def test_the_preview_shows_both_numbers_the_price_and_the_words_and_calls_nobody(twilio):
    body = co(*HOLD)["body"]
    assert (body["wait_on"], body["ring"], body["from"]) == (QUEUE, ME, OURS)
    assert (body["price_per_minute"]["queue"], body["waiting_costs_at_most"]) == (0.014, 0.84)
    assert "automated call" in body["it_says"]
    assert changes(twilio) == []


def test_a_price_that_twilio_does_not_name_is_shown_as_unknown(twilio):
    twilio.prices = None
    assert co(*HOLD)["body"]["waiting_costs_at_most"] is None


def walk(flow, *events):
    """The names of the steps that these events lead to."""
    steps, at, seen = {one["name"]: one for one in flow["states"]}, flow["initial_state"], []
    for event in events:
        at = next(way["next"] for way in steps[at]["transitions"] if way["event"] == event)
        seen.append(at)
    return seen


def test_a_key_connects_the_person_and_no_key_goes_on_asking_until_the_time_is_over():
    flow = twilio_hold._flow(ME, "ww1", 60)
    assert walk(flow, "incomingRequest", "answered", "timeout", "keypress", "audioComplete", "callCompleted", "match") == \
        ["call", "ask_1", "ask_2", "thanks", "connect", "picked_up", None]
    assert walk(flow, "incomingRequest", "answered", "timeout", "timeout", "timeout")[-1] is None
    assert walk(flow, "incomingRequest", "busy") == ["call", None]


def test_who_waits_for_a_user_that_does_not_pick_up_hears_an_apology():
    flow = twilio_hold._flow(ME, "", 1)
    assert walk(flow, "incomingRequest", "answered", "keypress", "audioComplete", "callCompleted", "noMatch", "audioComplete")[-2:] == \
        ["sorry", None]


@pytest.mark.parametrize("minutes,loops", [(1, [4]), (24, [96]), (25, [99, 1]), (60, [99, 99, 42])])
def test_no_step_repeats_more_often_than_studio_allows(minutes, loops):
    steps = twilio_hold._flow(ME, "", minutes)["states"]
    assert [one["properties"]["loop"] for one in steps if one["name"].startswith("ask_")] == loops


def test_nothing_is_recorded_and_every_step_leads_to_a_step_that_exists():
    steps = twilio_hold._flow(ME, "", 60)["states"]
    names = {one["name"] for one in steps} | {None}
    assert {way["next"] for one in steps for way in one["transitions"]} <= names
    assert [one["properties"]["record"] for one in steps if "record" in one["properties"]] == [False, False]


def test_yes_saves_the_flow_and_starts_one_call(twilio):
    co(*HOLD, "--keys", "ww1", "--yes")
    create, start = changes(twilio)
    assert create[0] == "api:studio:v2:flows:create" and '"send_digits": "ww1"' in create[-1]
    assert start == ("api:studio:v2:flows:executions:create", "--flow-sid", "FW9", f"--to={QUEUE}", f"--from={OURS}")


def test_the_flow_of_an_earlier_hold_is_used_again(twilio):
    waiting(twilio, call("completed"), status="ended")
    co(*HOLD, "--yes")
    assert changes(twilio)[0][:3] == ("api:studio:v2:flows:update", "--sid", "FW1")


def test_a_second_hold_is_refused_while_one_waits(twilio):
    waiting(twilio, call("in-progress"))
    assert "waiting already" in refused(*HOLD, "--yes")
    assert changes(twilio) == []


@pytest.mark.parametrize("args,said", [
    (["000", "--call-me", ME], "emergency"), (["+61 000", "--call-me", ME], "emergency"), ([QUEUE], "add --call-me"),
    ([QUEUE, "--call-me", QUEUE], "your own phone"), ([*HOLD, "--keys", "1x"], "--keys takes"), ([], "Give a number"),
    (["--status", "--cancel"], "one of them"), (["0255500100", "--call-me", ME], "not a full phone number")])
def test_what_makes_no_sense_is_refused_before_twilio_is_asked(twilio, args, said):
    assert said in refused(*args)
    assert twilio.asked == []


def test_with_several_numbers_you_choose_one(twilio):
    twilio.numbers = [OURS, "+15017122662"]
    assert f"add --from {OURS}" in refused(*HOLD)
    assert co(*HOLD, "--from", OURS)["body"]["from"] == OURS
    twilio.numbers = []
    assert "0 numbers" in refused(*HOLD)


@pytest.mark.parametrize("run,calls,mine,state", [
    ("active", [], [], "starting"), ("active", [call("ringing")], [], "calling"),
    ("active", [call("in-progress")], [], "waiting in the queue"),
    ("active", [call("in-progress")], [call("ringing", "CA2")], "ringing you"),
    ("active", [call("in-progress")], [call("in-progress", "CA2")], "you are talking"),
    ("ended", [call("completed")], [call("completed", "CA2")], "a person answered and you talked"),
    ("ended", [call("completed")], [call("no-answer", "CA2")], "a person answered, and you did not pick up"),
    ("ended", [call("completed")], [], "the call ended before anybody pressed a key"),
    ("ended", [call("busy")], [], "the line was busy"),
    ("ended", [call("completed", date="2026-12-25T10:00:00.000Z")], [], "no call was made")])
def test_status_says_where_the_call_stands(twilio, run, calls, mine, state):
    waiting(twilio, *calls, mine=mine, status=run)
    assert co("--status")["state"] == state


def test_cancel_ends_the_flow_and_hangs_up(twilio):
    waiting(twilio, call("in-progress"))
    assert co("--cancel")["note"] == "Hung up."
    assert [one[0] for one in changes(twilio)] == ["api:studio:v2:flows:executions:update", "api:core:calls:update"]
    assert changes(twilio)[1][1:] == ("--sid", "CA1", "--status", "completed")


def test_cancel_before_the_call_exists_says_that_one_may_still_start(twilio):
    waiting(twilio)
    assert "may still start" in co("--cancel")["note"]


def test_a_call_that_started_after_the_cancel_can_still_be_hung_up(twilio):
    waiting(twilio, call("ringing"), status="ended")
    assert co("--cancel")["note"] == "Hung up."
    assert [one[0] for one in changes(twilio)] == ["api:core:calls:update"]


def test_nothing_to_cancel_changes_nothing(twilio):
    assert co("--cancel")["cancelled"] is None
    assert co("--status")["state"] == "no hold yet"
    assert changes(twilio) == []
