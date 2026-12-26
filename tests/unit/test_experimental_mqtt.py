"""`co mqtt` (#4317), offline: a broker that is played by a list of what it would send. All topics are invented."""

import json
import ssl
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.commands.experiments import mqtt as module
from connectonion.cli.main import app

runner = CliRunner()


class Reason:
    """The answer codes of MQTT 5, as Paho gives them."""

    def __init__(self, name="Success", is_failure=False):
        self.name, self.is_failure = name, is_failure

    def __str__(self):
        return self.name


def message(topic, payload, kept=False):
    return "message", SimpleNamespace(topic=topic, payload=payload.encode() if isinstance(payload, str) else payload, retain=kept)


@pytest.fixture
def broker(monkeypatch):
    """broker.says is what arrives after each subscribe, one list for each connection. broker.sent is what was published."""
    broker = SimpleNamespace(says=[[]], sent=[], asked=[], closed=0, hello=Reason(), taken=Reason(), settings={})

    def connect(heard):
        def subscribe(wanted, qos):
            broker.asked.append(wanted)
            for event in broker.says.pop(0):
                heard.put(event)

        def publish(topic, text, qos, retain):
            broker.sent.append((topic, text, retain))
            heard.put(("sent", broker.taken))

        def disconnect():
            broker.closed += 1

        heard.put(("connected", broker.hello))
        return SimpleNamespace(subscribe=subscribe, publish=publish, disconnect=disconnect, loop_stop=lambda: None)

    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: broker.settings.get(name))
    broker.real_client = module._client
    monkeypatch.setattr(module, "_client", connect)
    return broker


def mqtt(*args):
    result = runner.invoke(app, ["mqtt", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return [json.loads(line) for line in result.stdout.splitlines()]


def refused(*args):
    error = runner.invoke(app, ["mqtt", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_read_says_when_the_value_was_kept_from_before(broker):
    broker.says = [[message("greenhouse/temperature", "18.4", kept=True)]]
    assert mqtt("read", "greenhouse/temperature") == [{"topic": "greenhouse/temperature", "value": "18.4", "kept": True}]
    assert broker.closed == 1


def test_a_message_that_is_not_text_is_given_as_base64(broker):
    broker.says = [[message("yard/camera", b"\xff\xd8\xff")]]
    assert mqtt("read", "yard/camera")[0]["base64"] == "/9j/"


def test_silence_names_the_login_as_a_possible_reason(broker):
    said = refused("read", "secret/x", "--wait", "1")
    assert "may not read it" in said and "--wait 60" in said


def test_topics_lists_each_one_once_with_its_last_value_and_cuts_a_long_one(broker):
    broker.says = [[message("a", "1", kept=True), message("a", "2"), message("a", "3"), message("b", "x" * 5000)]]
    [first, second] = mqtt("topics", "--seconds", "1")[0]
    assert (first["value"], first["messages"]) == ("3", 2)
    assert len(second["value"]) == 200 and second["cut_from_bytes"] == 5000


def test_watch_prints_changes_and_not_the_same_value_again(broker):
    broker.says = [[message("door", "closed", kept=True), message("door", "closed"), message("door", "open"), message("door", "open")]]
    assert [(one["value"], one["change"]) for one in mqtt("watch", "door", "--seconds", "1")] == [("closed", False), ("open", True)]


def test_a_doorbell_that_sends_the_same_word_is_heard_each_time_with_repeats(broker):
    rings = [message("bell", "ring"), message("bell", "ring")]
    broker.says = [list(rings), list(rings)]
    assert len(mqtt("watch", "bell", "--seconds", "1")) == 1
    assert len(mqtt("watch", "bell", "--seconds", "1", "--repeats")) == 2


def test_the_value_from_before_does_not_end_a_wait_for_one_change(broker):
    broker.says = [[message("door", "closed", kept=True), message("door", "open"), message("door", "closed")]]
    assert [one["value"] for one in mqtt("watch", "door", "--count", "1")] == ["closed", "open"]


def test_a_broker_restart_asks_again_and_prints_only_what_changed_meanwhile(broker):
    broker.says = [[message("door", "closed", kept=True), message("lamp", "on", kept=True), ("lost", Reason()), ("connected", Reason())],
                   [message("door", "open", kept=True), message("lamp", "on", kept=True)]]
    lines = mqtt("watch", "#", "--seconds", "1", "--repeats")
    assert [(one["topic"], one["value"]) for one in lines] == [("door", "closed"), ("lamp", "on"), ("door", "open")]
    assert lines[-1]["change"] and broker.asked == ["#", "#"]


def test_every_keeps_the_newest_value_and_never_loses_the_last_one(broker):
    broker.says = [[message("noisy", str(number)) for number in range(10)]]
    assert [one["value"] for one in mqtt("watch", "noisy", "--every", "60", "--seconds", "1")] == ["0", "9"]


def test_a_value_that_went_and_came_back_within_every_is_no_change(broker):
    broker.says = [[message("door", "closed"), message("door", "open"), message("door", "closed")]]
    assert [one["value"] for one in mqtt("watch", "door", "--every", "60", "--seconds", "1")] == ["closed"]


def test_send_previews_the_whole_topic_and_sends_nothing(broker):
    [preview] = mqtt("send", "gate/front/set", "open")
    assert preview["body"] == {"topic": "gate/front/set", "text": "open", "keep": False}
    assert not broker.sent and broker.closed == 0


def test_a_message_that_starts_with_a_minus_is_sent_after_two_dashes(broker):
    mqtt("send", "heating/set", "--yes", "--", "-5")
    assert broker.sent == [("heating/set", "-5", False)]


def test_send_says_when_no_device_was_listening(broker):
    broker.taken = Reason("No matching subscribers")
    assert mqtt("send", "lamp/desk", "on", "--yes")[0]["nobody_listens"] is True
    broker.taken = Reason()
    assert "nobody_listens" not in mqtt("send", "lamp/desk", "on", "--yes", "--keep")[0]
    assert broker.sent == [("lamp/desk", "on", False), ("lamp/desk", "on", True)]


def test_a_message_the_login_may_not_send_is_an_error(broker):
    broker.taken = Reason("Not authorized", is_failure=True)
    assert "did not accept a message to secret/x" in refused("send", "secret/x", "hi", "--yes")


@pytest.mark.parametrize("command", [["read", "home/#"], ["read", "home/+/door"], ["send", "home/#", "off", "--yes"]])
def test_a_pattern_is_not_one_topic(broker, command):
    assert "not one exact topic" in refused(*command)
    assert not broker.asked and not broker.sent


@pytest.mark.parametrize("command", [["read", "a"], ["send", "a", "b", "--yes"]])
def test_a_wrong_login_and_an_old_broker_each_say_what_to_do(broker, command):
    broker.hello = Reason("Not authorized", is_failure=True)
    assert "MQTT_PASSWORD" in refused(*command)
    broker.hello = Reason("Unsupported protocol version", is_failure=True)
    assert "older than MQTT 5" in refused(*command)
    assert not broker.sent and broker.closed == 2


@pytest.mark.parametrize("address, said", [
    ("mqtt://broker.example.com", "must start with mqtts://"), ("broker.example.com", "must look like"),
    ("mqtt://192.168.1.20:18x3", "must look like"), ("mqtt://192.168.1.20:99999", "must look like"),
    ("mqtts://sam:word@broker.example.com", "without a login"), ("https://broker.example.com", "must look like")])
def test_an_address_that_is_wrong_or_would_send_the_login_in_the_clear_is_refused(broker, address, said):
    broker.settings["MQTT_URL"] = address
    with pytest.raises(api.ExperimentError, match=said):
        module._broker()


def test_ports_follow_the_encryption(broker):
    for address, wanted in (("mqtt://192.168.1.20", ("192.168.1.20", 1883, False)), ("mqtts://broker.example.com", ("broker.example.com", 8883, True)),
                            ("mqtt://nas.local:1999", ("nas.local", 1999, False))):
        broker.settings["MQTT_URL"] = address
        assert module._broker() == wanted


def test_a_certificate_authority_of_ones_own_still_checks_names_and_signatures(broker, tmp_path, monkeypatch):
    with pytest.raises(api.ExperimentError, match="there is no file"):
        module._trust(str(tmp_path / "missing.crt"))
    file = tmp_path / "ca.crt"
    file.write_text("invented")
    context = ssl.create_default_context()
    monkeypatch.setattr(ssl, "create_default_context", lambda cafile: context)
    assert module._trust(str(file)).verify_mode == ssl.CERT_REQUIRED and context.check_hostname


def test_no_broker_at_the_address_is_said_without_a_traceback(broker, monkeypatch):
    paho = pytest.importorskip("paho.mqtt.client")
    broker.settings["MQTT_URL"] = "mqtt://192.168.1.20"

    def refuse(*args, **kwargs):
        raise ConnectionRefusedError("Connection refused")

    monkeypatch.setattr(paho.Client, "connect", refuse)
    monkeypatch.setattr(module, "_client", broker.real_client)
    assert "No broker answers at 192.168.1.20, port 1883" in refused("read", "a")
