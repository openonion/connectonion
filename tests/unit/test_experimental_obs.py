"""`co obs` (#4198) against a small OBS on this computer's loopback: the real sign-in, and the answers and
codes that OBS 30.0.2 gave when it was asked the same things.
"""

import base64
import json
import threading
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner
from websockets.sync.server import serve

from connectonion import environment
from connectonion.cli.commands.experiments import obs
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app
from connectonion.useful_plugins.image_result_formatter import _is_base64_image

runner = CliRunner()
# The password, salt and challenge of the example in OBS's protocol guide, and the one answer OBS takes for them.
PASSWORD = "supersecretpassword"
ASKED = {"salt": "lM1GncleQOaCu9lT1yeUZhFYnqhsLLP1G5lAGo3ixaI=", "challenge": "+IxH4CnCiqpX1rM9scsNynZzbOe4KhDeYcTNS3PDaeY="}
ANSWER = "1Ct943GAT+6YQUUX47Ia/ncufilbe6+oD6lY+5kaCu4="
PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 2_000_000 + b"IEND\xaeB`\x82"  # over the 1 MiB a WebSocket client accepts by default


class FakeOBS:
    def __init__(self):
        self.scene, self.scenes = "Intro", ["Webcam", "Screen demo", "Intro"]  # bottom of OBS's list first
        self.muted = {"Mic/Aux": False}
        self.active = {"Record": False, "Stream": False}
        self.follows = {"Record": 0, "Stream": 0}   # status answers before an output does what it was told; None: never
        self.pending, self.asked, self.not_ready = {}, [], False

    def talk(self, connection):
        connection.send(json.dumps({"op": 0, "d": {"rpcVersion": 1, "authentication": ASKED}}))
        said = json.loads(connection.recv())["d"]
        if said.get("authentication") != ANSWER:
            return connection.close(4009, "Authentication failed.")
        connection.send(json.dumps({"op": 2, "d": {"negotiatedRpcVersion": 1}}))
        for message in connection:
            asked = json.loads(message)["d"]
            code, data = self.answer(asked["requestType"], asked["requestData"])
            connection.send(json.dumps({"op": 7, "d": {
                "requestType": asked["requestType"], "requestId": asked["requestId"], "responseData": data,
                "requestStatus": {"result": code == 100, "code": code, "comment": "OBS's own words"}}}))

    def answer(self, request, fields):
        self.asked.append(request)
        if self.not_ready:
            return 207, None
        for output in ("Record", "Stream"):
            if request == f"Get{output}Status":
                return 100, self.output(output)
            if request in (f"Start{output}", f"Stop{output}"):
                start = request.startswith("Start")
                if self.active[output] == start:
                    return (500 if start else 501), None
                self.pending[output] = [self.follows[output], start]
                return 100, {"outputPath": "/Users/me/Movies/take.mkv"} if request == "StopRecord" else None
        if request == "GetSceneList":
            return 100, {"currentProgramSceneName": self.scene, "scenes": [{"sceneName": one} for one in self.scenes]}
        if request == "SetCurrentProgramScene":
            if fields["sceneName"] not in self.scenes:
                return 600, None
            self.scene = fields["sceneName"]
            return 100, None
        if request == "GetInputList":
            return 100, {"inputs": [{"inputName": "Title card"}, *({"inputName": one} for one in self.muted)]}
        if request in ("GetInputMute", "SetInputMute"):
            if fields["inputName"] not in self.muted:
                return 604 if fields["inputName"] == "Title card" else 600, None
            if request == "SetInputMute":
                self.muted[fields["inputName"]] = fields["inputMuted"]
            return 100, {"inputMuted": self.muted[fields["inputName"]]}
        assert request == "GetSourceScreenshot" and fields["sourceName"] == self.scene
        return 100, {"imageData": f"data:image/{fields['imageFormat']};base64," + base64.b64encode(PNG).decode()}

    def output(self, output):
        if output in self.pending:
            left, to = self.pending[output]
            if left == 0:
                self.active[output] = to
                del self.pending[output]
            elif left:
                self.pending[output][0] = left - 1
        return {"outputActive": self.active[output], "outputPaused": False, "outputReconnecting": False,
                "outputTimecode": "00:00:00.000"}


@pytest.fixture
def studio(monkeypatch):
    fake = FakeOBS()
    with serve(fake.talk, "127.0.0.1", 0) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        fake.settings = {"OBS_WEBSOCKET_URL": f"ws://127.0.0.1:{server.socket.getsockname()[1]}",
                         "OBS_WEBSOCKET_PASSWORD": PASSWORD}
        monkeypatch.setattr(environment, "load_environment", lambda: None)
        monkeypatch.setattr(environment, "setting", lambda name: fake.settings.get(name))
        clock = SimpleNamespace(now=0)
        monkeypatch.setattr(obs, "time", SimpleNamespace(
            monotonic=lambda: clock.now, sleep=lambda seconds: setattr(clock, "now", clock.now + seconds)))
        yield fake
        server.shutdown()
        thread.join()


def run(*args):
    result = runner.invoke(app, ["obs", *args])
    assert result.exit_code == 0, result.exception
    return result


def state(*args):
    return json.loads(run(*args).stdout)


def failure(*args):
    error = runner.invoke(app, ["obs", *args]).exception
    assert isinstance(error, ExperimentError), error
    assert PASSWORD not in str(error)
    return str(error)


def test_status_lists_scenes_as_obs_shows_them_and_only_inputs_with_sound(studio):
    now = state("status")
    assert now["scene"] == "Intro" and now["scenes"] == ["Intro", "Screen demo", "Webcam"]
    assert now["audio"] == [{"name": "Mic/Aux", "muted": False}]
    assert not now["recording"]["active"] and not now["streaming"]["active"]


def test_scene_and_mute_print_the_state_they_led_to(studio):
    assert state("scene", "Screen demo")["scene"] == "Screen demo"
    assert state("mute", "Mic/Aux")["audio"] == [{"name": "Mic/Aux", "muted": True}]
    assert state("unmute", "Mic/Aux")["audio"] == [{"name": "Mic/Aux", "muted": False}]


def test_a_name_obs_does_not_have_is_answered_with_the_names_it_has(studio):
    assert "Intro, Screen demo, Webcam" in failure("scene", "Demo")
    for name in ("Mic", "Title card"):  # unknown, and an input without sound
        assert "It has: Mic/Aux" in failure("mute", name)


def test_recording_waits_for_obs_and_gives_the_file(studio):
    studio.follows["Record"] = 3
    assert state("record", "start")["recording"]["active"]
    assert "already recording" in failure("record", "start")
    stopped = state("record", "stop")
    assert stopped["file"] == "/Users/me/Movies/take.mkv" and not stopped["recording"]["active"]
    assert "not recording" in failure("record", "stop")


def test_going_live_previews_without_talking_to_obs(studio, monkeypatch):
    monkeypatch.setattr(environment, "setting", lambda name: pytest.fail("A preview must not read credentials"))
    note = state("stream", "start")["note"]
    assert "watch" in note and "co obs stream stop" in note
    assert not studio.asked


def test_going_live_and_ending_it(studio):
    assert state("stream", "start", "--yes")["streaming"]["active"]
    assert not state("stream", "stop")["streaming"]["active"]
    assert "not live" in failure("stream", "stop")


def test_a_stream_obs_accepted_but_never_started_is_a_failure(studio):
    # Seen on OBS 30.0.2 with no stream key: StartStream says yes, and OBS shows a message box instead of streaming.
    studio.follows["Stream"] = None
    said = failure("stream", "start", "--yes")
    assert "stream key" in said and "co obs stream stop" in said
    assert studio.asked.count("StartStream") == 1


def test_screenshot_is_a_picture_co_ai_looks_at_and_replaces_nothing(studio, tmp_path):
    picture = tmp_path / "now.png"
    result = run("screenshot", str(picture))
    assert picture.read_bytes() == PNG
    assert _is_base64_image(result.output)[0]
    assert "already there" in failure("screenshot", str(picture))
    assert ".png or .jpg" in failure("screenshot", str(tmp_path / "now.gif"))
    assert "Cannot write" in failure("screenshot", str(tmp_path / "gone" / "now.png"))


def test_a_missing_or_wrong_password_says_where_obs_shows_it(studio):
    for password, told in ((None, "asks for its password"), ("old", "refused the password")):
        studio.settings["OBS_WEBSOCKET_PASSWORD"] = password
        said = failure("status")
        assert told in said and "Show Connect Info" in said and "co env set OBS_WEBSOCKET_PASSWORD" in said


def test_obs_closed_or_still_starting(studio, monkeypatch):
    studio.not_ready = True
    assert "still starting" in failure("status")

    def refused(address, timeout):
        assert address == ("127.0.0.1", 4455)  # OBS's own default, with nothing set
        raise ConnectionRefusedError

    monkeypatch.setattr(obs.socket, "create_connection", refused)
    del studio.settings["OBS_WEBSOCKET_URL"]
    assert "Enable WebSocket server" in failure("status")


def test_another_program_on_the_port_is_not_taken_for_obs(studio):
    with serve(lambda connection: connection.send("hello"), "127.0.0.1", 0) as other:
        thread = threading.Thread(target=other.serve_forever)
        thread.start()
        studio.settings["OBS_WEBSOCKET_URL"] = f"ws://127.0.0.1:{other.socket.getsockname()[1]}"
        assert "not as OBS" in failure("status")
        other.shutdown()
        thread.join()


@pytest.mark.parametrize("address,told", [("ws://studio.example.com:4455", "wss://"), ("http://127.0.0.1:4455", "ws://"),
                                          ("ws://127.0.0.1:<port>", "ws://192"), ("ws://127.0.0.1:99999", "ws://192")])
def test_the_address_is_a_websocket_and_plain_only_at_home(studio, address, told):
    studio.settings["OBS_WEBSOCKET_URL"] = address
    assert told in failure("status")


def test_help_says_what_runs_at_once():
    page = runner.invoke(app, ["obs", "--help"], env={"COLUMNS": "400"}).output
    assert "Going live previews until" in page and "everything else runs at once" in page and "Experimental" in page
