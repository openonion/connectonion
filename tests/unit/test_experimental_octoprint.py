"""`co octoprint` (#4200), offline: what each command asks OctoPrint, and what it says when that fails.

The answers copy the shapes OctoPrint 2.0.3 returned with its virtual printer.
"""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, octoprint
from connectonion.cli.main import app

runner = CliRunner()
PRINTER = "http://octopi.local"


def job(state, completion=None):
    return httpx.Response(200, json={"state": state, "job": {"file": {"path": "bracket.gcode"}},
                                     "progress": {"completion": completion, "printTimeLeft": 912}})


@pytest.fixture
def printer(monkeypatch):
    """A printer that reports `states` one after the other and stays at the last one."""
    printer = SimpleNamespace(
        settings={"OCTOPRINT_URL": PRINTER, "OCTOPRINT_API_KEY": "fake-secret"},
        calls=[], states=[job("Operational")], accepts=httpx.Response(204),
    )

    def respond(method, url, **kwargs):
        printer.calls.append((method, url, kwargs))
        answer = printer.accepts
        if method == "GET":
            answer = printer.states.pop(0) if len(printer.states) > 1 else printer.states[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: printer.settings.get(name))
    clock = SimpleNamespace(now=0)
    monkeypatch.setattr(octoprint, "time", SimpleNamespace(
        monotonic=lambda: clock.now, sleep=lambda seconds: setattr(clock, "now", clock.now + seconds)))
    return printer


def run(*args):
    return runner.invoke(app, ["octoprint", *args])


def failure(*args):
    error = run(*args).exception
    assert isinstance(error, api.ExperimentError), error
    assert "fake-secret" not in str(error)
    return str(error)


def posts(printer):
    return [call for call in printer.calls if call[0] == "POST"]


def test_status_prints_the_job_and_says_when_the_printer_is_gone(printer):
    result = run("status")
    assert json.loads(result.stdout)["state"] == "Operational"
    method, url, sent = printer.calls[-1]
    assert (method, url) == ("GET", PRINTER + "/api/job")
    assert sent["headers"]["X-Api-Key"] == "fake-secret"
    assert "Connect" not in result.stderr
    printer.states = [job("Offline after error")]
    assert "press Connect" in run("status").stderr


def test_upload_sends_the_file_and_does_not_print_it(printer, tmp_path):
    part = tmp_path / "bracket.gcode"
    part.write_text("G28\n")
    printer.accepts = httpx.Response(201, json={"done": True, "effectivePrint": False})
    assert json.loads(run("upload", str(part)).stdout)["effectivePrint"] is False
    method, url, sent = printer.calls[-1]
    assert (method, url) == ("POST", PRINTER + "/api/files/local")
    assert sent["files"]["file"][0] == "bracket.gcode"
    assert sent["data"] == {"noOverwrite": "true"}
    run("upload", str(part), "--yes")
    assert printer.calls[-1][2]["data"] == {}


def test_upload_keeps_an_existing_file_and_gives_the_command_that_replaces_it(printer, tmp_path):
    part = tmp_path / "my bracket.gcode"
    part.write_text("G28\n")
    printer.accepts = httpx.Response(409, json={"error": "File already exists and noOverwrite was set"})
    assert f"co octoprint upload '{part}' --yes" in failure("upload", str(part))


def test_upload_takes_only_a_sliced_file_that_exists(printer, tmp_path):
    model = tmp_path / "bracket.stl"
    model.write_text("solid")
    assert "Slice the model" in failure("upload", str(model))
    assert "no such file" in failure("upload", str(tmp_path / "gone.gcode"))
    assert not printer.calls


@pytest.mark.parametrize("args,told", [(["print", "bracket.gcode"], "heats up"), (["cancel"], "cannot be continued")])
def test_previews_say_what_will_happen_and_how_to_stop_it_without_a_request(printer, monkeypatch, args, told):
    monkeypatch.setattr(environment, "setting", lambda name: pytest.fail("A preview must not read credentials"))
    note = json.loads(run(*args).stdout)["note"]
    assert told in note and "co octoprint pause" in note
    assert not printer.calls


def test_print_waits_until_the_job_has_really_started(printer):
    printer.states = [job("Operational"), job("Starting", 0)]
    assert json.loads(run("print", "parts/my bracket.gcode", "--yes").stdout)["state"] == "Starting"
    method, url, sent = printer.calls[0]
    assert url == PRINTER + "/api/files/local/parts/my%20bracket.gcode"
    assert sent["json"] == {"command": "select", "print": True}


def test_a_job_too_short_to_catch_counts_as_started(printer):
    printer.states = [job("Operational", 100.0)]
    assert run("print", "tiny.gcode", "--yes").exit_code == 0


def test_print_fails_when_the_printer_never_starts_and_does_not_send_it_twice(printer):
    said = failure("print", "bracket.gcode", "--yes")
    assert "has not started" in said and "Operational" in said
    assert len(posts(printer)) == 1


@pytest.mark.parametrize("answer,told", [
    (httpx.Response(404), "co octoprint upload"),
    (httpx.Response(409, json={"error": "Printer is not operational"}), "offline or already busy"),
    (httpx.ReadTimeout("slow"), "may still have worked"),
])
def test_a_print_that_is_refused_says_why(printer, answer, told):
    printer.accepts = answer
    assert told in failure("print", "bracket.gcode", "--yes")
    assert len(printer.calls) == 1


@pytest.mark.parametrize("args,body,state", [
    (["pause"], {"command": "pause", "action": "pause"}, "Paused"),
    (["resume"], {"command": "pause", "action": "resume"}, "Printing"),
    (["cancel", "--yes"], {"command": "cancel"}, "Operational"),
])
def test_job_commands_wait_for_the_printer_to_follow(printer, args, body, state):
    printer.states = [job("Pausing"), job(state)]
    assert json.loads(run(*args).stdout)["state"] == state
    assert posts(printer)[0][1] == PRINTER + "/api/job"
    assert posts(printer)[0][2]["json"] == body


def test_a_resume_the_printer_ignores_is_a_failure(printer):
    # Seen on OctoPrint 2.0.3: a resume sent while it was still pausing got 204 and the job stayed paused.
    printer.states = [job("Pausing"), job("Paused")]
    assert "still says Paused" in failure("resume")


def test_nothing_to_pause(printer):
    printer.accepts = httpx.Response(409, json={"error": "Printer is neither printing nor paused"})
    assert "Nothing is printing" in failure("pause")


@pytest.mark.parametrize("answer,next_step", [
    (httpx.Response(403, json={"error": "forbidden"}), "co env set OCTOPRINT_API_KEY"),
    (httpx.ConnectError("refused"), "co env set OCTOPRINT_URL"),
    (httpx.Response(200, text="<html>a router</html>"), "not as OctoPrint"),
    (httpx.Response(404), "not as OctoPrint"),
    (httpx.Response(302, headers={"location": "/login"}), "not as OctoPrint"),
])
def test_a_wrong_address_or_key_says_what_to_set(printer, answer, next_step):
    printer.states = [answer]
    assert next_step in failure("status")


def test_the_key_never_goes_to_a_public_address_over_plain_http(printer):
    printer.settings["OCTOPRINT_URL"] = "http://printer.example.com"
    assert "https://" in failure("status")
    assert not printer.calls


def test_help_says_what_runs_at_once():
    page = runner.invoke(app, ["octoprint", "--help"], env={"COLUMNS": "400"}).output
    assert "pause and resume run at once" in page and "Read-only unless" not in page
