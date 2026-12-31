"""`co schedule machine`: one list of what runs by itself on this computer (#3580).

LLM-Note: Tests for connectonion.cli.commands.schedule_machine

What it tests:
- launchd: who started a job, its times, whether it runs, waits, fails or is off, and the stop command
- crontab lines, Codex automations, and the schedule.yaml of an agent co keeps running
- a command line's other words (tokens live there) are searched but never printed
- a file that cannot be read is named, never silently missing
- systemd: parsed from sample output, and from the real systemctl where there is one
"""

import json
import plistlib
import shutil
import subprocess
import sys

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands import schedule_machine as machine
from connectonion.cli.main import app


@pytest.fixture
def mac(tmp_path, monkeypatch):
    """An empty Mac home; `said` holds what each system command prints."""
    said = {}
    monkeypatch.setattr(machine.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(machine.sys, "platform", "darwin")
    monkeypatch.setattr(machine.os, "getuid", lambda: 501, raising=False)
    monkeypatch.setattr(machine, "_output", lambda *command: said.get(command[:2], ""))
    (tmp_path / "Library/LaunchAgents").mkdir(parents=True)
    said["home"] = tmp_path
    return said


def agent(mac, label, **job):
    path = mac["home"] / "Library/LaunchAgents" / f"{label}.plist"
    path.write_bytes(plistlib.dumps({"Label": label, "ProgramArguments": ["/bin/sleep", "9"], **job}))


def jobs(*args):
    result = CliRunner().invoke(app, ["schedule", "machine", "--json", *args])
    assert result.exit_code == 0, result.output
    return {job["name"]: job for job in json.loads(result.stdout)["jobs"]}


def test_only_the_names_co_gives_are_called_cos(mac):
    for label in ("ai.connectonion.host.ab12", "ai.openonion.co-rem.90c5", "ai.openonion.co-upgrade",
                  "ai.openonion.my-own-backup", "ai.openonion.co-remover"):
        agent(mac, label)
    assert {name for name, job in jobs().items() if job["co"]} == {
        "ai.connectonion.host.ab12", "ai.openonion.co-rem.90c5", "ai.openonion.co-upgrade"}


def test_the_state_says_running_waiting_failing_or_off(mac):
    for label in ("up", "idle", "broken", "off", "later"):
        agent(mac, label, KeepAlive=label in ("up", "broken"))
    mac["launchctl", "list"] = "PID\tStatus\tLabel\n12\t0\tup\n-\t1\tidle\n-\t78\tbroken\n"
    mac["launchctl", "print-disabled"] = '\t"off" => disabled\n\t"idle" => enabled\n'
    assert {name: job["state"] for name, job in jobs().items()} == {
        "up": "running", "idle": "waiting, last exit 1", "broken": "not running, last exit 78", "off": "off",
        "later": "not loaded until the next login"}
    assert jobs()["up"]["stop"] == "launchctl disable gui/501/up && launchctl bootout gui/501/up"


@pytest.mark.parametrize("job,says", [
    ({"KeepAlive": True}, "always on"),
    ({"StartInterval": 1800}, "every 30m"),
    ({"StartCalendarInterval": {"Hour": 9, "Minute": 5}}, "09:05"),
    ({"StartCalendarInterval": {"Weekday": 1, "Hour": 8, "Minute": 45}}, "Mon 08:45"),
    ({"StartCalendarInterval": {"Month": 12, "Day": 14, "Hour": 9, "Minute": 0}}, "14 Dec every year 09:00"),
    ({"StartCalendarInterval": {"Minute": 30}}, "every hour at :30"),
    ({"StartCalendarInterval": [{"Hour": h, "Minute": 0} for h in range(6)]}, "6 set times, 00:00 to 05:00"),
    ({"RunAtLoad": True}, "at login"),
    ({}, "when something starts it"),
])
def test_when_a_launchd_job_starts(job, says):
    assert machine._launchd_when(job) == says


def test_a_token_on_the_command_line_is_found_but_never_shown(mac):
    script = mac["home"] / "sync.sh"
    script.write_text("true")
    agent(mac, "sync", ProgramArguments=["/bin/bash", str(script), "--token", "s3cret-value", "airbnb"])
    mac["crontab", "-l"] = "MAILTO=me\n# note\n*/5 * * * * KEY=s3cret-value /usr/bin/fetch airbnb\n@daily /usr/bin/tidy\n"

    result = CliRunner().invoke(app, ["schedule", "machine", "--grep", "AirBnB"])
    assert "sync.sh" in result.output and "cron */5 * * * *" in result.output and "tidy" not in result.output
    assert "s3cret" not in result.output
    assert "s3cret" not in json.dumps(jobs())
    assert set(jobs()) == {"sync", "fetch", "tidy"}


def test_the_schedule_of_an_agent_co_runs_is_opened_up(mac):
    folder = mac["home"] / "shop agent"
    (folder / ".co").mkdir(parents=True)
    (folder / ".co/schedule.yaml").write_text('- name: morning report\n  every: 1h\n  run: "email the team"\n'
                                              '- name: broken\n  run: "x"\n')
    agent(mac, "ai.connectonion.host.ab12", WorkingDirectory=str(folder))
    report = jobs("--grep", "email the team")["morning report"]
    assert report["co"] and report["when"] == "every 1h" and report["last"] is None
    assert report["stop"] == f"cd '{folder}' && co schedule pause 'morning report'"
    ignored = CliRunner().invoke(app, ["schedule", "machine"]).output.partition("could not read:")[2]
    assert "schedule.yaml" in ignored.splitlines()[0]


def test_codex_automations_and_an_unreadable_file(mac):
    for name, status in (("Weekly tidy", "ACTIVE"), ("Old one", "PAUSED")):
        folder = mac["home"] / ".codex/automations" / name
        folder.mkdir(parents=True)
        (folder / "automation.toml").write_text(
            f'name = "{name}"\nstatus = "{status}"\nprompt = "look at rent"\n'
            'rrule = "DTSTART:20260922T090000\\nRRULE:FREQ=DAILY;BYHOUR=9"\n')
    (mac["home"] / "Library/LaunchAgents/bad.plist").write_text("not a plist")
    found = jobs("--grep", "rent")
    assert (found["Weekly tidy"]["state"], found["Old one"]["state"]) == ("waiting", "off")
    assert found["Weekly tidy"]["when"] == "FREQ=DAILY;BYHOUR=9"
    assert "bad.plist" in CliRunner().invoke(app, ["schedule", "machine"]).output


def test_nothing_found_says_how_much_was_looked_at(mac):
    agent(mac, "backup")
    output = CliRunner().invoke(app, ["schedule", "machine", "--grep", "airbnb"]).output
    assert "Nothing here matches 'airbnb'. Looked at 1 jobs." in output and "Not looked at" in output


SYSTEMD = """Id=connectonion-host-ab12.service
ActiveState=active
UnitFileState=enabled
FragmentPath={home}/.config/systemd/user/connectonion-host-ab12.service
WorkingDirectory={home}/shop
ExecStart={{ path=/usr/bin/python3 ; argv[]=/usr/bin/python3 -m connectonion.cli.main ; ignore_errors=no }}
ActiveEnterTimestamp=Mon 2026-12-28 09:00:00 UTC
Result=success

Id=tidy.service
ActiveState=inactive
UnitFileState=static
FragmentPath={home}/.config/systemd/user/tidy.service
Result=success

Id=tidy.timer
ActiveState=active
UnitFileState=enabled
FragmentPath={home}/.config/systemd/user/tidy.timer
TimersCalendar={{ OnCalendar=*-*-* 03:00:00 ; next_elapse=Tue 2026-12-29 03:00:00 UTC }}
LastTriggerUSec=Mon 2026-12-28 03:00:00 UTC
Result=success

Id=dbus.service
ActiveState=active
FragmentPath=/usr/lib/systemd/user/dbus.service
"""


def test_systemd_units_of_the_user_with_a_timer_standing_for_its_service(tmp_path, monkeypatch):
    monkeypatch.setattr(machine.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(machine, "_output",
                        lambda *command: SYSTEMD.format(home=tmp_path) if "--user" in command else "")
    host, tidy = sorted(machine._systemd(), key=lambda row: row["name"])
    assert (host["co"], host["state"], host["what"]) == (True, "running", "connectonion.cli.main")
    assert host["stop"] == "systemctl --user disable --now connectonion-host-ab12.service"
    assert (tidy["name"], tidy["co"], tidy["when"], tidy["state"]) == ("tidy.timer", False, "*-*-* 03:00:00", "waiting")


@pytest.mark.skipif(sys.platform != "linux" or not shutil.which("systemctl"), reason="needs a real systemd")
def test_the_real_systemctl_is_understood():
    said = machine._output("systemctl", "show", "*.service", "--all", "--property=Id,FragmentPath")
    installed = said.count("FragmentPath=/etc/systemd/system/")
    rows = machine._systemd()
    assert bool(rows) == bool(installed) or installed == 0
    assert all(row["name"].endswith((".service", ".timer")) and "disable --now" in row["stop"] for row in rows)


@pytest.mark.parametrize("missing", ["systemctl", "crontab"])
@pytest.mark.parametrize("timeout", [True, False])
def test_unavailable_scheduler_keeps_other_results(tmp_path, monkeypatch, capsys, missing, timeout):
    def run(command, **kwargs):
        if command[0] == missing:
            if timeout:
                raise subprocess.TimeoutExpired(command, 30)
            raise FileNotFoundError(2, "not found", missing)
        output = "@daily /bin/tidy" if command[0] == "crontab" else ""
        return subprocess.CompletedProcess(command, 0, output)

    monkeypatch.setattr(machine.sys, "platform", "linux")
    monkeypatch.setattr(machine.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(machine.subprocess, "run", run)
    monkeypatch.setattr(machine, "_codex", lambda unread: [machine._row("daily", kind="Codex", when="daily", state="on")])
    machine.handle_machine(as_json=True)
    result = json.loads(capsys.readouterr().out)
    assert any(missing in entry for entry in result["could_not_read"])
    assert "daily" in {job["name"] for job in result["jobs"]}
    if missing == "systemctl":
        assert "tidy" in {job["name"] for job in result["jobs"]}
