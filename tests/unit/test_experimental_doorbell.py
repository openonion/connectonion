"""co doorbell (#4354): a stand-in answers as an ONVIF doorbell does; names, addresses and times are invented."""

import json
import os
import time
from datetime import datetime, timedelta, timezone
from xml.etree import ElementTree

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import doorbell
from connectonion.cli.commands.experiments.api import ExperimentError

HOME = "http://192.168.1.30:8000"
JPEG = b"\xff\xd8 a picture"


def heard(topic, value="true", operation="Changed"):
    return (f'<n:NotificationMessage><n:Topic>tns1:RuleEngine/{topic}</n:Topic><n:Message><t:Message '
            f'PropertyOperation="{operation}"><t:Data><t:SimpleItem Name="State" Value="{value}"/></t:Data></t:Message>'
            "</n:Message></n:NotificationMessage>")


class Bell:
    """The doorbell's side. named: the address it gives for itself, which can be wrong. rounds: what each question hears."""

    def __init__(self):
        self.named, self.rounds, self.asked, self.sent = "http://10.0.0.9:8000", [], [], []
        self.clock, self.has_events, self.picture = datetime.now(timezone.utc), True, httpx.Response(200, content=JPEG)

    def post(self, address, content, **how):
        body = ElementTree.fromstring(content).find("{*}Body")[0]
        name = body.tag.rpartition("}")[2]
        self.asked.append(name)
        self.sent.append((name, address, content.decode()))
        said = getattr(self, name, lambda: "")()
        if isinstance(said, Exception):
            raise said
        return httpx.Response(400 if "Fault" in said else 200, content=(
            '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" xmlns:n="http://docs.oasis-open.org/wsn/b-2" '
            f'xmlns:t="http://www.onvif.org/ver10/schema"><s:Body>{said}</s:Body></s:Envelope>').encode())

    def get(self, address, auth=None, **how):
        self.sent.append(("picture", address, type(auth).__name__))
        return self.picture

    def GetSystemDateAndTime(self):
        c = self.clock
        return (f"<t:UTCDateTime><t:Time><t:Hour>{c.hour}</t:Hour><t:Minute>{c.minute}</t:Minute><t:Second>{c.second}"
                f"</t:Second></t:Time><t:Date><t:Year>{c.year}</t:Year><t:Month>{c.month}</t:Month><t:Day>{c.day}</t:Day>"
                "</t:Date></t:UTCDateTime>")

    def GetCapabilities(self):
        events = f"<t:Events><t:XAddr>{self.named}/events</t:XAddr></t:Events>" if self.has_events else ""
        return f"{events}<t:Media><t:XAddr>{self.named}/media</t:XAddr></t:Media>"

    def GetDeviceInformation(self):
        return "<t:Manufacturer>Example</t:Manufacturer><t:Model>Front door</t:Model>"

    def GetEventProperties(self):
        return "<n:TopicSet><t:RuleEngine><MyRuleDetector><Visitor/><FaceDetect/></MyRuleDetector></t:RuleEngine></n:TopicSet>"

    def GetProfiles(self):
        return '<t:Profiles token="main"/>'

    def GetSnapshotUri(self):
        return f"<t:Uri>{self.named}/snap.jpg?size=full</t:Uri>"

    def CreatePullPointSubscription(self):
        return f"<n:SubscriptionReference><n:Address>{self.named}/pull/1</n:Address></n:SubscriptionReference>"

    def PullMessages(self):
        return self.rounds.pop(0) if self.rounds else KeyboardInterrupt()


@pytest.fixture
def bell(monkeypatch, tmp_path):
    stand_in = Bell()
    for name, value in {"DOORBELL_URL": HOME, "DOORBELL_USER": "admin", "DOORBELL_PASSWORD": "front-door-pass"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(doorbell.httpx, "post", stand_in.post)
    monkeypatch.setattr(doorbell.httpx, "get", stand_in.get)
    monkeypatch.setattr(doorbell.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(doorbell, "_home", lambda: tmp_path)
    return stand_in


def co(*args):
    result = CliRunner().invoke(doorbell.doorbell_app, [str(arg) for arg in args])
    if result.exception and not isinstance(result.exception, SystemExit):
        raise result.exception
    return [json.loads(line) for line in result.stdout.splitlines() if line.startswith(("{", "["))]


def test_devices_names_only_the_events_it_knows(bell):
    assert co("devices") == [[{"maker": "Example", "model": "Front door", "address": "192.168.1.30", "announces": ["ring"]}]]


def test_a_camera_without_events_is_shown_and_cannot_be_watched(bell):
    bell.has_events = False
    assert co("devices")[0][0]["announces"] == []
    with pytest.raises(ExperimentError, match="no events"):
        co("watch")


def test_the_login_goes_only_to_the_address_the_user_gave(bell, tmp_path):
    co("snapshot", "--out", tmp_path / "door.jpg")
    assert all(address.startswith(HOME + "/") for _, address, _ in bell.sent)
    assert bell.sent[-1][1] == HOME + "/snap.jpg?size=full"


def test_the_password_is_never_sent_as_it_is(bell):
    co("devices")
    assert "PasswordDigest" in bell.sent[-1][2]
    assert not any("front-door-pass" in content for _, _, content in bell.sent)


def test_a_doorbell_whose_clock_is_hours_off_gets_its_own_time(bell):
    bell.clock = datetime.now(timezone.utc) - timedelta(hours=3)
    co("devices")
    created = ElementTree.fromstring(bell.sent[-1][2]).findtext(".//{*}Created")
    assert abs(datetime.fromisoformat(created.replace("Z", "+00:00")) - bell.clock) < timedelta(seconds=30)
    assert "Security" not in bell.sent[0][2]  # the clock is read before any login


def test_a_ring_is_one_line_and_ends_once(bell):
    bell.rounds = ["", heard("MyRuleDetector/Visitor") + heard("MyRuleDetector/Visitor", "false")]
    lines = co("watch", "--once")
    assert [line["event"] for line in lines] == ["ring"]
    assert abs(datetime.fromisoformat(lines[0]["time"]) - datetime.now(timezone.utc)) < timedelta(seconds=30)


def test_how_things_stood_before_is_not_a_ring(bell):
    bell.rounds = [heard("MyRuleDetector/Visitor", operation="Initialized"), heard("MyRuleDetector/Package")]
    with pytest.raises(BaseException):
        co("watch", "--once")
    assert [line["event"] for line in co("events")[0]["events"]] == ["parcel"]


def test_people_and_motion_are_kept_but_not_printed(bell):
    bell.rounds = [heard("MyRuleDetector/PeopleDetect") + heard("CellMotionDetector/Motion", "1")
                   + heard("MyRuleDetector/Visitor")]
    assert [line["event"] for line in co("watch", "--once")] == ["ring"]
    assert [line["event"] for line in co("events")[0]["events"]] == ["person", "motion", "ring"]


def test_an_event_it_does_not_know_is_left_out(bell):
    bell.rounds = [heard("MyRuleDetector/FaceDetect") + heard("MyRuleDetector/Visitor")]
    co("watch", "--once")
    assert [line["event"] for line in co("events")[0]["events"]] == ["ring"]


def test_pictures_are_taken_only_when_asked_and_kept_for_a_day(bell, tmp_path):
    old, recent = tmp_path / "old.jpg", tmp_path / "recent.jpg"
    for picture, hours in ((old, 25), (recent, 23)):
        picture.write_bytes(JPEG)
        os.utime(picture, (time.time() - hours * 3600,) * 2)
    bell.rounds = [heard("MyRuleDetector/Visitor"), heard("MyRuleDetector/Visitor")]
    assert "picture" not in co("watch", "--once")[0]
    assert not old.exists() and recent.exists()
    taken = co("watch", "--once", "--pictures")[0]["picture"]
    with open(taken, "rb") as picture:
        assert picture.read() == JPEG


def test_a_ring_is_told_even_when_the_picture_fails(bell):
    bell.rounds, bell.picture = [heard("MyRuleDetector/Visitor")], httpx.Response(503)
    line = co("watch", "--once", "--pictures")[0]
    assert line["event"] == "ring" and "HTTP 503" in line["no_picture"]


def test_events_shows_when_nobody_listened(bell):
    bell.rounds = [heard("MyRuleDetector/Visitor"), httpx.ConnectError("gone"), heard("MyRuleDetector/Visitor")]
    co("watch", "--once")
    bell.rounds.insert(0, "")
    co("watch", "--once")
    answer = co("events")[0]
    assert len(answer["events"]) == 2 and len(answer["listened"]) == 3


def test_a_killed_watch_ends_at_its_last_sign_of_life(bell, tmp_path):
    begin = datetime.now().astimezone().replace(microsecond=0) - timedelta(seconds=50)
    log = tmp_path / "events.jsonl"
    log.write_text(json.dumps({"time": begin.isoformat(), "watch": "on"}) + "\n", encoding="utf-8")
    os.utime(log, (begin.timestamp() + 20,) * 2)
    since = begin.date().isoformat()
    assert datetime.fromisoformat(co("events", "--since", since)[0]["listened"][0][1]) == begin + timedelta(seconds=20)


def test_since_leaves_older_events_out_and_refuses_a_wrong_date(bell, tmp_path):
    (tmp_path / "events.jsonl").write_text('{"time": "2020-01-01T10:00:00+00:00", "event": "ring"}\n', encoding="utf-8")
    assert co("events")[0]["events"] == []
    assert len(co("events", "--since", "2019-12-30")[0]["events"]) == 1
    with pytest.raises(ExperimentError, match="no date"):
        co("events", "--since", "yesterday")


def test_a_wrong_login_says_which_settings_to_check(bell):
    bell.GetCapabilities = lambda: "<s:Fault><s:Reason><s:Text>Sender not Authorized</s:Text></s:Reason></s:Fault>"
    with pytest.raises(ExperimentError, match="Sender not Authorized.*DOORBELL_PASSWORD"):
        co("watch")


def test_something_that_is_not_onvif_is_named(bell, monkeypatch):
    monkeypatch.setattr(doorbell.httpx, "post", lambda *args, **how: httpx.Response(404, content=b"<html><p>no"))
    with pytest.raises(ExperimentError, match="nothing in ONVIF"):
        co("devices")


def test_a_snapshot_never_replaces_a_file(bell, tmp_path):
    (tmp_path / "door.jpg").write_bytes(b"mine")
    with pytest.raises(ExperimentError, match="must be a new .jpg"):
        co("snapshot", "--out", tmp_path / "door.jpg")
    assert bell.asked == []


def test_a_public_address_without_https_is_refused(bell, monkeypatch):
    monkeypatch.setenv("DOORBELL_URL", "http://8.8.8.8:8000")
    with pytest.raises(ExperimentError, match="must start with https"):
        co("devices")
    assert bell.sent == []
