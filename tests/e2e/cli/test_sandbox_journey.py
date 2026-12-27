"""Run the CLI in separate processes against a loopback-only oo-api stand-in."""

import json
import os
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest


@pytest.fixture
def backend():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers.get("Authorization") != "Bearer offline-session":
                self.send_error(401)
                return
            if self.path != "/api/v1/sandboxes":
                self.send_error(404)
                return
            self.send_response(self.server.status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                b"[]" if self.server.status == 200 else b'{"detail":"Daytona sandboxes are not configured"}'
            )

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.status = 200
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


def test_preview_to_disabled_backend(backend, tmp_path):
    env = dict(
        os.environ,
        CONNECTONION_BACKEND_URL=f"http://127.0.0.1:{backend.server_port}",
        OPENONION_API_KEY="offline-session",
        NO_PROXY="127.0.0.1",
        PYTHONUTF8="1",
    )

    def co(*args):
        return subprocess.run(
            [sys.executable, "-m", "connectonion.cli.main", "sandbox", *args],
            cwd=tmp_path,
            env=env,
            encoding="utf-8",
            capture_output=True,
            timeout=30,
        )

    done = co("list", "--json")
    assert done.returncode == 0 and json.loads(done.stdout) == [], done.stderr
    backend.status = 503
    done = co("list")
    assert done.returncode == 1 and "Daytona" in done.stderr and "未配置" in done.stderr
    done = co("list", "--json")
    assert done.returncode == 1 and not done.stdout
    assert json.loads(done.stderr)["status"] == 503
