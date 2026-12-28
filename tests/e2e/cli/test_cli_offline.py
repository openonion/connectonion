"""A command that cannot reach the server, or has no identity, says so in one line.

`co status`, `co sms inbox` and `co sms devices` printed the whole requests
traceback when the network was down; `co announce` printed the websocket's.
The connection is refused here by a local port nobody listens on.
"""

import json
import socket

import pytest

from connectonion import address
from connectonion.cli.main import cli
from connectonion.environment import global_config_dir


@pytest.fixture
def co(monkeypatch, capsys):
    with socket.socket() as closed:
        closed.bind(("127.0.0.1", 0))
        port = closed.getsockname()[1]
    monkeypatch.setenv("CONNECTONION_BACKEND_URL", f"http://127.0.0.1:{port}")
    monkeypatch.setenv("OPENONION_API_KEY", "test")

    def run(*args):
        monkeypatch.setattr("sys.argv", ["co", *args])
        with pytest.raises(SystemExit) as stopped:
            cli()
        output = capsys.readouterr()
        assert "Traceback" not in output.out + output.err
        return stopped.value.code, output

    return run


@pytest.fixture
def identity():
    address.save(address.generate(), global_config_dir())
    (global_config_dir() / "agent.json").write_text(json.dumps({"alias": "tester"}), encoding="utf-8")


@pytest.mark.parametrize("args", [["status"], ["sms", "inbox"], ["sms", "devices", "--json"], ["sms", "pair"]])
def test_offline_is_one_line_on_stderr(co, identity, args):
    code, output = co(*args)

    assert code == 1
    line, = output.err.splitlines()
    assert "No answer from 127.0.0.1" in line


def test_announce_offline_names_the_relay_and_what_to_do(co, identity):
    code, output = co("announce")

    assert code == 1
    said = " ".join(output.out.split())
    assert "Could not reach the relay at ws://127.0.0.1" in said and "run co announce again" in said
    assert "Announced." not in said


@pytest.mark.parametrize("args", [["receive"], ["sms", "pair"]])
def test_no_identity_names_co_init(co, args):
    code, output = co(*args)

    assert code == 1
    assert "Next: co init" in output.out + output.err


def test_announce_connection_errors_keep_relay_credentials_out_of_output(co, identity, monkeypatch):
    from connectonion.cli.commands import announce_commands

    async def offline(message, relay_url):
        raise OSError("offline")

    monkeypatch.setattr(announce_commands, "_send", offline)
    code, output = co("announce", "--relay", "wss://user:example-secret@relay.invalid/ws?token=example-token")
    assert code == 1
    text = output.out + output.err
    assert "relay.invalid" in text
    assert "example-secret" not in text and "example-token" not in text
