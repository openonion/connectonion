"""`co thinq` (#4339), offline: LG's own client, with the answers of a pretend LG service.

The profiles and states follow LG's device-profile pages. The home and its appliances are invented.
"""

import asyncio
import json
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

pytest.importorskip("thinqconnect")
import thinqconnect  # noqa: E402
from thinqconnect import mqtt_client  # noqa: E402

from connectonion import environment  # noqa: E402
from connectonion.cli.commands.experiments import api, thinq  # noqa: E402
from connectonion.cli.main import app  # noqa: E402

runner = CliRunner()


def choice(**words):
    return {"mode": list(words), "type": "enum", "value": words}


def degrees(low, high):
    return {"mode": ["r", "w"], "type": "range", "value": {mode: {"min": low, "max": high, "step": 1} for mode in "rw"}}


WASHER = {"location": {"locationName": "MAIN"}, "operation": {"washerOperationMode": choice(w=["START", "STOP", "POWER_OFF"])}}
COOLER = {"operation": {"airCleanOperationMode": choice(w=["START", "STOP"]),
                        "airConOperationMode": choice(r=["POWER_ON", "POWER_OFF"], w=["POWER_ON", "POWER_OFF"])},
          "temperature": {"targetTemperature": degrees(18, 30), "unit": choice(r=["C", "F"])}}
FRIDGE = {"temperature": [{"locationName": "FRIDGE", "targetTemperature": degrees(1, 7), "unit": "C"}]}


def device(one, kind, alias):
    return {"deviceId": one, "deviceInfo": {"deviceType": f"DEVICE_{kind}", "modelName": "M1", "alias": alias}}


@pytest.fixture
def home(monkeypatch):
    """A pretend home at LG. home.answers can be replaced; home.sent holds every request that changes something."""
    home = SimpleNamespace(sent=[], clients=set(), settings={"THINQ_TOKEN": "token-1", "THINQ_COUNTRY": "au"}, answers={
        "devices": [device("w-1", "WASHER", "Washer"), device("a-1", "AIR_CONDITIONER", "Living Room AC"),
                    device("f-1", "REFRIGERATOR", "冰箱")],
        "devices/w-1/profile": {"property": [WASHER]}, "devices/a-1/profile": {"property": COOLER},
        "devices/f-1/profile": {"property": FRIDGE},
        "devices/w-1/state": [{"location": {"locationName": "MAIN"}, "runState": {"currentState": "RUNNING"},
                               "remoteControlEnable": {"remoteControlEnabled": True},
                               "timer": {"remainHour": 1, "remainMinute": 24}}],
        "devices/a-1/state": {"operation": {"airConOperationMode": "POWER_ON"},
                              "temperature": {"targetTemperature": 22, "unit": "C"}}})

    async def request(self, method, endpoint, **kwargs):
        home.clients.add(self._client_id)
        if method != "GET":
            home.sent.append((endpoint, kwargs.get("json")))
        found = home.answers.get(endpoint)
        if isinstance(found, Exception):
            raise found
        return found

    async def at_once(seconds):
        return None

    monkeypatch.setattr(thinqconnect.ThinQApi, "async_request", request)
    monkeypatch.setattr(thinq.asyncio, "sleep", at_once)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: home.settings.get(name))
    monkeypatch.setattr(thinq, "put", lambda folder, name, value: home.settings.__setitem__(name, value))
    return home


@pytest.fixture
def line(home, monkeypatch):
    """LG's message line. line.waiting are the messages that arrive once somebody listens."""
    line = SimpleNamespace(waiting=[], breaks=[], up=True, closed=False, repeated=0)

    def repeat():
        line.repeated += 1

    line.resubscribe_existing_topics = repeat

    class Line:
        def __init__(self, thinq_api, client_id, on_message_received, on_connection_success=None):
            self.tell, self.connected, self.is_connected = on_message_received, on_connection_success, False

        def __await__(self):
            yield from asyncio.gather()
            return self

        async def async_prepare_mqtt(self):
            return True

        async def async_connect_mqtt(self):
            self.connected(line, SimpleNamespace(session_present=False))  # the first time there is nothing to repeat
            self.is_connected = line.up
            for remembered in line.breaks:
                self.connected(line, SimpleNamespace(session_present=remembered))
            for payload in line.waiting:
                self.tell("app/clients/me/push", payload, dup=False, qos=1, retain=False)

        async def async_disconnect(self):
            line.closed = True

    monkeypatch.setattr(mqtt_client, "ThinQMQTTClient", Line)
    return line


def run(*args):
    result = runner.invoke(app, ["thinq", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return result


def failure(*args):
    error = runner.invoke(app, ["thinq", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def refusal(code):
    return thinqconnect.ThinQAPIException(code, "LG's words", {})


def test_devices_have_names_that_can_be_typed(home):
    assert [one["name"] for one in json.loads(run("devices").stdout)] == ["washer", "living-room-ac", "冰箱"]


def test_status_says_what_a_washer_does_and_how_long(home):
    [now] = json.loads(run("status", "washer").stdout)["programme"]
    assert (now["now"], now["minutes_left"], now["remote_control"]) == ("RUNNING", 84, True)


def test_an_unknown_name_lists_the_appliances(home):
    said = failure("status", "dryer")
    assert "washer (w-1)" in said and "living-room-ac (a-1)" in said


def test_two_appliances_with_one_name_need_an_id(home):
    home.answers["devices"].append(device("w-2", "WASHER", "washer"))
    assert "2 appliances" in failure("start", "washer", "--yes")
    assert not home.sent
    run("start", "w-1", "--yes")


def test_one_client_id_is_made_and_kept(home):
    run("devices")
    run("status", "washer")
    assert home.clients == {home.settings["THINQ_CLIENT_ID"]}


@pytest.mark.parametrize("args", [("start", "washer"), ("stop", "washer"), ("set", "living-room-ac", "--temperature", "24")])
def test_without_yes_nothing_is_sent(home, args):
    assert json.loads(run(*args).stdout)["body"]
    assert not home.sent


@pytest.mark.parametrize("args, body", [
    (("start", "washer"), {"location": {"locationName": "MAIN"}, "operation": {"washerOperationMode": "START"}}),
    (("stop", "washer"), {"location": {"locationName": "MAIN"}, "operation": {"washerOperationMode": "STOP"}}),
    (("start", "living-room-ac"), {"operation": {"airConOperationMode": "POWER_ON"}}),
    (("stop", "living-room-ac"), {"operation": {"airConOperationMode": "POWER_OFF"}}),
    (("set", "living-room-ac", "--temperature", "24"), {"temperature": {"targetTemperature": 24, "unit": "C"}}),
])
def test_the_command_is_built_from_what_the_appliance_accepts(home, args, body):
    run(*args, "--yes")
    assert [sent for _, sent in home.sent] == [body]


def test_a_newer_profile_with_an_entry_for_each_unit(home):
    home.answers["devices/a-1/profile"] = {"property": {"temperatureInUnits": [
        {"targetTemperature": degrees(18, 30), "unit": "C"}, {"targetTemperature": degrees(64, 86), "unit": "F"}]}}
    run("set", "living-room-ac", "--temperature", "75", "--unit", "F", "--yes")
    assert home.sent[0][1] == {"temperatureInUnits": {"targetTemperature": 75, "unit": "F"}}


def test_a_temperature_out_of_range_is_refused_with_the_range(home):
    assert "takes 18 to 30" in failure("set", "living-room-ac", "--temperature", "75", "--yes")
    assert not home.sent


def test_a_fridge_with_two_compartments_has_no_single_temperature(home):
    assert "no single target temperature" in failure("set", "冰箱", "--temperature", "4", "--yes")


def test_remote_control_off_is_found_before_anything_is_sent(home):
    home.answers["devices/w-1/state"][0]["remoteControlEnable"]["remoteControlEnabled"] = False
    assert "switch it on at the machine itself. Nothing was sent" in failure("start", "washer", "--yes")
    assert not home.sent


@pytest.mark.parametrize("code, words", [("1218", "connect-pat.lgthinq.com"), ("1222", "power and Wi-Fi"),
                                         ("1306", "limits how often"), ("9999", "co thinq devices")])
def test_lgs_errors_say_what_to_do(home, code, words):
    home.answers["devices"] = refusal(code)
    assert words in failure("devices")


def test_a_country_lg_does_not_list_is_refused_before_any_request(home):
    home.settings["THINQ_COUNTRY"] = "XX"
    assert "co env set THINQ_COUNTRY" in failure("devices")
    assert not home.clients


def test_the_end_of_a_wash_ends_listen_once(home, line):
    line.waiting = [b"not json", b'{"pushType": "DEVICE_STATUS", "deviceId": "w-1", "report": {}}',
                    b'{"pushType": "DEVICE_PUSH", "deviceId": "a-1", "pushCode": "OTHER"}',
                    b'{"pushType": "DEVICE_PUSH", "deviceId": "w-1", "pushCode": "WASHING_IS_COMPLETE"}']
    said = json.loads(run("listen", "washer", "--once").stdout)
    assert (said["device"], said["event"]) == ("Washer", "WASHING_IS_COMPLETE")
    assert home.sent == [("push/w-1/subscribe", None)] and line.closed


def test_a_message_inside_lgs_wrapper_is_read_too(home, line):
    line.waiting = [b'{"messageId": "m", "push": {"pushType": "DEVICE_PUSH", "deviceId": "f-1", "pushCode": "DOOR_IS_OPEN"}}']
    assert json.loads(run("listen", "--once").stdout)["event"] == "DOOR_IS_OPEN"


def test_an_appliance_that_was_already_asked_for_is_no_problem_and_another_is_named(home, line):
    home.answers["push/w-1/subscribe"], home.answers["push/f-1/subscribe"] = refusal("1207"), refusal("1214")
    line.waiting = [b'{"pushType": "DEVICE_PUSH", "deviceId": "w-1", "pushCode": "WASHING_IS_COMPLETE"}']
    said = run("listen", "--once").stderr
    assert "no messages about 冰箱" in said and "no messages about Washer" not in said


@pytest.mark.parametrize("breaks, repeated", [([], 0), ([True], 0), ([False], 1)])
def test_after_a_break_that_lg_forgot_the_subscription_is_repeated(home, line, breaks, repeated):
    line.breaks = breaks
    line.waiting = [b'{"pushType": "DEVICE_PUSH", "deviceId": "w-1", "pushCode": "WASHING_IS_COMPLETE"}']
    run("listen", "--once")
    assert line.repeated == repeated


def test_no_message_line_is_an_error_and_not_a_silent_wait(home, line):
    line.up = False
    assert "port 443 or 8883" in failure("listen")


def test_without_lgs_package_the_install_line_is_shown(home, monkeypatch):
    monkeypatch.setitem(__import__("sys").modules, "thinqconnect", None)
    assert "pip install 'connectonion[thinq]'" in failure("devices")
