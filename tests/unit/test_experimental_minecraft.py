"""`co minecraft` (#4277), offline: a small pretend server keeps blocks, answers in the words a real one uses, and
speaks RCON's packets."""

import io
import json
import re
import socket
import struct

import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.commands.experiments import minecraft as command
from connectonion.cli.main import app

runner = CliRunner()
WORLD, END = "minecraft:overworld", "minecraft:the_end"
HERE = "<--[HERE]"


def corners(words):
    numbers = [int(word) for word in words]
    return [tuple(numbers[i:i + 3]) for i in range(0, len(numbers), 3)]


def inside(low, high):
    return [(x, y, z) for x in range(low[0], high[0] + 1) for y in range(low[1], high[1] + 1) for z in range(low[2], high[2] + 1)]


class Server:
    """Blocks by world and place. Everything not named is air."""

    def __init__(self):
        self.blocks = {WORLD: {(x, 63, z): "grass_block" for x in range(-3, 30) for z in range(-3, 30)}, END: {}}
        self.loaded, self.commands, self.answers = True, [], {}
        self.password, self.fills_left = "fake-secret", None  # a number: the connection is lost after so many fills
        self.lost_at = None  # the server is gone from the first command that starts so

    def answer(self, line):
        self.commands.append(line)
        if line in self.answers:
            return self.answers[line]
        world, rest = WORLD, line
        if line.startswith("execute in "):
            _, _, world, rest = line.split(" ", 3)
        words = rest.removeprefix("run ").split()
        blocks = self.blocks[world]
        if words[:2] == ["if", "loaded"]:
            return "Test passed" if self.loaded else "Test failed"
        if words[:2] == ["if", "block"]:
            return "Test failed" if "plankz" not in words[-1] else f"Unknown block type 'minecraft:{words[-1]}'{HERE}"
        if words[:2] == ["if", "blocks"]:
            low, high, _ = corners(words[2:11])
            return f"Test passed. Count: {sum(place in blocks for place in inside(low, high))}"
        if words[0] == "forceload":
            return "Marked 4 chunks" if words[1] == "add" else "Unmarked 4 chunks"
        if words[0] == "fill":
            low, high = corners(words[1:7])
            for place in inside(low, high):
                blocks.pop(place, None)
                if words[7] != "air":
                    blocks[place] = words[7]
            return "Successfully filled 1 block(s)"
        if words[0] == "clone":
            low, high = corners(words[3:9])
            to = corners(words[11:14])[0]
            source, target = self.blocks[words[2]], self.blocks[words[10]]
            for place in inside(low, high):
                there = tuple(to[i] + place[i] - low[i] for i in range(3))
                target.pop(there, None)
                if place in source:
                    target[there] = source[place]
            return "Successfully cloned 1 block(s)"
        return f"Unknown or incomplete command, see below for error{HERE}"


class Pipe(io.RawIOBase):
    """The client's end of the connection: packets go in through sendall and come out through makefile."""

    def __init__(self, server):
        self.server, self.waiting, self.gone = server, b"", False

    def makefile(self, mode):
        return self

    def packet(self, number, text, kind=0):
        data = text.encode()
        self.waiting += struct.pack("<iii", len(data) + 10, number, kind) + data + b"\0\0"

    def sendall(self, data):
        size, number, kind = struct.unpack("<iii", data[:12])
        assert size == len(data) - 4 and data.endswith(b"\0\0")
        text = data[12:-2].decode()
        if kind == 3:
            self.packet(number if text == self.server.password else -1, "", 2)
            return
        if self.gone:
            raise BrokenPipeError
        self.gone = bool(self.server.lost_at) and text.startswith(self.server.lost_at)
        if self.gone:
            return
        if self.server.fills_left is not None and " run fill " in text:
            self.server.fills_left -= 1
        if self.server.fills_left is not None and self.server.fills_left < 0:
            return
        answer = self.server.answer(text) if text else "Unknown or incomplete command" + HERE
        for start in range(0, max(1, len(answer)), 4096):
            self.packet(number, answer[start:start + 4096])

    def read(self, count):
        data, self.waiting = self.waiting[:count], self.waiting[count:]
        return data


@pytest.fixture
def server(monkeypatch, tmp_path):
    server = Server()
    server.settings = {"MINECRAFT_RCON": "localhost:25575", "MINECRAFT_RCON_PASSWORD": "fake-secret"}
    monkeypatch.setattr(socket, "create_connection", lambda address, timeout: Pipe(server))
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: server.settings.get(name))
    monkeypatch.setattr(environment, "global_config_dir", lambda: tmp_path / "co")
    monkeypatch.setattr(command.time, "sleep", lambda seconds: None)
    return server


@pytest.fixture
def house(tmp_path):
    file = tmp_path / "house.txt"
    file.write_text("# a hut\n0 0 0 4 3 4 stone_bricks\n1 1 1 3 2 3 air  # hollow\n\n2 1 0 oak_door[half=lower]\n", encoding="utf-8")
    return str(file)


def go(*args):
    result = runner.invoke(app, ["minecraft", *args])
    assert result.exception is None, result.exception
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["minecraft", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    assert "fake-secret" not in str(error)
    return str(error)


def test_status_reads_players_version_and_time_from_one_line_answers(server):
    server.answers = {
        "list": "There are 2 of a max of 20 players online: Ann, Bo",
        "version": "Server version info:id = 26.3name = 26.3data = 5023series = main",
        "time query daytime": "The time is 6500",
    }
    assert go("status") == {"players": ["Ann", "Bo"], "most": 20, "version": "26.3", "time_of_day": "12:30"}


def test_status_works_where_version_is_unknown_and_the_day_has_a_new_name(server):
    server.answers = {"list": "There are 0 of a max of 20 players online: ",
                      "time query minecraft:day": "Timeline minecraft:day is at 18000 tick(s)"}
    assert go("status") == {"players": [], "most": 20, "version": None, "time_of_day": "00:00"}


def test_a_long_answer_is_read_to_its_end(server):
    server.answers = {"help": "/word " * 2000}
    assert go("run", "help")["answer"] == ("/word " * 2000).strip()


def test_a_command_that_reads_runs_at_once_and_one_that_changes_waits(server):
    server.answers = {"seed": "Seed: [42]", "time set day": "Set the time to 1000"}
    assert go("run", "/seed") == {"command": "seed", "answer": "Seed: [42]"}
    assert "stop" in go("run", "time set day")["note"]
    assert "time set day" not in server.commands
    assert go("run", "time set day", "--yes")["answer"] == "Set the time to 1000"


def test_a_command_the_server_does_not_know_is_an_error(server):
    assert "did not understand" in failure("run", "dance", "--yes")
    assert "one line" in failure("run", "seed\nstop", "--yes")


def test_the_preview_shows_the_size_and_what_stands_there_and_builds_nothing(server, house):
    before = dict(server.blocks[WORLD])
    preview = go("build", house, "--at", "10,64,10")
    assert preview["body"]["size"] == [5, 4, 5]
    assert (preview["body"]["from"], preview["body"]["to"]) == ([10, 64, 10], [14, 67, 14])
    assert preview["body"]["blocks"] == {"stone_bricks": 100, "air": 18, "oak_door[half=lower]": 1}
    assert preview["body"]["standing_there_now"] == 49  # the grass under it, with one block more on every side
    assert server.blocks[WORLD] == before and not server.blocks[END]


def test_undo_brings_back_every_block_and_the_grass_that_died_under_the_floor(server, house):
    server.blocks[WORLD][(12, 65, 12)] = "chest"
    before = dict(server.blocks[WORLD])
    go("build", house, "--at", "10,64,10", "--yes")
    assert server.blocks[WORLD][(10, 64, 10)] == "stone_bricks"
    assert (12, 65, 12) not in server.blocks[WORLD]
    server.blocks[WORLD][(12, 63, 12)] = "dirt"
    assert go("undo")["body"]["low"] == [9, 63, 9]
    assert go("undo", "--yes")["to"] == [15, 68, 15]
    assert server.blocks[WORLD] == before
    assert "no build to undo" in failure("undo", "--yes")


def test_a_large_box_goes_to_the_server_in_small_parts(server, tmp_path):
    (tmp_path / "wall.txt").write_text("0 0 0 39 19 0 stone\n", encoding="utf-8")
    go("build", str(tmp_path / "wall.txt"), "--at", "-3,64,5", "--yes")
    fills = [line for line in server.commands if " run fill " in line]
    assert len(fills) == 6
    assert sum(block == "stone" for block in server.blocks[WORLD].values()) == 800


def test_copies_never_wake_the_blocks_they_move(server, house):
    go("build", house, "--at", "10,64,10", "--yes")
    go("undo", "--yes")
    clones = [line for line in server.commands if line.startswith("clone")]
    assert clones and all(line.endswith(" strict") for line in clones)


def test_a_server_too_old_to_copy_that_way_is_told_before_anything_is_built(server, house, monkeypatch):
    before = dict(server.blocks[WORLD])
    known = server.answer
    monkeypatch.setattr(server, "answer", lambda line: "Incorrect argument for command" + HERE if line.startswith("clone") else known(line))
    assert "1.21.5 or later" in failure("build", house, "--at", "10,64,10", "--yes")
    assert server.blocks[WORLD] == before
    assert "no build to undo" in failure("undo")


def test_an_unknown_block_stops_the_build_before_it_starts(server, tmp_path):
    (tmp_path / "typo.txt").write_text("0 0 0 stone\n0 1 0 oak_plankz\n", encoding="utf-8")
    assert "Unknown block type" in failure("build", str(tmp_path / "typo.txt"), "--at", "10,64,10", "--yes")
    assert not server.blocks[END] and (10, 64, 10) not in server.blocks[WORLD]


def test_a_place_nobody_is_near_names_the_command_that_loads_it(server, house):
    server.loaded = False
    assert 'co minecraft run "forceload add 9 9 15 15" --yes' in failure("build", house, "--at", "10,64,10")


def test_a_server_that_stops_halfway_leaves_a_build_that_undo_knows(server, house):
    before = dict(server.blocks[WORLD])
    server.fills_left = 1
    assert "To bring the place back: co minecraft undo --yes" in failure("build", house, "--at", "10,64,10", "--yes")
    assert server.blocks[WORLD] != before
    server.fills_left = None
    go("undo", "--yes")
    assert server.blocks[WORLD] == before


def test_a_server_that_dies_while_it_copies_is_named_and_nothing_was_built(server, house):
    before = dict(server.blocks[WORLD])
    server.lost_at = "clone"
    assert "closed the connection" in failure("build", house, "--at", "10,64,10", "--yes")
    assert server.blocks[WORLD] == before


def test_undo_changes_nothing_when_the_kept_blocks_are_gone(server, house):
    go("build", house, "--at", "10,64,10", "--yes")
    server.blocks[END].clear()
    built = dict(server.blocks[WORLD])
    assert "gone or changed" in failure("undo", "--yes")
    assert server.blocks[WORLD] == built


@pytest.mark.parametrize("line", ["0 0 stone", "0 0 0 1 1 stone", "0 0 0 stone; stop", "a b c stone", "0 0 0 stone{x:1}", "0 0 0 5"])
def test_a_line_that_is_not_a_block_is_named_before_the_server_is_asked(server, tmp_path, line):
    (tmp_path / "bad.txt").write_text(f"0 0 0 stone\n{line}\n", encoding="utf-8")
    assert "line 2" in failure("build", str(tmp_path / "bad.txt"), "--at", "0,64,0")
    assert not server.commands


@pytest.mark.parametrize("text, at, reason", [("# nothing\n", "0,64,0", "no blocks"), ("0 0 0 stone", "here", "--at"),
                                              ("0 0 0 200 0 0 stone", "0,64,0", "201x1x1")])
def test_an_empty_file_a_wrong_place_and_a_build_too_big_are_refused(server, tmp_path, text, at, reason):
    (tmp_path / "plan.txt").write_text(text, encoding="utf-8")
    assert reason in failure("build", str(tmp_path / "plan.txt"), "--at", at)


def test_connection_problems_say_what_to_check(server, monkeypatch):
    server.settings["MINECRAFT_RCON_PASSWORD"] = "wrong"
    assert "refused the RCON password" in failure("status")
    server.settings["MINECRAFT_RCON"] = "localhost"
    assert "address and a port" in failure("status")
    server.settings["MINECRAFT_RCON"] = "localhost:25575"

    def refuse(address, timeout):
        raise ConnectionRefusedError

    monkeypatch.setattr(socket, "create_connection", refuse)
    assert "enable-rcon=true" in failure("status")


@pytest.mark.parametrize("address, warned", [("203.0.113.9:25575", False), ("8.8.4.4:25575", True), ("mc.example.com:25575", True),
                                             ("192.168.1.20:25575", False), ("[::1]:25575", False)])
def test_a_server_outside_the_home_network_brings_a_warning(server, address, warned):
    server.settings["MINECRAFT_RCON"] = address
    server.answers = {"seed": "Seed: [42]"}
    result = runner.invoke(app, ["minecraft", "run", "seed"])
    assert ("not encrypted" in result.stderr) == warned
    assert re.search("42", result.stdout)
