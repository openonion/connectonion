"""One host: `co host`, `python agent.py`, `co deploy` and `co ai` serve the same things (#2438, #2439).

Before 1.9.2b19, what a host served depended on the command that started it.
`co ai` answered REM requests and chat channels; `python agent.py`, and so
every `co deploy`, did neither, and `.co/host.yaml` had no way to ask for
them. And on a machine where co came from install.sh (every `co handoff`
mail installs it that way), the `python agent.py` that `co create` printed
failed at once, because the system python cannot import a uv tool's packages.
"""

import asyncio
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from typer.testing import CliRunner

from connectonion.cli.main import app


# ---- co host: agent.py with co's own interpreter ----
# Run as a real process: on POSIX `co host` becomes agent.py (exec), so
# invoking it inside pytest would replace pytest itself.

ROOT = Path(__file__).resolve().parents[2]


def _co_host(project, *args):
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    return subprocess.Popen([sys.executable, "-m", "connectonion.cli.main", "host", *args],
                            cwd=project, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)


def test_co_host_runs_agent_py_with_the_python_co_runs_on(tmp_path):
    seen = tmp_path / "seen.txt"
    (tmp_path / "agent.py").write_text(
        "import os, sys\n"
        f"open({str(seen)!r}, 'w').write(sys.executable + '|' + os.environ.get('AGENT_PORT', ''))\n")

    host = _co_host(tmp_path, "--port", "8123")
    output, _ = host.communicate(timeout=30)

    assert host.returncode == 0, output
    assert seen.read_text() == f"{sys.executable}|8123"


def test_co_host_without_an_agent_py_reports_the_host_instead(tmp_path):
    """#3170: a bare `co host` is the status of the Host `co init` started; before init it says so."""
    host = _co_host(tmp_path)
    output, _ = host.communicate(timeout=30)

    assert host.returncode == 0, output
    assert "co init" in output


def test_co_host_passes_on_how_agent_py_ended(tmp_path):
    (tmp_path / "agent.py").write_text("raise SystemExit(3)\n")

    host = _co_host(tmp_path)
    host.communicate(timeout=30)

    assert host.returncode == 3


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.mark.skipif(os.name == "nt", reason="POSIX stop signals")
@pytest.mark.parametrize("stop", ["SIGTERM", "SIGINT", "SIGHUP"])
def test_stopping_co_host_stops_agent_py(tmp_path, stop):
    """`kill <co host pid>` left agent.py serving as an orphan on its port,
    so the next `co host` failed with "Port 8000 is already in use"."""
    pid_file = tmp_path / "agent.pid"
    (tmp_path / "agent.py").write_text(
        "import os, time\n"
        f"open({str(pid_file)!r}, 'w').write(str(os.getpid()))\n"
        "time.sleep(60)\n")
    host = _co_host(tmp_path)
    deadline = time.monotonic() + 20
    while not pid_file.exists() or not pid_file.read_text():
        assert time.monotonic() < deadline, "agent.py never started"
        time.sleep(0.05)
    agent_pid = int(pid_file.read_text())

    host.send_signal(getattr(signal, stop))
    host.wait(timeout=10)  # not communicate(): an orphan would hold the pipe open
    host.stdout.close()
    time.sleep(0.5)
    orphaned = _alive(agent_pid)
    if orphaned:
        os.kill(agent_pid, signal.SIGKILL)

    assert not orphaned, f"agent.py (pid {agent_pid}) outlived co host (pid {host.pid})"


# ---- host() serves REM and answers channels, from host.yaml ----

@pytest.fixture
def project(tmp_path, monkeypatch):
    from connectonion import address
    co = tmp_path / ".co"
    co.mkdir()
    address.save(address.generate(), co)
    monkeypatch.chdir(tmp_path)
    return co


def _host(project, monkeypatch, yaml_text: str, **kwargs) -> dict:
    """Run host() up to the server and return what it built the app with."""
    from connectonion import Agent
    from connectonion.network.host import server
    (project / "host.yaml").write_text("name: t\nentrypoint: agent.py\nport: 8125\ntrust: careful\n" + yaml_text)
    built = {}
    real = server.asgi_create_app

    def capture(**app_kwargs):
        built.update(app_kwargs)
        return real(**app_kwargs)
    monkeypatch.setattr(server, "asgi_create_app", capture)
    monkeypatch.setattr(server.uvicorn, "run", lambda app, **kw: None)
    server.host(lambda: Agent("t", tools=[], model="co/gemini-2.5-flash", api_key="k"), relay_url=None, **kwargs)
    return built


def test_a_plain_host_serves_rem_by_default(project, monkeypatch):
    built = _host(project, monkeypatch, "")
    assert built["route_handlers"]["rem_root"] == (Path.home() / ".co" / "rem").resolve()


def test_host_yaml_can_turn_rem_off(project, monkeypatch):
    built = _host(project, monkeypatch, "rem: false\n")
    assert built["route_handlers"]["rem_root"] is None


def test_the_code_parameter_still_wins_for_rem(project, monkeypatch, tmp_path):
    built = _host(project, monkeypatch, "rem: false\n", rem_root=tmp_path / "elsewhere")
    assert built["route_handlers"]["rem_root"] == (tmp_path / "elsewhere").resolve()


@pytest.fixture
def consumers(monkeypatch):
    """The channels a host starts consumers for, without starting any."""
    from connectonion.inbox import consumer
    started = []
    monkeypatch.setattr(consumer, "serve_with_listener", lambda inbox, handler, **kw: started.append(inbox.provider))
    return started


def test_a_plain_host_answers_the_channels_in_host_yaml(project, monkeypatch, consumers):
    built = _host(project, monkeypatch, "listen:\n  telegram: {}\n")
    asyncio.run(built["on_startup"]())
    asyncio.run(built["on_shutdown"]())
    assert consumers == ["telegram"]


def test_channels_passed_in_code_replace_the_file(project, monkeypatch, consumers):
    built = _host(project, monkeypatch, "listen:\n  telegram: {}\n", listen=[])
    asyncio.run(built["on_startup"]())
    asyncio.run(built["on_shutdown"]())
    assert consumers == []


def test_co_ai_answers_each_channel_once_through_the_host(monkeypatch):
    """co ai started its own listener thread and passed ~/.co to host(), whose inbox lifespan
    read the same host.yaml: two consumers per channel, with two different session rules."""
    import threading
    from connectonion.cli.commands import ai_commands
    from connectonion.cli.co_ai import main as co_ai_main
    from connectonion.inbox.settings import Channel
    hosted = {}
    monkeypatch.setattr(ai_commands, "_channels", lambda override: [Channel("telegram")])
    monkeypatch.setattr(co_ai_main, "host", lambda *a, **kw: hosted.update(kw))
    monkeypatch.setenv("OPENONION_API_KEY", "k")
    before = {t.name for t in threading.enumerate()}

    result = CliRunner().invoke(app, ["ai", "--no-launch", "--port", "8126"])
    assert result.exit_code == 0, result.output

    assert [c.provider for c in hosted["listen"]] == ["telegram"]
    assert {t.name for t in threading.enumerate()} - before == set()


@pytest.mark.parametrize('owns_handoff_config', [False, True])
def test_host_only_answers_handoffs_from_its_configuration(project, monkeypatch, owns_handoff_config):
    """Keep #2453's sender watcher without giving a project the operator's queue (#2646)."""
    from connectonion.handoff import watch
    configured = project if owns_handoff_config else project.parent / 'operator-config'
    configured.mkdir(exist_ok=True)
    monkeypatch.setenv('AGENT_CONFIG_PATH', str(configured))
    started, stopped = [], []

    class Stop:
        def set(self):
            stopped.append(True)
    monkeypatch.setattr(watch, "start", lambda *a, **kw: started.append(True) or Stop())
    built = _host(project, monkeypatch, "")
    asyncio.run(built["on_startup"]())
    asyncio.run(built["on_shutdown"]())
    expected = [True] if owns_handoff_config else []
    assert started == expected and stopped == expected


def test_co_ai_does_not_start_a_second_handoff_watcher(monkeypatch):
    from connectonion.cli.commands import ai_commands
    from connectonion.cli.co_ai import main as co_ai_main
    from connectonion.handoff import watch
    started = []
    monkeypatch.setattr(watch, "start", lambda *a, **kw: started.append(True))
    monkeypatch.setattr(ai_commands, "_channels", lambda override: [])
    hosted = {}
    monkeypatch.setattr(co_ai_main, "host", lambda *a, **kw: hosted.update(kw))
    monkeypatch.setenv("OPENONION_API_KEY", "k")
    assert CliRunner().invoke(app, ["ai", "--no-launch", "--port", "8127"]).exit_code == 0
    asyncio.run(hosted["on_agent_startup"]())
    asyncio.run(hosted["on_agent_shutdown"]())
    assert started == []


@pytest.mark.parametrize("own_key", [False, True])
def test_the_link_rem_open_prints_is_accepted_by_a_host_in_its_own_folder(tmp_path, monkeypatch, own_key):
    """The Host co init leaves running has its own .co and speaks with the key in ~/.co. It kept a second
    reader token there, so the notebook always answered "session ended" (#4788). A project with its own key
    keeps its own token."""
    from connectonion import address
    from connectonion.rem.live_host import reader_token
    machine, project = tmp_path / "global", tmp_path / "runtime" / ".co"
    project.mkdir(parents=True)
    machine.mkdir()
    address.save(address.generate(), machine)
    if own_key:
        address.save(address.generate(), project)
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(machine))
    monkeypatch.chdir(project.parent)
    routes = _host(project, monkeypatch, "")["route_handlers"]
    speaks_with = project if own_key else machine
    assert routes["identity"]["address"] == address.load(speaks_with)["address"]
    assert reader_token(routes["identity_dir"]) == reader_token(speaks_with)
    assert (project / "rem-reader-token").exists() is own_key
