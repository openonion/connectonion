"""The doctor-visit skill (#4326) names real commands, and those commands do what it promises."""

import re
import shlex
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import typer.main
import yaml
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app
from connectonion.useful_tools.google_calendar import GoogleCalendar

SKILL = Path(__file__).resolve().parents[2] / "connectonion/useful_skills/doctor-visit/SKILL.md"
TEXT = SKILL.read_text(encoding="utf-8")
BLOCKS = "\n".join(re.findall(r"```bash\n(.*?)```", TEXT, re.S))
COMMANDS = [line for line in BLOCKS.splitlines() if line.startswith("co ")]
CREATES = [line for line in COMMANDS if " create " in line]


def test_the_name_is_the_folder_and_the_description_says_who_books():
    front = yaml.safe_load(TEXT.split("---")[1])
    assert front["name"] == SKILL.parent.name
    assert "the person books" in front["description"]


@pytest.mark.parametrize("line", COMMANDS)
def test_every_command_and_option_in_the_skill_exists(line):
    words, command = shlex.split(line)[1:], typer.main.get_command(app)
    while hasattr(command, "commands"):
        command = command.commands[words.pop(0)]
    known = {name for parameter in command.params for name in parameter.opts}
    assert {word for word in words if word.startswith("-")} <= known


@pytest.mark.parametrize("line", CREATES)
def test_the_calendar_examples_only_preview_and_name_nothing(line):
    words = shlex.split(line)
    assert "Appointment" in words
    assert not {"--yes", "--attendees", "--location", "--description"} & set(words)


def test_the_example_time_has_the_offset_of_that_day_and_not_of_today():
    start, _ = re.findall(r"\d{4}-\d\d-\d\dT[\d:]+[+-]\d\d:\d\d", CREATES[0])
    sydney = ZoneInfo("Australia/Sydney")
    assert datetime.fromisoformat(start).utcoffset() == datetime(2027, 6, 15, tzinfo=sydney).utcoffset()
    assert datetime(2027, 1, 15, tzinfo=sydney).utcoffset() == timedelta(hours=11)


def test_the_follow_up_reaches_google_at_the_moment_the_clinic_means(monkeypatch):
    sent = {}

    class Google:
        def events(self):
            return self

        def insert(self, **event):
            sent.update(event)
            return self

        def execute(self):
            return {"id": "e1", "htmlLink": ""}

    calendar = GoogleCalendar.__new__(GoogleCalendar)
    monkeypatch.setattr(calendar, "_get_service", lambda: Google(), raising=False)
    words = shlex.split(CREATES[0])
    calendar.create_event(*words[-3:])
    assert sent["body"]["start"] == {"dateTime": "2027-06-14T23:30:00", "timeZone": "UTC"}


def test_a_place_comes_with_the_website_and_phone_the_skill_needs(monkeypatch):
    asked = {}

    def respond(method, url, **kwargs):
        asked.update(kwargs["headers"])
        return api.httpx.Response(200, json={"places": []})

    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "invented")
    monkeypatch.setattr(api.httpx, "request", respond)
    assert CliRunner().invoke(app, ["maps", "place", "GP near Randwick NSW"]).exit_code == 0
    assert {"places.websiteUri", "places.nationalPhoneNumber"} <= set(asked["X-Goog-FieldMask"].split(","))


def test_the_skill_can_be_copied_into_a_project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert CliRunner().invoke(app, ["copy", "doctor-visit"]).exit_code == 0
    assert (tmp_path / ".co/skills/doctor-visit/SKILL.md").read_text(encoding="utf-8") == TEXT


@pytest.mark.parametrize("number", ["000", "911", "999", "112", "120"])
def test_the_emergency_numbers_come_before_the_first_step(number):
    assert number in TEXT.split("## 1.")[0]
