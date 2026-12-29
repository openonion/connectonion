"""Use oo-api's private CPU sandboxes with the selected ConnectOnion account."""

import hashlib
import json
import re
import shlex
import sys
import uuid
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
from typing import NoReturn

import httpx
import typer
from pydantic import TypeAdapter, ValidationError
from typing_extensions import TypedDict

from ....backend import backend_url
from ...typer_groups import _OneSuggestion
from ..command_tips import selected_tip
from .api import CONTACT, ISSUES, emit, mutation

sandbox_app = typer.Typer(
    cls=_OneSuggestion,
    no_args_is_help=True,
    short_help="Experimental: run commands and transfer files in private agent sandboxes.",
    help=(
        "Experimental: private Daytona sandboxes through OpenOnion. Setup: co auth. "
        "Read-only by default. Changes require --yes, including local downloads. "
        "Offline by default. Save results before stopping. "
        f"Problems? Write to {CONTACT} or open {ISSUES}."
    ),
    epilog="Example: co sandbox list",
)

MAX_BYTES = 10 * 1024 * 1024
JSON = typer.Option(False, "--json", help="Print machine-readable JSON.")
YES = typer.Option(False, "--yes", help="Apply the change. Without this flag, preview only.")
ID = typer.Argument(..., help="Sandbox ID from co sandbox list.")
REMOTE = typer.Argument(..., help="Path inside the sandbox.")

AUTH = "Sign in with co auth. 请运行 co auth 登录或重新认证。"
TIMEOUT = "Timed out. Check state before retrying. 请求超时，请先检查状态。"
ERRORS = {
    401: AUTH,
    403: "Sandbox access denied. 当前账号没有操作权限。",
    404: "Sandbox, path or API not found. 找不到沙箱、路径或接口，请检查账号和服务版本。",
    413: "File exceeds 10 MiB or setup exceeds 512 KiB. 文件或初始化参数过大。",
    422: "Check the request parameters. 请检查请求参数。",
    429: "Quota reached. Delete an unused sandbox first. 沙箱配额已满，请先删除不用的沙箱。",
    502: "Upstream sandbox operation failed. 沙箱上游服务操作失败，请检查沙箱状态和文件路径。",
    503: "Daytona is not configured or unavailable on the backend. 后端未配置 Daytona 或服务不可用，请联系管理员。",
    504: TIMEOUT,
}
INVALID = "Unexpected sandbox response. 沙箱服务返回异常，请检查后端版本。"


def fail(message: str, as_json: bool, status: int | None = None) -> NoReturn:
    tip = "co auth" if message == AUTH else "co sandbox list"
    if status == 403 and "preview" in message:
        tip = "co auth status"
    error = {"error": message, "status": status, "next": selected_tip(tip)}
    text = json.dumps(error, ensure_ascii=False) if as_json else f"{message}\nNext: {error['next']}"
    typer.echo(text, err=True)
    raise typer.Exit(1)


def check_id(value: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", value):
        raise typer.BadParameter("Invalid sandbox ID. 沙箱 ID 无效。")
    return value


def check_path(value: str) -> str:
    if not 1 <= len(value) <= 1024 or "\x00" in value:
        raise typer.BadParameter("Invalid remote path. 远程路径无效。")
    return value


class Box(TypedDict):
    id: str
    state: str | None
    task_id: str | None


class Entry(TypedDict):
    name: str
    is_dir: bool
    size: int


class Result(TypedDict):
    output: str
    exit_code: int


def policy_detail(response: httpx.Response) -> str | None:
    try:
        body = response.json()
    except ValueError:
        return None
    detail = body.get("detail") if isinstance(body, dict) else None
    return detail if isinstance(detail, str) else None


def denial_message(response: httpx.Response) -> str:
    # Only display known policy messages. Arbitrary upstream text can contain credentials.
    try:
        payload = response.json()
    except ValueError:
        payload = None
    meta = payload.get("detail") if isinstance(payload, dict) else None
    if isinstance(meta, dict) and meta.get("tier") in ("T0", "T1", "T2", "T3"):
        tier = meta["tier"]
        prefix = f"Current sandbox tier / 当前沙箱级别 {tier}. "
        if tier == "T0":
            return (
                prefix
                + "Top up a cumulative $100 via Stripe for T1 or ask an admin. 累计充值满 100 美元自动开通 T1，或联系管理员授权。"
            )
        if meta.get("reason") == "network":
            return prefix + "Omit --allow-network or contact an operator. 联网需单独配置域名，升级级别不会开放网络。"
        if meta.get("reason") == "reserved":
            return prefix + "Use a workspace path. 升级无法访问保留路径。"
        extra = (
            "T3 is the highest tier. 已是最高级别。"
            if tier == "T3"
            else "Ask an administrator for T2 or T3. 联系管理员升级至 T2 或 T3。"
        )
        if meta.get("reason") == "timeout":
            return prefix + "Use video-render for 600s. 视频渲染可用 600 秒。" + extra
        return prefix + "Recreate at your current tier. 按当前级别重建沙箱。" + extra
    detail = policy_detail(response)
    if detail == "Sandbox network not enabled":
        return "Sandbox network not enabled. Omit --allow-network for offline jobs. 沙箱联网未启用。"
    if detail == "Sandbox preview requires access":
        return "Sandbox preview access required. Contact the OpenOnion operator. 请联系管理员。"
    if detail and re.fullmatch(
        r"Identity 0x[0-9a-fA-F]{64} is not on the sandbox preview allowlist\. Contact the OpenOnion operator\.",
        detail,
    ):
        return detail + " 请联系管理员开通沙箱预览权限。"
    return ERRORS[403]


def request(method: str, path: str, as_json: bool, *, response_type=Box, expected=200, timeout=90, **kwargs):
    from ..project_cmd_lib import load_api_key

    # Account mismatch recovery may print progress. Keep stdout for the command.
    with redirect_stdout(sys.stderr):
        token = load_api_key()
    if not token or not re.fullmatch(r"[!-~]+", token):
        fail(AUTH, as_json)
    try:
        response = httpx.request(
            method,
            backend_url() + "/api/v1/sandboxes" + path,
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
            follow_redirects=False,
            **kwargs,
        )
    except httpx.TimeoutException:
        fail(TIMEOUT, as_json)
    except (httpx.HTTPError, httpx.InvalidURL):
        fail("Cannot reach OpenOnion. 无法连接后端，请检查网络和服务地址。", as_json)

    status = response.status_code
    if status != expected:
        message = ERRORS.get(status, f"Unexpected HTTP {status}. 后端响应异常。")
        if status == 403:
            message = denial_message(response)
        if status == 422 and policy_detail(response) == "Timeout above 120 seconds requires video-render":
            message = "Timeout above 120 seconds requires video-render. 仅视频模板支持长时间运行。"
        if status == 429 and b"creation already in progress" in response.content:
            message = "Creation in progress. Wait and list before retrying. 正在创建，请稍后查看列表。"
        if status == 503 and b"Video snapshot" in response.content:
            message = "Video snapshot unavailable. 请联系管理员配置视频快照。"
        if status == 502 and b"nitialization failed" in response.content:
            message = "Initialization failed. Check the list before retrying. 初始化失败，请检查列表并清理残留沙箱。"
        fail(message, as_json, status)
    if expected == 204:
        return None
    if response_type is bytes:
        if len(response.content) > MAX_BYTES:
            fail(ERRORS[413], as_json)
        return response.content
    try:
        return TypeAdapter(response_type).validate_json(response.content, strict=True)
    except ValidationError:
        fail(INVALID, as_json)


def report(as_json: bool, data: dict, message: str):
    if as_json:
        emit(data)
    else:
        typer.echo(message)


def show_boxes(boxes, as_json):
    if as_json:
        emit(boxes)
        return
    if not boxes:
        typer.echo("No sandboxes.")
    for box in boxes if isinstance(boxes, list) else [boxes]:
        typer.echo(f"{box['id']}\t{box['state'] or '-'}\t{box['task_id'] or '-'}")


@sandbox_app.command("create", epilog="Example: co sandbox create --template python --env MODE=demo --yes")
def create(
    task_id: str | None = typer.Option(None, "--task-id", help="Optional public task label."),
    template: str = typer.Option(
        "default", "--template", help="default, python, node, video-render or a trusted JSON file."
    ),
    init_script: str | None = typer.Option(
        None, "--init-script", help="Shell file or command. Use file: or cmd: to disambiguate."
    ),
    env: list[str] = typer.Option([], "--env", help="Non-sensitive NAME=value. Repeatable. Never put secrets in argv."),
    env_file: str | None = typer.Option(
        None, "--env-file", help="Dedicated sandbox dotenv. All remaining values are private."
    ),
    secret: list[str] = typer.Option([], "--secret", help="NAME only. Prompt without echo. Repeatable."),
    copy_env: list[str] = typer.Option([], "--copy-env", help="Copy one named local setting privately. Repeatable."),
    secret_file: list[str] = typer.Option(
        [], "--secret-file", help="NAME=path. Set NAME to the uploaded credential path."
    ),
    allow_network: bool = typer.Option(False, "--allow-network", help="Request only operator-approved domains."),
    yes: bool = YES,
    as_json: bool = JSON,
):
    """Creates a private sandbox using organization credits. Secret inputs silence command output. Preview without --yes."""
    from .sandbox_setup import PRESETS, SetupError, build_setup

    if task_id is not None and not re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", task_id):
        raise typer.BadParameter("Use 1–128 letters, digits, dots, underscores or hyphens for --task-id.")
    preview = {
        "template": template if template in PRESETS else "local JSON",
        "allow_network": allow_network,
        "init_script": init_script is not None,
        "private_inputs": bool(secret or copy_env or secret_file or env_file),
    }
    if not mutation(
        yes, "Create sandbox", preview, note="Uses organization credits. Review scripts before sharing credentials."
    ):
        return
    if env or env_file or secret or copy_env or secret_file or init_script or template not in PRESETS:
        if not backend_url().lower().startswith("https://"):
            fail("Setup requires HTTPS. 初始化数据只能通过 HTTPS 传输。", as_json)
    try:
        body = build_setup(template, init_script, env, env_file, secret, copy_env, secret_file, allow_network)
    except SetupError as exc:
        fail(str(exc), as_json)
    except (OSError, ValueError, RuntimeError, EOFError, Warning):
        fail("Cannot read setup inputs safely. 请检查模板、文件和密钥来源。", as_json)
    if task_id:
        body["task_id"] = task_id
    if len(json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()) > 524288:
        fail(ERRORS[413], as_json)
    timeout = 180 + 120 * len(body.get("init_scripts", []))
    show_boxes(request("POST", "", as_json, expected=201, json=body, timeout=timeout), as_json)


@sandbox_app.command("list", epilog="Example: co sandbox list --json")
def list_boxes(as_json: bool = JSON):
    """List your sandboxes, including stopped ones. Read-only."""
    show_boxes(request("GET", "", as_json, response_type=list[Box]), as_json)


@sandbox_app.command("status", epilog="Example: co sandbox status box-1")
def status(box: str = ID, as_json: bool = JSON):
    """Show ID, state and task label. Read-only."""
    show_boxes(request("GET", "/" + check_id(box), as_json), as_json)


@sandbox_app.command("exec", epilog="Example: co sandbox exec box-1 'echo hello' --yes")
def execute(
    box: str = ID,
    command: str = typer.Argument(..., help="One quoted shell command."),
    timeout: int = typer.Option(
        30,
        "--timeout",
        min=1,
        max=600,
        help="Seconds. T1/T2/T3 allow 120/300/600. Video-render allows 600 on all tiers.",
    ),
    yes: bool = YES,
    as_json: bool = JSON,
):
    """Runs a shell command remotely with --yes. Returns its exit code."""
    body = {"command": command, "timeout": timeout}
    if not 1 <= len(command) <= 65536:
        raise typer.BadParameter("Command must contain 1–65536 characters.")
    if not mutation(yes, "Run command", {"timeout": timeout}, {"id": check_id(box)}):
        return
    result = request("POST", f"/{box}/exec", as_json, response_type=Result, json=body, timeout=timeout + 30)
    if as_json:
        emit(result)
    else:
        typer.echo(result["output"], nl=False)
    code = result["exit_code"]
    if code:
        raise typer.Exit(code if 1 <= code <= 255 else 1)


@sandbox_app.command("entries", epilog="Example: co sandbox entries box-1 .")
def entries(box: str = ID, path: str = typer.Argument(".", help="Remote directory."), as_json: bool = JSON):
    """List one directory level with file sizes in bytes. Read-only."""
    files = request(
        "GET", f"/{check_id(box)}/entries", as_json, response_type=list[Entry], params={"path": check_path(path)}
    )
    if as_json:
        emit(files)
    else:
        for item in files:
            typer.echo(f"{item['size']}\t{item['name']}{'/' if item['is_dir'] else ''}")


PART_SIZE = 8 * 1024 * 1024
CHUNKED = typer.Option(False, "--chunked", help="Use 8 MiB parts and temporary sandbox disk. Requires split and cat.")


@contextmanager
def parts(box, remote, as_json):
    """Only interpolate a generated directory and quoted file operands into shell commands."""
    if ".oo-runtime" in Path(remote).parts:
        fail("Reserved runtime path. 请使用工作目录。", as_json)
    directory = "/tmp/co-parts-" + uuid.uuid4().hex

    def run(command):
        result = request(
            "POST",
            f"/{box}/exec",
            as_json,
            response_type=Result,
            json={"command": command, "timeout": 120},
            timeout=150,
        )
        if result["exit_code"]:
            fail("File assembly failed. 请检查路径、磁盘空间和 split 工具。", as_json)

    run(f"mkdir -m 700 {directory}")
    try:
        yield directory, run
    finally:
        run(f"rm -rf -- {directory}")


def upload_parts(box, local, remote, as_json):
    with parts(box, remote, as_json) as (directory, run), local.open("rb") as source:
        checksum = hashlib.sha256()
        total = 0
        index = 0
        while True:
            data = source.read(PART_SIZE)
            if not data and index:
                break
            request(
                "PUT",
                f"/{box}/files",
                as_json,
                expected=204,
                params={"path": f"{directory}/p{index:08d}"},
                content=data,
            )
            checksum.update(data)
            total += len(data)
            index += 1
        run(
            f"LC_ALL=C; export LC_ALL; cat {directory}/p* > {directory}/assembled && "
            f"echo '{checksum.hexdigest()}  {directory}/assembled' | sha256sum -c - && "
            f"mv -fT -- {directory}/assembled {shlex.quote(remote)}"
        )
        return total


def download_parts(box, remote, local, as_json):
    with parts(box, remote, as_json) as (directory, run):
        checksum = hashlib.sha256()
        run(
            f"test -f {shlex.quote(remote)} && split -d -a 8 -b {PART_SIZE} - {directory}/p < {shlex.quote(remote)} && touch {directory}/p00000000"
        )
        entries = request("GET", f"/{box}/entries", as_json, response_type=list[Entry], params={"path": directory})
        entries.sort(key=lambda x: x["name"])
        if not entries:
            fail(INVALID, as_json)
        total = 0
        with local.open("xb") as dest:
            try:
                for i, item in enumerate(entries):
                    name = f"p{i:08d}"
                    if item["name"] != name or item["is_dir"] or not 0 <= item["size"] <= PART_SIZE:
                        fail(INVALID, as_json)
                    data = request(
                        "GET", f"/{box}/files", as_json, response_type=bytes, params={"path": directory + "/" + name}
                    )
                    if len(data) != item["size"]:
                        fail(INVALID, as_json)
                    checksum.update(data)
                    dest.write(data)
                    total += len(data)
                run(f'test "$(sha256sum < {shlex.quote(remote)} | cut -d " " -f1)" = {checksum.hexdigest()}')
                dest.flush()
            except BaseException:
                dest.close()
                local.unlink(missing_ok=True)
                raise
        return total


@sandbox_app.command("upload", epilog="Example: co sandbox upload box-1 input.txt input.txt --yes")
def upload(
    box: str = ID,
    local: Path = typer.Argument(..., help="Local source file."),
    remote: str = REMOTE,
    chunked: bool = CHUNKED,
    yes: bool = YES,
    as_json: bool = JSON,
):
    """Uploads up to 10 MiB per request with --yes. Replaces an existing remote file."""
    target = {"id": check_id(box), "path": check_path(remote)}
    if not mutation(
        yes, "Upload file", {"local": str(local), "chunked": chunked}, target, "May overwrite the remote file."
    ):
        return
    if not local.is_file():
        fail("Choose a regular file. 请选择普通文件。", as_json)
    try:
        if chunked:
            size = upload_parts(box, local, remote, as_json)
            report(as_json, {**target, "bytes": size}, f"Uploaded {size} bytes.")
            return
        with local.open("rb") as source:
            data = source.read(MAX_BYTES + 1)
    except OSError:
        fail("Cannot read local file. 无法读取本地文件。", as_json)
    if len(data) > MAX_BYTES:
        fail(ERRORS[413], as_json)
    request("PUT", f"/{box}/files", as_json, expected=204, params={"path": remote}, content=data)
    report(as_json, {**target, "bytes": len(data)}, f"Uploaded {len(data)} bytes.")


@sandbox_app.command("download", epilog="Example: co sandbox download box-1 result.txt result.txt --yes")
def download(
    box: str = ID,
    remote: str = REMOTE,
    local: Path = typer.Argument(..., help="New local destination file."),
    chunked: bool = CHUNKED,
    yes: bool = YES,
    as_json: bool = JSON,
):
    """Writes up to 10 MiB per request to a new local file with --yes. Never overwrites."""
    target = {"id": check_id(box), "path": check_path(remote), "local": str(local)}
    if not mutation(yes, "Download file", {"chunked": chunked}, target):
        return
    exists = "Choose a new destination. 本地文件已存在，请更换路径。"
    if local.exists() or local.is_symlink():
        fail(exists, as_json)
    try:
        if chunked:
            size = download_parts(box, remote, local, as_json)
            report(as_json, {**target, "bytes": size}, f"Downloaded {size} bytes.")
            return
        data = request("GET", f"/{box}/files", as_json, response_type=bytes, params={"path": remote})
        with local.open("xb") as dest:
            dest.write(data)
    except FileExistsError:
        fail(exists, as_json)
    except OSError:
        fail("Cannot write local file. 无法写入本地文件。", as_json)
    report(as_json, {**target, "bytes": len(data)}, f"Downloaded {len(data)} bytes.")


@sandbox_app.command("stop", epilog="Example: co sandbox stop box-1 --yes")
def stop(box: str = ID, yes: bool = YES, as_json: bool = JSON):
    """Stops a sandbox with --yes. Download files first. There is no restart command."""
    if mutation(yes, "Stop sandbox", {}, {"id": check_id(box)}, "Download files before stopping."):
        request("POST", f"/{box}/stop", as_json, expected=204)
        report(as_json, {"id": box, "stopped": True}, f"Stopped {box}.")


@sandbox_app.command("delete", epilog="Example: co sandbox delete box-1 --yes")
def delete(box: str = ID, yes: bool = YES, as_json: bool = JSON):
    """Deletes a sandbox and its files permanently with --yes."""
    if mutation(yes, "Delete sandbox", {}, {"id": check_id(box)}, "Permanently deletes all files."):
        request("DELETE", f"/{box}", as_json, expected=204)
        report(as_json, {"id": box, "deleted": True}, f"Deleted {box}.")
