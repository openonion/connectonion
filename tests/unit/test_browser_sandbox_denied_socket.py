"""A sandbox that denies the daemon socket is named, not reported as "capacity" (#3790).

Inside Codex's workspace-write sandbox every `co browser` command answered
"browser daemon is at connection capacity — try again" while the daemon sat
idle. The connect had failed with EPERM; the client took that as "nobody
home", spawned a second daemon, waited 15 s and, seeing the live owner,
blamed capacity.
"""

import errno
import socket

import pytest

from connectonion.cli.browser_agent import client


class _DeniedSocket:
    def __init__(self, *args, **kwargs):
        pass

    def settimeout(self, value):
        pass

    def connect(self, path):
        raise PermissionError(errno.EPERM, "Operation not permitted")

    def close(self):
        pass


@pytest.fixture
def denied(monkeypatch, tmp_path):
    sock = tmp_path / "browser.sock"
    sock.write_text("")
    monkeypatch.setattr(client.socket, "socket", _DeniedSocket)
    monkeypatch.setattr(client, "_owner_pid", lambda path: 4242)
    return str(sock)


def test_a_denied_connect_to_a_live_daemon_says_so(denied, monkeypatch):
    spawned = []
    monkeypatch.setattr(client, "_spawn_daemon", lambda *a, **k: spawned.append(a))

    with pytest.raises(RuntimeError) as caught:
        client._connect_posix(denied)

    message = str(caught.value)
    assert "may not connect" in message and "sandbox" in message
    assert "capacity" not in message
    assert "pid 4242" in message
    assert spawned == []


def test_a_denied_connect_with_no_daemon_still_lets_one_start(denied, monkeypatch):
    monkeypatch.setattr(client, "_owner_pid", lambda path: None)

    assert client._connect_posix(denied) is None


def test_the_command_reports_the_denial_without_spawning(denied, monkeypatch):
    monkeypatch.setattr(client, "default_sock_path", lambda: denied)
    monkeypatch.setattr(
        client, "_spawn_daemon",
        lambda *a, **k: pytest.fail("a denied socket must not start a second daemon"),
    )

    code, message = client._request_with_identity("get_current_url", caller="t", account=None)

    assert code == 1
    assert "may not connect" in message and "capacity" not in message
