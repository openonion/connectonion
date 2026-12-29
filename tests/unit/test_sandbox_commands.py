"""No provider or account needed. Exercise the public Typer tree and HTTP boundary."""

import json
import sys

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands import project_cmd_lib
from connectonion.cli.main import app

BASE = "https://mock.invalid/api/v1/sandboxes"
BOX = {"id": "box", "state": "started", "task_id": "test"}
PATH = "报告 #1+&.bin"


def invoke(*args):
    return CliRunner().invoke(app, ["sandbox", *args], catch_exceptions=False)


@pytest.fixture
def calls(monkeypatch):
    calls = []
    monkeypatch.setenv("CONNECTONION_BACKEND_URL", "https://mock.invalid/")
    monkeypatch.setattr(project_cmd_lib, "load_api_key", lambda: "mock-session")

    def send(request, **kwargs):
        calls.append(request)
        assert request.headers["Authorization"] == "Bearer mock-session"
        assert not kwargs.get("follow_redirects")
        path = request.url.path.split("/sandboxes")[1]
        if path == "/box/exec":
            return httpx.Response(200, json={"exit_code": 7, "output": "失败\n"})
        if path == "/box/entries":
            return httpx.Response(200, json=[{"name": PATH, "size": 2, "is_dir": False}])
        if path == "/box/files" and request.method == "GET":
            return httpx.Response(200, content=b"\x00\xff")
        if request.method == "GET":
            return httpx.Response(200, json=BOX if path else [BOX])
        if not path:
            return httpx.Response(201, json=BOX)
        return httpx.Response(204)

    monkeypatch.setattr(httpx.Client, "send", lambda self, request, **kw: send(request, **kw))
    return calls


@pytest.mark.parametrize(
    "args,method,path,result",
    [
        (["create", "--task-id", "test", "--yes"], "POST", "", BOX),
        (["list"], "GET", "", [BOX]),
        (["status", "box"], "GET", "/box", BOX),
        (["stop", "box", "--yes"], "POST", "/box/stop", {"id": "box", "stopped": True}),
        (["delete", "box", "--yes"], "DELETE", "/box", {"id": "box", "deleted": True}),
    ],
)
def test_lifecycle(calls, args, method, path, result):
    done = invoke(*args, "--json")
    assert done.exit_code == 0 and json.loads(done.stdout) == result
    (request,) = calls
    assert request.method == method and str(request.url) == BASE + path
    if not path and method == "POST":
        assert json.loads(request.content) == {"task_id": "test"}


@pytest.mark.parametrize(
    "args",
    [
        ["create"],
        ["stop", "box"],
        ["delete", "box"],
        ["exec", "box", "echo test"],
        ["upload", "box", "missing", PATH],
        ["download", "box", PATH, "out.bin"],
    ],
)
def test_preview_never_contacts_backend_or_reads_file(calls, args):
    done = invoke(*args, "--json")
    assert done.exit_code == 0 and "preview" in json.loads(done.stdout)
    assert "--yes" in done.stdout and not calls


def test_exec_preserves_shell_text_exit_and_output(calls):
    command = "printf '%s' '$HOME' | cat"
    done = invoke("exec", "box", "--timeout", "600", "--yes", command, "--json")
    assert done.exit_code == 7
    assert json.loads(done.stdout) == {"exit_code": 7, "output": "失败\n"}
    (request,) = calls
    assert request.method == "POST" and str(request.url) == BASE + "/box/exec"
    assert json.loads(request.content) == {"command": command, "timeout": 600}
    assert request.extensions["timeout"]["read"] > 600
    assert invoke("exec", "box", command, "--yes").stdout == "失败\n"


def test_binary_round_trip(calls, tmp_path):
    src, dst = tmp_path / "in", tmp_path / "out"
    src.write_bytes(b"\x00\xff")
    assert invoke("upload", "box", str(src), PATH, "--yes").exit_code == 0
    assert invoke("download", "box", PATH, str(dst), "--yes").exit_code == 0
    assert dst.read_bytes() == src.read_bytes() == calls[0].content
    assert [r.method for r in calls] == ["PUT", "GET"]
    for request in calls:
        assert request.url.path.endswith("/box/files") and request.url.params["path"] == PATH
    dst.write_bytes(b"keep")
    assert invoke("download", "box", PATH, str(dst), "--yes").exit_code != 0
    assert dst.read_bytes() == b"keep" and len(calls) == 2


def test_entries(calls):
    done = invoke("entries", "box", PATH, "--json")
    assert json.loads(done.stdout)[0]["name"] == PATH
    assert calls[0].url.params["path"] == PATH
    assert PATH in invoke("entries", "box").stdout
    assert calls[1].url.params["path"] == "."


@pytest.mark.parametrize(
    "args",
    [
        ["status", "../auth"],
        ["status", "a?b"],
        ["create", "--task-id", "a b", "--yes"],
        ["exec", "box", "pwd", "--timeout", "601", "--yes"],
        ["entries", "box", ""],
    ],
)
def test_invalid_input(calls, args):
    assert invoke(*args).exit_code != 0 and not calls


def test_big_upload(calls, tmp_path):
    path = tmp_path / "big"
    path.write_bytes(bytes(10 * 1024 * 1024 + 1))
    done = invoke("upload", "box", str(path), "x", "--yes")
    assert done.exit_code != 0 and "10 MiB" in done.stderr and not calls


def test_no_login(calls, monkeypatch):
    monkeypatch.setattr(project_cmd_lib, "load_api_key", lambda: None)
    done = invoke("list")
    assert done.exit_code != 0 and "co auth" in done.stderr and "登录" in done.stderr and not calls


@pytest.mark.parametrize(
    "code,hint",
    [
        (401, "登录"),
        (403, "权限"),
        (404, "找不到"),
        (413, "10 MiB"),
        (422, "参数"),
        (429, "配额"),
        (502, "上游"),
        (503, "Daytona"),
        (504, "超时"),
    ],
)
def test_errors(calls, monkeypatch, code, hint):
    monkeypatch.setattr(httpx.Client, "send", lambda *a, **kw: httpx.Response(code, text="mock-session"))
    done = invoke("list", "--json")
    assert done.exit_code == 1 and not done.stdout
    error = json.loads(done.stderr)
    assert error["status"] == code and hint in error["error"]
    assert "mock-session" not in done.stderr


def test_unreachable(calls, monkeypatch):
    def fail(*args, **kwargs):
        raise httpx.ConnectError("mock-session")

    monkeypatch.setattr(httpx.Client, "send", fail)
    done = invoke("list")
    assert done.exit_code == 1 and "连接" in done.stderr and "mock-session" not in done.stderr


@pytest.mark.parametrize("token", ["测试", "invalid token", "mock\nvalue"])
def test_invalid_token(calls, monkeypatch, token):
    monkeypatch.setattr(project_cmd_lib, "load_api_key", lambda: token)
    done = invoke("list", "--json")
    assert done.exit_code == 1 and "co auth" in json.loads(done.stderr)["error"]
    assert token not in done.stderr and not calls


def test_files_is_also_a_valid_id(calls):
    done = invoke("status", "files", "--json")
    assert json.loads(done.stdout) == BOX


@pytest.mark.parametrize("args", [["list"], ["status", "box"], ["entries", "box"], ["exec", "box", "pwd", "--yes"]])
def test_malformed_success(monkeypatch, calls, args):
    monkeypatch.setattr(httpx.Client, "send", lambda *a, **kw: httpx.Response(200, json={"private": "mock-session"}))
    done = invoke(*args, "--json")
    assert done.exit_code == 1 and "异常" in json.loads(done.stderr)["error"]
    assert "mock-session" not in done.stderr + done.stdout


def test_contention(monkeypatch, calls):
    monkeypatch.setattr(
        httpx.Client,
        "send",
        lambda *a, **kw: httpx.Response(429, json={"detail": "Sandbox creation already in progress"}),
    )
    done = invoke("create", "--yes")
    assert done.exit_code == 1 and "正在创建" in done.stderr and "配额" not in done.stderr


@pytest.mark.parametrize("json_mode", [True, False])
def test_preview_denial(calls, monkeypatch, json_mode):
    address = "0x" + "ab" * 32
    detail = f"Identity {address} is not on the sandbox preview allowlist. Contact the OpenOnion operator."
    response = httpx.Response(403, json={"detail": detail, "other": "mock-session"})
    monkeypatch.setattr(httpx.Client, "send", lambda *a, **kw: response)
    done = invoke("create", "--yes", *(["--json"] if json_mode else []))
    assert done.exit_code == 1 and detail in done.stderr and "mock-session" not in done.stderr
    assert "co auth status" in done.stderr


def test_network_denial(calls, monkeypatch):
    response = httpx.Response(403, json={"detail": "Sandbox network not enabled"})
    monkeypatch.setattr(httpx.Client, "send", lambda *a, **kw: response)
    done = invoke("create", "--allow-network", "--yes", "--json")
    assert done.exit_code == 1 and "Omit --allow-network" in done.stderr and "preview" not in done.stderr.lower()


def test_video_timeout_error_requires_exact_detail(calls, monkeypatch):
    message = "Timeout above 120 seconds requires video-render"
    for detail, expected in [(message, message), ([{"input": message}], "Check the request parameters")]:
        response = httpx.Response(422, json={"detail": detail})
        monkeypatch.setattr(httpx.Client, "send", lambda *a, **kw: response)
        done = invoke("exec", "box", "--timeout", "600", "--yes", "node capture.cjs")
        assert done.exit_code == 1 and expected in done.stderr


@pytest.mark.parametrize(
    "tier,reason,expect", [("T0", "access", "$100"), ("T1", "network", "--allow-network"), ("T2", "timeout", "T3")]
)
def test_tier_denial(calls, monkeypatch, tier, reason, expect):
    response = httpx.Response(403, json={"detail": {"tier": tier, "reason": reason, "message": "never-print-this"}})
    monkeypatch.setattr(httpx.Client, "send", lambda *a, **kw: response)
    done = invoke("create", "--yes", "--json")
    assert (
        done.exit_code == 1 and tier in done.stderr and expect in done.stderr and "never-print-this" not in done.stderr
    )


@pytest.mark.skipif(sys.platform != "linux", reason="Emulates the remote GNU/Linux split and cat commands locally")
def test_chunks(calls, monkeypatch, tmp_path):
    import subprocess
    from pathlib import Path

    src = tmp_path / "src"
    dst = tmp_path / "dst"
    remote = tmp_path / "file ' & ;.bin"
    src.write_bytes(b"x" * (8 * 1024 * 1024) + b"end")
    sizes = []

    def send(self, req, **kwargs):
        if req.url.path.endswith("/exec"):
            result = subprocess.run(json.loads(req.content)["command"], shell=True, capture_output=True)
            return httpx.Response(200, json={"exit_code": result.returncode, "output": ""})
        path = Path(req.url.params["path"])
        if req.url.path.endswith("/entries"):
            return httpx.Response(
                200,
                json=[dict(name=x.name, is_dir=False, size=x.stat().st_size) for x in reversed(list(path.iterdir()))],
            )
        if req.method == "PUT":
            sizes.append(len(req.content))
            path.write_bytes(req.content)
            return httpx.Response(204)
        return httpx.Response(200, content=path.read_bytes())

    monkeypatch.setattr(httpx.Client, "send", send)
    assert invoke("upload", "box", str(src), str(remote), "--chunked", "--yes").exit_code == 0
    assert sizes == [8388608, 3]
    assert invoke("download", "box", str(remote), str(dst), "--chunked", "--yes").exit_code == 0
    assert src.read_bytes() == dst.read_bytes() == remote.read_bytes()


def test_failed_part_removes_incomplete_download(calls, monkeypatch, tmp_path):
    commands = []

    def send(self, req, **kwargs):
        if req.url.path.endswith("/exec"):
            commands.append(json.loads(req.content)["command"])
            return httpx.Response(200, json={"exit_code": 0, "output": ""})
        if req.url.path.endswith("/entries"):
            return httpx.Response(200, json=[dict(name="p00000000", is_dir=False, size=3)])
        return httpx.Response(200, content=b"x")

    monkeypatch.setattr(httpx.Client, "send", send)
    dest = tmp_path / "incomplete"
    assert invoke("download", "box", "movie", str(dest), "--chunked", "--yes").exit_code == 1
    assert not dest.exists() and commands[-1].startswith("rm -rf -- /tmp/co-parts-")
