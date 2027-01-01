"""co mesh: the command with an invented radio side, and the radio side with an invented radio."""

import importlib
import io
import json
import sys
import threading
import types

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import mesh
from connectonion.cli.commands.experiments.api import ExperimentError

HELLO = {"message": {"id": 7, "from": "!00000022", "text": "hello"}}


class Side:
    """What mesh_side.py would print, and what it was asked."""
    lines, code, asked = [], 0, None

    def start(self, ask):
        self.asked = ask
        said = "".join((line if isinstance(line, str) else json.dumps(line)) + "\n" for line in self.lines)
        return types.SimpleNamespace(stdout=io.StringIO(said), stdin=io.StringIO(), wait=lambda: self.code,
                                     kill=lambda: None)


@pytest.fixture
def side(monkeypatch):
    side = Side()
    monkeypatch.setattr(mesh, "_start", side.start)
    return side


def co(*words):
    return CliRunner().invoke(mesh.mesh_app, [str(word) for word in words])


def answer(*words):
    result = co(*words)
    assert result.exception is None, result.exception
    return json.loads(result.stdout.splitlines()[-1])


def refusal(*words):
    error = co(*words).exception
    assert isinstance(error, ExperimentError), error
    assert "Next:" in str(error)
    return str(error)


def sent(problem, by_other_radio=False):
    return {"sent": {"id": 5, "problem": problem, "by_other_radio": by_other_radio}}


def test_send_only_says_who_could_read_it_until_yes(side):
    assert "one radio" in answer("send", "hi", "--to", "!00000022")["note"]
    assert "anybody" in answer("send", "hi", "--to", "everyone", "--channel", 1)["note"]
    assert side.asked is None


def test_a_confirmed_message_and_one_that_nobody_confirmed_read_differently(side):
    side.lines = [sent("NONE", True)]
    assert answer("send", "hi", "--to", "!00000022", "--yes")["confirmed"] is True
    side.lines = [sent("MAX_RETRANSMIT")]
    said = answer("send", "hi", "--to", "!00000022", "--yes")
    assert said["confirmed"] is False and "may have arrived" in said["note"]


def test_a_message_that_was_only_passed_on_is_not_called_received(side):
    side.lines = [sent("NONE")]
    assert answer("send", "hi", "--to", "!00000022", "--yes")["confirmed"] is False
    assert "not known" in answer("send", "hi", "--to", "everyone", "--yes")["note"]


def test_a_message_the_other_radio_refused_is_an_error(side):
    side.lines = [sent("PKI_SEND_FAIL_PUBLIC_KEY")]
    assert "keys" in refusal("send", "hi", "--to", "!00000022", "--yes")


def test_messages_that_came_along_are_printed_before_an_error(side):
    side.lines = [sent("PKI_UNKNOWN_PUBKEY"), HELLO]
    result = co("send", "hi", "--to", "!00000022", "--yes")
    assert isinstance(result.exception, ExperimentError) and json.loads(result.stdout) == {"messages": [HELLO["message"]]}
    side.lines, side.code = [HELLO, "The connection to the radio was lost."], 1
    result = co("receive")
    assert "was lost" in str(result.exception) and json.loads(result.stdout) == {"messages": [HELLO["message"]]}


def test_a_message_that_went_out_is_reported_even_when_the_goodbye_fails(side):
    side.lines, side.code = [sent("NONE", True), "OSError: gone"], 1
    assert answer("send", "hi", "--to", "!00000022", "--yes")["confirmed"] is True


def test_a_message_that_is_too_long_says_by_how_much(side):
    assert "10 over" in refusal("send", "你" * 70, "--to", "everyone", "--yes")
    assert "0 bytes" in refusal("send", "", "--to", "everyone", "--yes")
    assert side.asked is None


@pytest.mark.parametrize("to", ["bob", "!123", "28979058", "^all"])
def test_what_is_not_a_radio_is_refused_before_anything_is_sent(side, to):
    refusal("send", "hi", "--to", to, "--yes")
    assert side.asked is None


def test_everyone_and_the_channel_reach_the_radio(side):
    side.lines = [sent("NONE")]
    answer("send", "hi", "--to", "everyone", "--channel", 2, "--yes")
    assert (side.asked["to"], side.asked["channel"], side.asked["text"]) == ("^all", 2, "hi")


def test_messages_that_waited_come_with_any_answer(side):
    side.lines = [{"nodes": []}, HELLO]
    assert answer("nodes")["messages"] == [HELLO["message"]]
    side.lines = [sent("NONE", True), HELLO]
    assert answer("send", "hi", "--to", "!00000022", "--yes")["messages"] == [HELLO["message"]]


def test_receive_and_listen_print_what_was_heard(side):
    side.lines = [HELLO, HELLO]
    assert len(answer("receive", "--seconds", 5)["messages"]) == 2 and side.asked["seconds"] == 5
    assert [json.loads(line)["text"] for line in co("listen").stdout.splitlines()] == ["hello", "hello"]


def test_a_radio_that_is_not_there_says_what_to_check(side):
    side.lines, side.code = ["Traceback (most recent call last):", "ConnectionRefusedError: refused"], 1
    said = refusal("nodes")
    assert "ConnectionRefusedError: refused" in said and "MESH_RADIO" in said


def test_the_python_of_the_users_own_install_is_found(monkeypatch, tmp_path):
    monkeypatch.setattr(mesh.importlib.util, "find_spec", lambda name: None)
    monkeypatch.setattr(mesh.shutil, "which", lambda name: None)
    with pytest.raises(ExperimentError, match="pip install meshtastic"):
        mesh._python()
    program = tmp_path / "meshtastic"
    monkeypatch.setattr(mesh.shutil, "which", lambda name: str(program))
    program.write_bytes(b"#!/opt/tools/bin/python3.12\nimport sys\n")
    assert mesh._python() == "/opt/tools/bin/python3.12"
    program.write_bytes(b"MZ\x90\x00")  # a Windows program names no Python
    with pytest.raises(ExperimentError, match="in the Python that runs this"):
        mesh._python()


@pytest.fixture
def radio(monkeypatch):
    """mesh_side.py with an invented meshtastic package. The link notes what is done to it."""
    done = []

    class Link:
        myInfo = types.SimpleNamespace(my_node_num=17)
        localNode = types.SimpleNamespace(localConfig=types.SimpleNamespace(lora=types.SimpleNamespace(region=3)))
        nodesByNum = {17: {"user": {"longName": "Home"}}, 34: {"user": {"longName": "Hiker"}, "hopsAway": 1}}
        answers = {"from": 34, "decoded": {"routing": {"errorReason": "NONE"}}}

        def __init__(self, host, portNumber):
            self.hostname, self.isConnected = host, threading.Event()
            self.isConnected.set()
            done.append((host, portNumber))

        def sendData(self, data, to, onResponse, **_):
            done.append((data, to))
            onResponse(self.answers)
            return types.SimpleNamespace(id=5)

        def close(self):
            done.append("close")

    modules = {name: types.ModuleType(name) for name in ("pubsub", "meshtastic", "meshtastic.mesh_interface",
                                                        "meshtastic.tcp_interface")}
    modules["pubsub"].pub = types.SimpleNamespace(subscribe=lambda *_: None)
    modules["meshtastic.mesh_interface"].MeshInterface = types.SimpleNamespace(close=lambda link: done.append("goodbye"))
    modules["meshtastic.tcp_interface"].TCPInterface = Link
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.delitem(sys.modules, "connectonion.cli.commands.experiments.mesh_side", raising=False)
    side = importlib.import_module("connectonion.cli.commands.experiments.mesh_side")
    monkeypatch.setattr(side, "SETTLE", 0)
    monkeypatch.setattr(side.Radio, "watch_stdin", lambda self: None)
    yield types.SimpleNamespace(side=side, done=done, link=Link)
    sys.modules.pop("connectonion.cli.commands.experiments.mesh_side", None)


def ask(radio, monkeypatch, capsys, **request):
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"radio": "10.0.0.5", "seconds": 1, **request}) + "\n"))
    radio.side.main()
    return [json.loads(line) for line in capsys.readouterr().out.splitlines()]


def test_the_radio_side_names_the_radios_and_says_goodbye(radio, monkeypatch, capsys):
    found = ask(radio, monkeypatch, capsys, do="nodes")[0]["nodes"]
    assert [(one["id"], one["name"], one["this_radio"], one["hops"]) for one in found] == [
        ("!00000011", "Home", True, None), ("!00000022", "Hiker", False, 1)]
    assert radio.done == [("10.0.0.5", 4403), "goodbye", "close"]


def test_the_radio_side_tells_the_other_radio_from_its_own(radio, monkeypatch, capsys):
    request = {"do": "send", "text": "hi", "to": "!00000022", "channel": 0}
    assert ask(radio, monkeypatch, capsys, **request)[0]["sent"] == {"id": 5, "problem": "NONE", "by_other_radio": True}
    monkeypatch.setitem(radio.link.answers, "from", 17)
    assert ask(radio, monkeypatch, capsys, **request)[0]["sent"]["by_other_radio"] is False


def test_a_radio_without_a_region_is_never_told_to_send(radio, monkeypatch, capsys):
    monkeypatch.setattr(radio.link.localNode.localConfig.lora, "region", 0)
    with pytest.raises(SystemExit, match="region"):
        ask(radio, monkeypatch, capsys, do="send", text="hi", to="^all", channel=0)
    assert radio.done == [("10.0.0.5", 4403), "goodbye", "close"]


def test_a_radio_that_went_away_is_not_a_quiet_mesh(radio, monkeypatch, capsys):
    monkeypatch.setattr(radio.side.Radio, "still_there", lambda self, check=radio.side.Radio.still_there: (
        self.link.isConnected.clear(), check(self)))
    for do in ("listen", "receive"):
        with pytest.raises(SystemExit, match="lost"):
            ask(radio, monkeypatch, capsys, do=do)


def test_a_text_packet_becomes_a_message(radio):
    one = radio.side.Radio("10.0.0.5:4404")
    one.on_text({"id": 9, "from": 34, "to": 0xFFFFFFFF, "hopStart": 3, "hopLimit": 1, "rxSnr": 6.5,
                 "decoded": {"text": "soup"}}, one.link)
    assert radio.done[0] == ("10.0.0.5", 4404)
    assert one.heard == [{"id": 9, "from": "!00000022", "name": "Hiker", "to": "everyone", "channel": 0, "text": "soup",
                          "hops": 2, "snr_db": 6.5}]
