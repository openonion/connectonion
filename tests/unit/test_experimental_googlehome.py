"""`co googlehome` (#4385), offline. The answers follow Google's published reference of Home MCP."""

import json
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment, secret_store
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
BACK = "http://127.0.0.1:8989/oauth/callback"
LAMP = {"id": "device@lamp", "type": "GoogleLightDevice", "displayName": "Lamp", "metadataId": "m", "parentIds": ["room@1"],
        "supportedTraits": ["OnOff", "LevelControl"]}
ROOM = {"id": "room@1", "type": "Room", "displayName": "Kitchen"}
LEVEL = {"level": {"required": True, "numberParameter": {"allowedRange": {"min": 0, "max": 254}}}}
METADATA = [{"id": "m", "traits": {"OnOff": {"commands": {"On": {"description": "Turns it on."}, "Off": {}}},
                                   "LevelControl": {"commands": {"MoveToLevel": {"parameters": LEVEL}}}}}]


@pytest.fixture
def google(monkeypatch, tmp_path):
    """Google's side in memory: the token endpoint and the MCP server, whose tools a test can replace."""
    google = SimpleNamespace(
        settings={"GOOGLEHOME_CLIENT_ID": "id", "GOOGLEHOME_CLIENT_SECRET": "fake-secret",
                  "GOOGLEHOME_REFRESH_TOKEN": "fake-secret-refresh"},
        calls=[], forms=[], refuse=None,
        token={"access_token": "fake-secret-access", "refresh_token": "fake-secret-new", "expires_in": 3600},
        tools={"list_homes": lambda given: {"structures": [{"structureId": "s1", "displayName": "Home"}]},
               "list_home_resources": lambda given: {"resources": [ROOM, LAMP], "resourceMetadata": METADATA},
               "list_home_states": lambda given: {"states": [{"id": "device@lamp", "traits": {}}]},
               "list_home_history": lambda given: {"entries": {"entries": [{"eventId": "1"}]}},
               "run_home_actions": lambda given: {"homeActionResponses": [{"id": "device@lamp", "response": {}}]}})

    def respond(method, url, **kwargs):
        if "form" in kwargs or kwargs.get("data"):
            google.forms.append(kwargs["data"])
            return httpx.Response(200 if google.token else 400, json=google.token or {"error": "invalid_grant"})
        message = kwargs["json"]
        if google.refuse:
            return httpx.Response(google.refuse, json={"error": {"message": "The caller does not have permission"}})
        if message["method"] != "tools/call":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": message.get("id"), "result": {}})
        name, given = message["params"]["name"], message["params"]["arguments"]
        google.calls.append((name, given))
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": message["id"],
                                         "result": {"content": [], "structuredContent": google.tools[name](given)}})

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "global_config_dir", lambda: tmp_path)
    monkeypatch.setattr(environment, "setting", lambda name: google.settings.get(name))
    monkeypatch.setattr(secret_store, "put", lambda folder, name, value: google.settings.update({name: value}))
    return google


def run(*args):
    result = runner.invoke(app, ["googlehome", *args])
    assert result.exit_code == 0, result.exception
    assert "fake-secret" not in result.output
    return result.stdout


def failure(*args):
    error = runner.invoke(app, ["googlehome", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    assert "fake-secret" not in str(error)
    return str(error)


def sent(google):
    return [given["homeActionRequests"] for name, given in google.calls if name == "run_home_actions"]


def test_devices_shows_devices_with_their_room_and_no_rooms(google):
    answer = json.loads(run("devices"))
    assert answer["devices"] == [{"name": "Lamp", "id": "device@lamp", "type": "GoogleLightDevice", "in": ["Kitchen"],
                                  "traits": ["OnOff", "LevelControl"]}]


def test_every_page_of_devices_is_read(google):
    second = {**LAMP, "id": "device@two"}
    google.tools["list_home_resources"] = lambda given: (
        {"resources": [second]} if given.get("pageToken") else {"resources": [LAMP], "nextPageToken": "2"})
    assert [one["id"] for one in json.loads(run("devices"))["devices"]] == ["device@lamp", "device@two"]


def test_a_page_that_repeats_itself_ends_the_reading(google):
    google.tools["list_home_resources"] = lambda given: {"resources": [LAMP], "nextPageToken": "same"}
    answer = json.loads(run("devices"))
    assert len(answer["devices"]) == 2 and answer["more"] is True


def test_state_asks_google_for_names_and_rooms(google):
    run("state", "Kitchen")
    assert google.calls == [("list_home_states", {"resourceSearch": {"resourceDisplayNames": ["Kitchen"]}})]
    google.tools["list_home_states"] = lambda given: {"states": []}
    assert "No device or room fits Attic" in failure("state", "Attic")


def test_commands_come_from_google_with_their_limits(google):
    known = json.loads(run("commands", "Lamp"))
    assert sorted(known) == ["LevelControl.MoveToLevel", "OnOff.Off", "OnOff.On"]
    assert known["LevelControl.MoveToLevel"]["parameters"] == LEVEL


def test_set_without_yes_changes_nothing(google):
    preview = json.loads(run("set", "lamp", "OnOff.On"))
    assert preview["target"]["description"] == "Turns it on." and "real device" in preview["note"]
    assert sent(google) == []


def test_set_sends_one_command_and_reads_the_state_back(google):
    answer = json.loads(run("set", "lamp", "LevelControl.MoveToLevel", '{"level": 102}', "--yes"))
    assert sent(google) == [[{"id": "device@lamp", "type": "GoogleLightDevice", "command": "LevelControl.MoveToLevel",
                              "parameters": {"level": 102}}]]
    assert answer["accepted"] is True and answer["states"][0]["id"] == "device@lamp"


@pytest.mark.parametrize("command, values, words", [
    ("Brightness.Set", "{}", "does not know Brightness.Set, only: OnOff.On"),
    ("LevelControl.MoveToLevel", "{}", "level is missing"),
    ("LevelControl.MoveToLevel", '{"level": 400}', "level must be from 0 to 254"),
    ("LevelControl.MoveToLevel", '{"level": 4, "speed": 1}', "no parameter called speed"),
    ("OnOff.On", "on", "not valid JSON"),
])
def test_what_the_device_does_not_know_is_never_sent(google, command, values, words):
    assert words in failure("set", "Lamp", command, values, "--yes")
    assert sent(google) == []


def test_two_devices_with_one_name_need_an_id(google):
    google.tools["list_home_resources"] = lambda given: {"resources": [LAMP, {**LAMP, "id": "device@two"}],
                                                         "resourceMetadata": METADATA}
    assert "device@lamp (GoogleLightDevice); device@two" in failure("set", "Lamp", "OnOff.On", "--yes")
    run("set", "device@two", "OnOff.On", "--yes")
    assert sent(google)[0][0]["id"] == "device@two"


def test_what_google_blocks_is_no_success(google):
    google.tools["run_home_actions"] = lambda given: {
        "homeActionResponses": [{"id": "device@lamp", "error": {"code": 7, "message": "not allowed for agents"}}]}
    assert "not allowed for agents (code 7)" in failure("set", "Lamp", "OnOff.On", "--yes")


def test_events_leave_out_what_cameras_saw_until_asked(google):
    assert json.loads(run("events"))[0]["events"] == [{"eventId": "1"}]
    run("events", "--since", "2026-12-24", "--captions")
    asked = [given for name, given in google.calls if name == "list_home_history"]
    assert [one["includeCameraCaptions"] for one in asked] == [False, True]
    assert asked[1]["startTime"].startswith("2026-12-24T00:00:00")


def test_what_is_not_a_time_is_refused_before_anything_is_read(google):
    assert "not a time" in failure("events", "--since", "yesterday")
    assert google.calls == []


def test_somebody_elsewhere_gets_one_line_about_country_and_subscription(google):
    google.refuse = 403
    said = failure("devices")
    assert "Premium Advanced subscribers in the United States" in said and "co hass" in said


def test_login_takes_only_the_address_of_its_own_link(google):
    link = next(word for word in run("login").split() if word.startswith("https://"))
    asked = parse_qs(urlparse(link).query)
    assert asked["redirect_uri"] == [BACK] and asked["access_type"] == ["offline"]
    assert "does not finish the last sign-in" in failure("login", f"{BACK}?code=c&state=other")
    assert "access_denied" in failure("login", f"{BACK}?error=access_denied")
    run("login", f"{BACK}?code=c&state={asked['state'][0]}")
    assert google.settings["GOOGLEHOME_REFRESH_TOKEN"] == "fake-secret-new"
    assert google.forms[-1]["code_verifier"] and google.forms[-1]["redirect_uri"] == BACK


def test_an_ended_sign_in_says_so(google):
    google.token = None
    assert "it has ended" in failure("devices")
    google.settings.pop("GOOGLEHOME_REFRESH_TOKEN")
    assert "not connected. Next: co googlehome login" in failure("devices")
