"""A due job runs on the Host that `co ai` starts, and `co schedule` says how it went."""

import json
import socket
import time

import pytest

pytestmark = [pytest.mark.slow, pytest.mark.timeout(300)]


def test_a_due_job_runs_and_is_recorded(computer):
    me = computer("me", OPENONION_API_KEY="made-up")
    me.work = me.home   # where co ai keeps its agent, and its schedule
    (me.home / ".co" / "schedule.yaml").write_text(
        "- name: morning report\n  every: 1h\n  exec: co --version > ran.txt\n", encoding="utf-8")
    me.co("schedule", "check")

    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    with open(me.home / "host.log", "w+", encoding="utf-8") as log:
        serving = me.start("ai", "--port", port, "--no-launch", "--no-listen", stdout=log)
        entry, deadline = {}, time.monotonic() + 100   # the Host looks at its schedule every minute
        while entry.get("status") in (None, "running") and time.monotonic() < deadline and serving.poll() is None:
            time.sleep(1)
            entry = json.loads(me.co("schedule", "list", "--json"))["entries"][0]
        serving.kill()
        serving.wait()
        log.seek(0)
        assert entry.get("status") == "done", f"{entry}\n{log.read()}"
    assert (me.home / "ran.txt").read_text() == me.co("--version")
