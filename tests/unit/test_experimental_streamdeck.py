"""`co streamdeck` (#4366), offline: the files the command writes, and the plugin itself run by Node.js against a stand-in
for the Stream Deck app that speaks the messages of docs.elgato.com."""

import json
import re
import shutil
import subprocess
import sys
import threading
import zipfile
from urllib.parse import unquote

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
RUN = ["bind", "3", "--run", "co ai 'Sort my inbox'", "--label", "Inbox"]
STATES = {"#27272A": "idle", "#1D4ED8": "working", "#B45309": "waiting", "#15803D": "done", "#B91C1C": "failed"}


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path / "conf"))
    monkeypatch.setenv("PATH", "/my/own/path")
    monkeypatch.chdir(tmp_path)
    return tmp_path.resolve() / "conf" / "stream-deck"


def deck(*args):
    result = runner.invoke(app, ["streamdeck", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["streamdeck", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_bind_shows_the_command_and_its_consequence_before_it_writes_anything(folder):
    preview = deck(*RUN)
    assert preview["target"] == {"key": 3} and preview["body"]["run"] == "co ai 'Sort my inbox'"
    assert "with your rights" in preview["note"] and "co streamdeck unbind 3" in preview["note"]
    assert not folder.exists()


def test_a_bound_key_remembers_the_folder_and_the_path_of_the_terminal(folder, tmp_path):
    assert "Drag ConnectOnion > Start an agent" in deck(*RUN, "--yes")["next"]
    saved = json.loads((folder / "bindings.json").read_text(encoding="utf-8"))["3"]
    assert saved == {"run": "co ai 'Sort my inbox'", "label": "Inbox", "cwd": str(tmp_path), "path": "/my/own/path"}


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no such file modes")
def test_nobody_else_may_change_what_a_key_starts(folder):
    deck(*RUN, "--yes")
    assert (folder / "bindings.json").stat().st_mode & 0o077 == 0 and folder.stat().st_mode & 0o077 == 0


def test_binding_a_key_again_says_what_it_replaces(folder):
    deck(*RUN, "--yes")
    assert "It replaces: co ai 'Sort my inbox'" in deck("bind", "3", "--run", "co ai hello")["note"]


def test_unbind_returns_the_command_so_that_it_can_be_bound_again(folder):
    deck(*RUN, "--yes")
    assert deck("unbind", "3")["was"]["run"] == "co ai 'Sort my inbox'"
    assert "No command is bound to key 3" in failure("unbind", "3")


def test_list_joins_what_is_bound_with_what_the_app_reported(folder):
    deck(*RUN, "--yes")
    (folder / "state.json").write_text('[{"key": 7, "device": "Stream Deck MK.2"}, '
                                       '{"key": 3, "device": "Stream Deck MK.2", "state": "failed", "exit": 1}]', encoding="utf-8")
    three, seven = deck("list")["keys"]
    assert (three["key"], three["run"], three["state"], three["last_exit_code"]) == (3, "co ai 'Sort my inbox'", "failed", 1)
    assert (seven["key"], seven["run"], seven["on_the_deck"]) == (7, None, True)


def test_list_before_the_plugin_is_there_says_how_to_begin(folder):
    assert "co streamdeck plugin" in failure("list")


@pytest.mark.parametrize("args,said", [
    (["show", "3", "waiting"], "No command is bound to key 3"),
    (["show", "3", "purple"], "purple is not one of"),
    (["bind", "3", "--run", " "], "--run a command"),
    (["bind", "3", "--run", "x", "--label", "Far too long a label"], "1 to 12 characters"),
    (["plugin", "co.zip"], ".streamDeckPlugin file"),
])
def test_input_that_makes_no_sense_changes_nothing(folder, args, said):
    assert said in failure(*args)
    assert not folder.exists()


def test_the_plugin_file_holds_everything_its_manifest_names(folder, tmp_path):
    deck("plugin", "co.streamDeckPlugin")
    with zipfile.ZipFile(tmp_path / "co.streamDeckPlugin") as package:
        names = {name.removeprefix("ai.openonion.co.sdPlugin/") for name in package.namelist()}
        manifest = json.loads(package.read("ai.openonion.co.sdPlugin/manifest.json"))
        assert json.loads(package.read("ai.openonion.co.sdPlugin/folder.json")) == {"folder": str(folder)}
    action = manifest["Actions"][0]
    assert {manifest["CodePath"], manifest["Icon"] + ".png", manifest["Icon"] + "@2x.png", action["Icon"] + ".svg",
            action["States"][0]["Image"] + ".svg"} <= names
    assert "must be a new" in failure("plugin", "co.streamDeckPlugin")


def _node():
    node = shutil.which("node")
    version = subprocess.run([node, "--version"], capture_output=True, text=True).stdout if node else "v0"
    return node if int(re.match(r"v(\d+)", version)[1]) >= 22 else None


NODE = _node()


@pytest.mark.skipif(not NODE, reason="the plugin needs Node.js 22 or later; the Stream Deck app brings 24")
def test_a_press_runs_the_command_and_the_key_shows_how_it_goes(folder, tmp_path):
    from websockets.sync.server import serve

    deck("bind", "7", "--run", "echo sorted by key $CO_KEY %CO_KEY%", "--label", "Sort", "--yes")
    deck("bind", "3", "--run", "exit 4", "--label", "Break", "--yes")
    deck("plugin", "co.streamDeckPlugin")
    with zipfile.ZipFile(tmp_path / "co.streamDeckPlugin") as package:
        package.extractall(tmp_path / "app")
    seen = []

    def stream_deck(socket):
        def tell(event, column, row):
            socket.send(json.dumps({"event": event, "context": f"{column},{row}", "device": "D",
                                    "payload": {"controller": "Keypad", "coordinates": {"column": column, "row": row}}}))

        def until(state, context):
            while seen[-1:] != [(context, state)]:
                message = json.loads(socket.recv(timeout=20))
                if message["event"] == "setImage":
                    color = re.search(r'fill="(#\w+)"', unquote(message["payload"]["image"]))[1]
                    seen.append((message["context"], STATES[color]))
                elif message["event"] == "showAlert":
                    seen.append((message["context"], "alert"))

        assert json.loads(socket.recv(timeout=20)) == {"event": "registerPlugin", "uuid": "U"}
        tell("willAppear", 1, 1)     # key 7 of a deck with five columns
        until("idle", "1,1")
        tell("keyDown", 1, 1)
        until("working", "1,1")
        until("done", "1,1")
        tell("willAppear", 2, 0)     # key 3
        tell("keyDown", 2, 0)
        until("failed", "2,0")
        tell("willAppear", 0, 0)     # key 1 starts nothing
        tell("keyDown", 0, 0)
        until("alert", "0,0")

    with serve(stream_deck, "127.0.0.1", 0) as server:
        info = {"devices": [{"id": "D", "name": "Stream Deck MK.2", "size": {"columns": 5, "rows": 3}}]}
        plugin = subprocess.Popen([NODE, str(tmp_path / "app" / "ai.openonion.co.sdPlugin" / "plugin.js"), "-port",
                                   str(server.socket.getsockname()[1]), "-pluginUUID", "U", "-registerEvent",
                                   "registerPlugin", "-info", json.dumps(info)])
        serving = threading.Thread(target=server.serve_forever)
        serving.start()
        assert plugin.wait(timeout=40) == 0     # it ends when the app closes the connection
        server.shutdown()
        serving.join()
    assert seen[-1] == ("0,0", "alert")
    assert re.match(r"sorted by key .*7", (folder / "7.log").read_text(encoding="utf-8"))
    states = {one["key"]: (one["state"], one["last_exit_code"]) for one in deck("list")["keys"]}
    assert states == {1: ("idle", None), 3: ("failed", 4), 7: ("done", 0)}
