"""`co deploy --to` stops instead of starting a second copy of an agent (#1505).

Real case, 2026-09-12: /srv/meike-app ran as user meike with a customer's login in
it. A deploy of the same project created /srv/meike-reimbursement beside it, with a
new address and no login, and said it had succeeded.
"""
import json
import os
import re
import subprocess
import sys
from unittest.mock import patch

import pytest
import yaml
from typer.testing import CliRunner

from connectonion import address
from connectonion.cli.commands import deploy_to_server as dts
from connectonion.cli.commands import server_commands as sc

SKILLS = ["claims", "receipts", "submit"]
LIVE = {"port": 8000, "dir": "/srv/meike-app", "key": True, "unit": "meike-app", "name": "meike",
        "address": "0x" + "f4" * 32, "skills": SKILLS, "user": "co"}


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path / "global"))
    root = tmp_path / "project"
    for skill in SKILLS:
        folder = root / ".co" / "skills" / skill
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text(f"---\nname: {skill}\ndescription: {skill}\n---\nDo it.\n")
    (root / "agent.py").write_text("# agent")
    (root / ".co" / "host.yaml").write_text(yaml.safe_dump({"name": "meike-reimbursement"}))
    return root


def deploy(project, running, capsys, *, schema=0, user="co", **options):
    """Deploy with these agents running. Returns (reached the server's setup, output)."""
    with patch.object(dts, "load_server", return_value={"ssh": "co@203.0.113.10"}), \
         patch.object(dts.shutil, "which", return_value="/usr/bin/x"), \
         patch.object(sc, "_ssh_public_lines", return_value=[]), \
         patch.object(dts, "_deployer_address", return_value=None), \
         patch.object(dts, "derived_agent_identity", return_value={
             "address": "0x" + "56" * 32, "key_bytes": b"k" * 32}), \
         patch.object(dts, "_read_provision", return_value={"schema": schema}), \
         patch.object(dts, "_running_agents", return_value=running), \
         patch.object(dts, "_remote_user", return_value=user), \
         patch.object(dts, "_ensure_setup", return_value=False) as setup:
        assert dts.handle_deploy_to("prod", project, **options) is False
    return setup.called, re.sub(r"\s+", " ", capsys.readouterr().out)


def test_the_same_skills_under_another_folder_stop_the_deploy(project, capsys):
    reached, said = deploy(project, [LIVE], capsys)
    assert not reached
    assert "nothing was deployed" in said
    assert "/srv/meike-app" in said and LIVE["address"] in said and "the same 3 skills" in said
    assert "name: meike-app" in said and "co deploy --to prod --new" in said


@pytest.mark.parametrize("same", [{"name": "meike-reimbursement"}, {"address": "0x" + "56" * 32}])
def test_the_same_name_or_address_is_enough(project, capsys, same):
    assert not deploy(project, [{**LIVE, "skills": [], **same}], capsys)[0]


def test_the_projects_own_key_is_its_address_but_the_operators_is_not(project, tmp_path, capsys):
    keys = address.generate()
    address.save(keys, project / ".co")
    live = {**LIVE, "skills": [], "address": keys["address"]}
    assert not deploy(project, [live], capsys)[0]
    address.save(keys, tmp_path / "global")
    assert deploy(project, [live], capsys)[0]


@pytest.mark.parametrize("other", [
    {"skills": SKILLS[:2]}, {"skills": []}, {"skills": [*SKILLS, "more"]},
    {"dir": "/srv/meike-reimbursement"}])
def test_other_agents_and_its_own_folder_do_not_stop_it(project, capsys, other):
    assert deploy(project, [{**LIVE, **other}], capsys)[0]


def test_new_and_a_redeploy_do_not_even_look(project, capsys):
    assert deploy(project, [LIVE], capsys, new=True)[0]
    assert deploy(project, [LIVE], capsys, schema=dts.PROVISION_SCHEMA)[0]


def test_another_user_gets_the_command_to_connect_as_them(project, capsys):
    _, said = deploy(project, [{**LIVE, "user": "meike"}], capsys)
    assert "co server add prod-meike --ssh meike@203.0.113.10" in said
    assert "co deploy --to prod-meike" in said


@pytest.mark.parametrize("odd", [{"dir": "/"}, {"dir": "/home/m/bot"}, {"unit": "docker"}, {"key": False}])
def test_a_copy_co_cannot_update_is_not_promised_an_update(project, capsys, odd):
    _, said = deploy(project, [{**LIVE, **odd}], capsys)
    assert "cannot update that one in place" in said and "name: meike-app" not in said


def test_an_agent_taken_over_keeps_the_port_it_runs_on():
    with patch.object(dts, "_ssh", return_value=subprocess.CompletedProcess([], 1, "", "")), \
         patch.object(dts, "_running_agents", return_value=[{**LIVE, "port": 8003}]):
        assert dts._port_for("co@host", "meike-app", dts.DEFAULT_PORT) == 8003


def test_a_server_that_cannot_be_asked_does_not_stop_a_deploy():
    with patch.object(dts, "_ssh", return_value=subprocess.CompletedProcess([], 255, "", "no route")):
        assert dts._running_agents("co@host") == []


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc, as the server does")
def test_the_question_itself_runs_against_a_real_agent(tmp_path, monkeypatch):
    """The script that is sent, run here: only ss and sudo are stand-ins."""
    (tmp_path / "srv" / ".co" / "keys").mkdir(parents=True)
    (tmp_path / "srv" / ".co" / "keys" / "agent.key").write_text("x")
    info = {"name": "meike", "address": LIVE["address"], "skills": [{"name": "submit"}, {"name": "claims"}]}
    server = subprocess.Popen([sys.executable, "-c", f"""
import http.server
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = {json.dumps(json.dumps(info))}.encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a): pass
s = http.server.HTTPServer(("127.0.0.1", 0), H); print(s.server_address[1], flush=True); s.serve_forever()
"""], cwd=tmp_path / "srv", stdout=subprocess.PIPE, text=True)
    try:
        port = server.stdout.readline().strip()
        shims = tmp_path / "bin"
        shims.mkdir()
        (shims / "sudo").write_text('#!/bin/sh\nshift\nexec "$@"\n')
        (shims / "ss").write_text("#!/bin/sh\ncat <<'EOF'\n"
                                  "LISTEN 0 128 127.0.0.53%lo:53 0.0.0.0:* users:((\"systemd-resolve\",pid=1,fd=14))\n"
                                  f"LISTEN 0 2048 0.0.0.0:{port} 0.0.0.0:* users:((\"python\",pid={server.pid},fd=3))\nEOF\n")
        for shim in shims.iterdir():
            shim.chmod(0o755)

        def here(target, command, timeout=0):
            return subprocess.run(["sh", "-c", command], capture_output=True, text=True,
                                  env={**os.environ, "PATH": f"{shims}:{os.environ['PATH']}"})
        monkeypatch.setattr(dts, "_ssh", here)
        [found] = dts._running_agents("co@host")
    finally:
        server.kill()
        server.wait()
        server.stdout.close()
    assert found["port"] == int(port) and found["dir"] == str(tmp_path / "srv") and found["key"] is True
    assert found["address"] == LIVE["address"] and found["skills"] == ["claims", "submit"] and found["user"]


def test_new_needs_a_server():
    from connectonion.cli.main import app
    result = CliRunner().invoke(app, ["deploy", "--new"])
    assert result.exit_code == 2 and "--new only applies with --to" in result.output
