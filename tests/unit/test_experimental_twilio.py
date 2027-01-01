"""`co twilio` (#4256), offline: Twilio's command line replaced by a function, with invented numbers."""

import json
import subprocess
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import twilio
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
SEND = ["send", "+15558675310", "Your order is ready", "--from", "+15017122661"]
MESSAGE = {"sid": "SM1", "direction": "inbound", "from": "+15558675310", "to": "+15017122661", "body": "Hi", "status": "received",
           "errorCode": None, "numSegments": "1", "price": "-0.00750", "priceUnit": "USD", "dateSent": None,
           "dateCreated": "2026-12-26T10:00:00.000Z"}
CALL = {"sid": "CA1", "direction": "inbound", "from": "Anonymous", "to": "+15017122661", "status": "completed", "duration": "4",
        "price": None, "priceUnit": "USD", "startTime": "2026-12-26T10:00:00.000Z", "dateCreated": None}


@pytest.fixture
def cli(monkeypatch):
    """twilio-cli. cli.calls holds the arguments it got; cli.answer, cli.code and cli.stderr are what it says."""
    cli = SimpleNamespace(calls=[], answer=[MESSAGE], code=0, stderr="")

    def run(command, **kwargs):
        cli.calls.append(command)
        if isinstance(cli.answer, Exception):
            raise cli.answer
        return SimpleNamespace(returncode=cli.code, stderr=cli.stderr, stdout=json.dumps(cli.answer) if cli.answer else "")

    monkeypatch.setattr(twilio.shutil, "which", lambda name: "twilio-program")
    monkeypatch.setattr(twilio.subprocess, "run", run)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    return cli


def co(*args):
    result = runner.invoke(app, ["twilio", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def refused(*args):
    result = runner.invoke(app, ["twilio", *args])
    assert isinstance(result.exception, ExperimentError), (result.output, result.exception)
    return str(result.exception)


def test_messages_hide_phone_numbers_until_asked(cli):
    row = co("messages")[0]
    assert (row["from"], row["to"]) == ("...5310", "...2661")
    assert (row["text"], row["cost"], row["date"]) == ("Hi", "0.00750 USD", MESSAGE["dateCreated"])
    assert co("messages", "--full")[0]["from"] == "+15558675310"


def test_a_caller_without_a_number_keeps_its_name(cli):
    cli.answer = [CALL]
    row = co("calls", "--limit", "5")[0]
    assert (row["from"], row["seconds"], row["cost"]) == ("Anonymous", "4", None)
    assert cli.calls[0][1:] == ["api:core:calls:list", "--limit", "5", "-o", "json"]


def test_an_empty_account_is_an_empty_list(cli):
    cli.answer, cli.stderr = [], "No results"
    assert co("messages") == []


def test_your_own_numbers_are_shown_whole_because_send_needs_them(cli):
    cli.answer = [{"phoneNumber": "+15017122661", "friendlyName": "Shop", "capabilities": {"sms": True, "voice": False}}]
    assert co("numbers") == [{"number": "+15017122661", "name": "Shop", "sms": True, "voice": False}]


def test_send_previews_the_text_and_what_it_costs_and_sends_nothing(cli):
    preview = co(*SEND)
    assert preview["body"] == {"from": "+15017122661", "to": "+15558675310", "text": "Your order is ready", "segments": 1}
    assert "charges 1 segment." in preview["note"]
    assert cli.calls == []


def test_send_passes_any_text_as_one_argument(cli):
    text = "-l debug & \"later\"\n你好"
    assert co("send", "+15558675310", "--from", "+15017122661", "--yes", "--", text)["message"] == "SM1"
    assert f"--body={text}" in cli.calls[0] and len(cli.calls) == 1


@pytest.mark.parametrize("text,parts", [
    ("a" * 160, 1), ("a" * 161, 2), ("a" * 306, 2), ("a" * 307, 3), ("€" * 80, 1), ("€" * 81, 2),
    ("a" * 152 + "€" + "a" * 10, 2), ("好" * 70, 1), ("好" * 71, 2), ("👍" * 35, 1), ("👍" * 67, 3)])
def test_segments_are_counted_as_a_phone_network_splits_them(text, parts):
    assert twilio._segments(text) == parts


def test_one_curly_quote_that_doubles_the_price_is_named(cli):
    note = co("send", "+15558675310", "It’s ready. " + "a" * 100, "--from", "+15017122661")["note"]
    assert "charges 2 segments" in note and "Without ’ it would be 1." in note


@pytest.mark.parametrize("to,sender,text,said", [
    ("0412345678", "+15017122661", "x", "0412345678 is not a full phone number"),
    ("+15558675310", "Shop", "x", "--from Shop is not"), ("+15558675310", "+15017122661", " ", "write 1 to 1600"),
    ("+15558675310", "+15017122661", "x" * 1601, "1601 characters")])
def test_what_cannot_be_sent_is_refused_before_twilio_is_asked(cli, to, sender, text, said):
    assert said in refused("send", to, text, "--from", sender, "--yes")
    assert cli.calls == []


def test_no_answer_to_a_send_says_that_it_may_have_gone_out(cli):
    cli.answer, cli.code, cli.stderr = [], 1, "unexpected error"
    assert "may have gone out" in refused(*SEND, "--yes")
    cli.answer = subprocess.TimeoutExpired("twilio", 120)
    assert "may have gone out" in refused(*SEND, "--yes")


def test_twilios_reason_is_passed_on(cli):
    cli.code, cli.answer = 21, [{"code": 21211, "message": "Invalid number", "status": 400, "more_info": "https://example.com/21211"}]
    assert "Invalid number (error 21211" in refused(*SEND, "--yes")


def test_a_missing_program_and_a_missing_login_name_the_fix(cli, monkeypatch):
    cli.code, cli.answer, cli.stderr = 1, [], "Could not find profile."
    assert "Next: twilio login" in refused("calls")
    cli.answer, cli.stderr = [{"code": 20003, "message": "Authenticate", "status": 401}], ""
    assert "Next: twilio login" in refused("calls")
    monkeypatch.setattr(twilio.shutil, "which", lambda name: None)
    assert "Next: npm install -g twilio-cli" in refused("numbers")


def test_on_windows_the_script_runs_through_node(monkeypatch, tmp_path):
    script = tmp_path / "node_modules/twilio-cli/bin/run"
    monkeypatch.setattr(twilio.shutil, "which", lambda name: str(tmp_path / "twilio.cmd") if name == "twilio" else "node.exe")
    with pytest.raises(ExperimentError, match="Cannot run twilio safely"):
        twilio._program()
    script.parent.mkdir(parents=True)
    script.touch()
    assert twilio._program() == ["node.exe", str(script)]
