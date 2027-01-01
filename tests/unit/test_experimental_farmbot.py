"""co farmbot (#4325): what it asks the robot for, and what it says when the robot does not answer. No robot, no network."""

import base64
import json
import queue
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import farmbot
from connectonion.cli.commands.experiments.api import ExperimentError

SPINACH = {"id": 42, "name": "Spinach", "pointer_type": "Plant", "x": 300, "y": 500, "plant_stage": "planted",
           "planted_at": "2026-12-01T08:00:00.000Z"}
PHOTO = {"id": 1, "attachment_processed_at": "2026-12-25T08:00:00Z", "created_at": "2026-12-25T08:00:00Z",
         "attachment_url": "http://127.0.0.1/1.jpg?sig=a%2Bb", "meta": {"x": 10}}


def claims(**more):
    said = {"bot": "device_7", "mqtt_ws": "wss://broker.example.com/ws", **more}
    return "h." + base64.urlsafe_b64encode(json.dumps(said).encode()).decode().rstrip("=") + ".s"


@pytest.fixture
def bed(monkeypatch):
    """The web app's answers, and a robot that answers as told. bed.orders holds the steps of each order it got."""
    bed = SimpleNamespace(orders=[], heard=None, silent=False, refuses=None, locked=False, pins={}, asked=[], now=0.0,
                          data={"device": {"name": "Bed One", "mounted_tool_id": 5}, "images": [PHOTO],
                                "points": [SPINACH, {**SPINACH, "id": 44, "pointer_type": "Weed"}],
                                "peripherals": [{"id": 2, "pin": 7, "label": "Light"}, {"id": 3, "pin": 8, "label": "Water"}],
                                "tools": [{"id": 5, "name": "Watering Nozzle", "flow_rate_ml_per_s": 100}]})

    class Client:
        def __init__(self, heard):
            self.heard = heard
            heard.put(("connected", SimpleNamespace(is_failure=False)))

        def subscribe(self, topics):
            self.heard.put(("listening", {}))

        def publish(self, topic, order):
            assert topic == "bot/device_7/from_clients"
            order = json.loads(order)
            kinds = [step["kind"] for step in order["body"]]
            if kinds != ["read_status"]:
                bed.orders.append(order["body"])
            if bed.silent:
                return
            self.heard.put(("from_device", {"kind": "rpc_ok", "args": {"label": "somebody else's order"}}))
            if kinds == ["read_status"]:
                self.heard.put(("status", {"location_data": {"position": {"x": 1, "y": 2, "z": 0}}, "pins": bed.pins,
                                           "informational_settings": {"locked": bed.locked, "busy": False}}))
            elif bed.refuses:
                self.heard.put(("from_device", {"kind": "rpc_error", "args": order["args"], "body": [
                    {"kind": "explanation", "args": {"message": bed.refuses}}]}))
            else:
                self.heard.put(("from_device", {"kind": "rpc_ok", "args": order["args"]}))

        def loop_stop(self):
            pass

        disconnect = loop_stop

    def request(url, **kwargs):
        bed.asked.append((url, kwargs))
        if kwargs.get("whole"):
            return SimpleNamespace(content=b"\xff\xd8 picture")
        return bed.data[url.split("/api/")[1]]

    class Hurried(queue.Queue):
        def get(self, timeout):
            return super().get(block=False)

    monkeypatch.setattr(farmbot, "queue", SimpleNamespace(Queue=Hurried, Empty=queue.Empty))
    monkeypatch.setattr(farmbot, "_login", lambda: ("farmbot", None))
    monkeypatch.setattr(farmbot, "_address", lambda: "https://my.farm.bot")
    monkeypatch.setattr(farmbot, "cached_token", lambda *a: "token")
    monkeypatch.setattr(farmbot, "with_cached_token", lambda name, fetch, call, retry: call("token"))
    monkeypatch.setattr(farmbot, "_client", lambda heard, name, token: (Client(heard), "device_7"))
    monkeypatch.setattr(farmbot, "request", request)
    monkeypatch.setattr(farmbot, "time", SimpleNamespace(monotonic=lambda: bed.now, time=lambda: 0,
                                                         sleep=lambda s: setattr(bed, "now", bed.now + s)))
    return bed


def run(*words):
    return CliRunner().invoke(farmbot.farmbot_app, [str(word) for word in words])


def said(result):
    return json.loads(result.stdout)


def test_plants_leaves_out_weeds_and_counts_the_days(bed):
    [plant] = said(run("plants"))
    assert plant["id"] == 42 and plant["name"] == "Spinach" and plant["days"] >= 24


def test_a_plant_that_is_only_planned_has_no_age(bed):
    bed.data["points"] = [{**SPINACH, "planted_at": None}]
    assert said(run("plants"))[0]["days"] is None


def test_status_says_where_the_robot_is_and_whether_water_runs(bed):
    bed.pins = {"8": {"mode": 0, "value": 1.0}}
    now = said(run("status"))
    assert now["position"] == {"x": 1, "y": 2, "z": 0} and now["water_runs"] and not now["locked"]


def test_a_bed_without_a_water_switch_still_has_a_status(bed):
    bed.data["peripherals"] = []
    assert said(run("status"))["water_runs"] is False


def test_water_previews_until_yes(bed):
    shown = said(run("water", 42, "--seconds", 5))
    assert shown["body"]["about_ml"] == 500 and shown["body"]["tool_on_the_robot"] == "Watering Nozzle"
    assert "co farmbot stop" in shown["note"] and bed.orders == []


def test_the_order_that_opens_the_water_also_closes_it(bed):
    assert said(run("water", 42, "--seconds", 5, "--yes")) == {"watered": "Spinach", "seconds": 5}
    [[move, on, wait, off]] = bed.orders
    assert [move["kind"], wait["args"]] == ["move", {"milliseconds": 5000}]
    assert on["args"]["pin_value"] == 1 and off["args"]["pin_value"] == 0
    assert on["args"]["pin_number"] == off["args"]["pin_number"] == {"kind": "named_pin", "args": {
        "pin_type": "Peripheral", "pin_id": 3}}


def test_the_robot_waters_from_its_safe_height(bed):
    run("water", 42, "--seconds", 5, "--yes")
    move = bed.orders[0][0]["body"]
    assert move[-1]["kind"] == "safe_z"
    assert move[2]["args"] == {"axis": "z", "axis_operand": {"kind": "special_value", "args": {"label": "safe_height"}}}


@pytest.mark.parametrize("change, says", [
    ({"locked": True}, "co farmbot unlock"),
    ({"pins": {"8": {"mode": 0, "value": 1.0}}}, "Water is running"),
])
@pytest.mark.parametrize("words", [("water", 42, "--seconds", 5, "--yes"), ("move", "--x", 5, "--yes")])
def test_a_locked_or_watering_robot_is_not_moved(bed, words, change, says):
    for name, value in change.items():
        setattr(bed, name, value)
    assert says in str(run(*words).exception) and bed.orders == []


@pytest.mark.parametrize("words, says", [
    (("water", 44, "--seconds", 5), "no plant 44"),
    (("move",), "--x, --y or --z"),
    (("photo", "--output", "bed.png"), "ends in .jpg"),
])
def test_wrong_input_reaches_no_robot(bed, words, says):
    assert says in str(run(*words, *([] if words[0] == "photo" else ["--yes"])).exception) and bed.orders == []


@pytest.mark.parametrize("seconds", [0, 61])
def test_water_runs_for_a_minute_at_most(bed, seconds):
    assert run("water", 42, "--seconds", seconds, "--yes").exit_code == 2 and bed.asked == []


def test_a_bed_without_a_water_switch_is_not_watered(bed):
    bed.data["peripherals"] = [{"id": 2, "pin": 7, "label": "Light"}]
    assert "no switch for water" in str(run("water", 42, "--seconds", 5, "--yes").exception)


def test_an_axis_left_out_stays_as_it_is(bed):
    run("move", "--z", -100, "--yes")
    [[move]] = bed.orders
    assert [step["args"].get("axis") for step in move["body"]] == ["z", None]


def test_a_step_that_fails_is_told_with_the_robots_reason(bed):
    bed.refuses = "Emergency stopped"
    assert "Emergency stopped. It did none" in str(run("move", "--x", 5, "--yes").exception)


def test_silence_is_not_taken_for_a_stop(bed):
    bed.silent = True
    result = run("stop")
    assert result.stdout == "" and "red button" in str(result.exception)


def test_stop_locks_and_unlock_frees(bed):
    assert said(run("stop"))["stopped"] and said(run("unlock")) == {"locked": False}
    assert [order[0]["kind"] for order in bed.orders] == ["emergency_lock", "emergency_unlock"]


def test_the_newest_photo_is_fetched_with_its_signature_and_without_the_login(bed, tmp_path):
    file = tmp_path / "bed.jpg"
    result = run("photo", "--last", "--output", file)
    assert f"Screenshot saved to: {file}" in result.stdout and file.read_bytes().startswith(b"\xff\xd8")
    url, options = bed.asked[-1]
    assert url == "http://127.0.0.1/1.jpg" and options == {"params": {"sig": "a+b"}, "whole": True} and bed.orders == []


def test_an_old_photo_does_not_pass_for_the_new_one(bed, tmp_path):
    bed.data["images"] = [PHOTO, {**PHOTO, "id": 0}]
    result = run("photo", "--output", tmp_path / "bed.jpg")
    assert "No photo is there yet" in str(result.exception) and not (tmp_path / "bed.jpg").exists()


def test_a_wrong_password_says_which_setting_to_change(monkeypatch):
    def refuse(url, **kwargs):
        raise ExperimentError("no", status=422)

    monkeypatch.setattr(environment, "setting", {"FARMBOT_EMAIL": "a@example.com", "FARMBOT_PASSWORD": "beans"}.get)
    monkeypatch.setattr(farmbot, "request", refuse)
    with pytest.raises(ExperimentError, match="co env set FARMBOT_PASSWORD"):
        farmbot._login()[1]()


def test_the_login_goes_to_no_unencrypted_broker_on_the_internet(monkeypatch):
    monkeypatch.setattr(farmbot, "_address", lambda: "https://my.farm.bot")
    with pytest.raises(ExperimentError, match="not encrypted"):
        farmbot._client(queue.Queue(), "farmbot", claims(mqtt_ws="ws://broker.example.com/ws"))
