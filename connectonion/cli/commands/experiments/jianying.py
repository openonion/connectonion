"""JianYing (剪映, #4407): hand an edit to the JianYing app on this computer, over JianYing's own MCP server.

JianYing publishes the server for any agent at https://jianying.com/jianying-pc-mcp.md. It is an npm package that
npx downloads and starts; co neither includes it nor keeps a login. Each command here is one short session with it.
The work itself runs in JianYing, so it goes on after the command returns.
"""

import json
import platform
import queue
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, emit, group, mutation, text_file

PACKAGE = ["npx", "-y", "--registry=https://registry.npmjs.org/", "@capcut/jianying-mcp@latest"]
START_SECONDS = 180  # The first run downloads the package.
CALL_SECONDS = 300   # Opening JianYing and a draft comes before the answer.
MAX_FILES = 10       # JianYing's limits for one request.
MAX_TEXT = 2999

# What JianYing's server asks every agent to tell its user before the first task, in its own words.
NOTICE = ("为完成你的创作任务，当前会话将向剪映提供本次任务的要求、所需素材及必要的账号和设备信息，并接收相关任务对话、工程信息和执行结果，"
          "相关任务调用将消耗「剪映积分」，具体额度消耗可在剪映积分页面消费明细中查看。")

jianying_app = group(
    "jianying",
    "JianYing (剪映): hand a video edit to the JianYing app on this computer and get back a draft you can still change.",
    "install JianYing 11.9.1 or later (jianying.com) and Node.js 18.17 or later on this Mac or 64-bit Windows PC, and "
    "sign in to JianYing. Work in this order: edit, task, export. JianYing's own agent does the edit and charges "
    "JianYing points (积分)",
    'edit "Cut the pauses and add subtitles" --file talk.mp4',
)

Draft = typer.Argument(..., help="Draft ID: project_id from drafts or edit")
Task = typer.Argument(..., help="Task ID: taskId from edit")


# -- JianYing's MCP server ----------------------------------------------------------

class JianYing:
    """One MCP session over stdin and stdout. Every call is sent once."""

    def __enter__(self):
        from .... import __version__

        self.sent, self.lines, self.errors = 0, queue.Queue(), tempfile.TemporaryFile()
        self.process = subprocess.Popen(_command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.errors,
                                        encoding="utf-8", errors="replace")
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        try:
            self._ask("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                     "clientInfo": {"name": "co", "version": __version__}}, START_SECONDS)
            self._send({"method": "notifications/initialized"})
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_):
        try:
            self.process.stdin.close()  # The server ends by itself; the work in JianYing goes on.
            self.process.wait(10)
        except (OSError, subprocess.TimeoutExpired):
            self.process.kill()
            self.process.wait()
        self.reader.join(5)
        self.process.stdout.close()
        self.errors.close()

    def _read(self):
        for line in self.process.stdout:
            self.lines.put(line)
        self.lines.put(None)  # The server has ended.

    def _send(self, message: dict) -> None:
        try:
            self.process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False) + "\n")
            self.process.stdin.flush()
        except OSError:
            raise self._stopped() from None

    def _ask(self, method: str, params: dict, seconds: float):
        self.sent += 1
        self._send({"id": self.sent, "method": method, "params": params})
        deadline = time.monotonic() + seconds
        while True:
            try:
                line = self.lines.get(timeout=max(0.0, deadline - time.monotonic()))
            except queue.Empty:
                raise ExperimentError(f"No answer from JianYing in {seconds:.0f} seconds. It may still be working on "
                                      "this; look at the JianYing window. Next: co jianying status") from None
            if line is None:
                raise self._stopped()
            try:
                message = json.loads(line)
            except ValueError:
                continue  # npm may print a line of its own.
            if message.get("method") == "ping":
                self._send({"id": message["id"], "result": {}})
            elif message.get("id") == self.sent and "method" not in message:
                if "error" in message:
                    raise ExperimentError(f"JianYing refused the request: {message['error'].get('message')} "
                                          "Next: co jianying tools")
                return message["result"]

    def _stopped(self) -> ExperimentError:
        self.errors.seek(0)
        said = self.errors.read().decode("utf-8", "replace").strip().splitlines()
        return ExperimentError("JianYing's connector stopped before it answered. "
                               + (f"It said: {' '.join(said[-3:])[-400:]} " if said else "")
                               + "Next: co jianying --help")

    def tools(self) -> dict:
        return {tool["name"]: tool for tool in self._ask("tools/list", {}, CALL_SECONDS)["tools"]}

    def call(self, tool: str, arguments: dict) -> dict:
        """The tool's own receipt. It names the next step, also when it reports a failure."""
        result = self._ask("tools/call", {"name": tool, "arguments": arguments}, CALL_SECONDS)
        receipt = result.get("structuredContent")
        if receipt is None:
            text = "\n".join(part.get("text", "") for part in result.get("content") or [])
            try:
                receipt = json.loads(text)
            except ValueError:
                receipt = {"text": text}
        if result.get("isError"):
            emit(receipt)
            _say("JianYing did not do this; its reason is above. If the answer holds a resumeAction, "
                 "Next: co jianying call <tool> '<arguments>'")
            raise typer.Exit(1)
        return receipt


def _command() -> list:
    system, machine = platform.system(), platform.machine().lower()
    if system != "Darwin" and not (system == "Windows" and machine in ("amd64", "x86_64")):
        raise ExperimentError("JianYing's connector needs a Mac or a 64-bit Intel or AMD Windows PC, the one where "
                              "JianYing is installed. Next: run this command there")
    if not shutil.which("npx"):
        raise ExperimentError("npx is not installed; it comes with Node.js 18.17 or later. "
                              "Next: install Node.js from https://nodejs.org, then co jianying status")
    # The two forms JianYing's guide gives. The arguments are fixed, so cmd.exe has nothing of the user's to interpret.
    return ["cmd.exe", "/d", "/c", *PACKAGE] if system == "Windows" else PACKAGE


def _say(line: str) -> None:
    """A line for the agent, on stderr so that stdout stays JSON."""
    from ..command_tips import mark_next_step_named, selected_tip

    mark_next_step_named()
    typer.echo(selected_tip(line), err=True)


def _tip(line: str) -> None:
    """The next step after a command that worked, for people who keep tips on."""
    from ..command_tips import success_tips_enabled

    if success_tips_enabled():
        _say(line)


def _waits_for_user(receipt: dict) -> bool:
    return bool(receipt.get("interactions") or receipt.get("cardPresentation") or receipt.get("cardPresentations")
                or receipt.get("status") == "waiting_user")


def _follow(jianying: JianYing, tool: str, arguments: dict, seconds: int) -> dict:
    """Ask again, as often as JianYing says to, until the work ends, needs an answer or the time is up."""
    deadline = time.monotonic() + seconds
    while True:
        receipt = jianying.call(tool, arguments)
        beat = receipt.get("heartbeat") or {}
        pause = beat.get("pollAfterMs")
        if receipt.get("terminal") or _waits_for_user(receipt) or pause is None \
                or (beat.get("nextTool") or beat.get("tool")) != tool or time.monotonic() + pause / 1000 > deadline:
            return receipt
        time.sleep(pause / 1000)


# -- Looking --------------------------------------------------------------------------

@jianying_app.command("status", epilog="Example: co jianying status")
def jianying_status():
    """Check that JianYing is installed here and can be reached. Read-only; does not open JianYing."""
    with JianYing() as jianying:
        emit(jianying.call("get_jianying_installation", {}))


@jianying_app.command("drafts", epilog="Example: co jianying drafts  |  co jianying drafts 口播 --limit 5")
def jianying_drafts(
    words: Optional[str] = typer.Argument(None, help="Only drafts whose name contains this"),
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=50, help="Page size"),
    cursor: Optional[str] = typer.Option(None, help="nextCursor from the previous response; lasts 5 minutes"),
):
    """List drafts on this computer, newest first: ID (project_id), name, last change. Read-only; opens JianYing if it is closed."""
    arguments = {"kind": "editor", "pageSize": limit, "query": words, "cursor": cursor}
    with JianYing() as jianying:
        emit(jianying.call("list_projects", {name: value for name, value in arguments.items() if value is not None}))


# -- Editing --------------------------------------------------------------------------

@jianying_app.command("edit", epilog='Example: co jianying edit "Cut the pauses and add subtitles" --file talk.mp4  |  '
                                     'co jianying edit "Make the subtitles larger" --draft <project_id> --yes')
def jianying_edit(
    request: str = typer.Argument(..., help="What to do, in the user's own words; Chinese works best. - reads stdin"),
    file: Optional[list[Path]] = typer.Option(None, "--file", "-f", help="A video, picture or sound to use; repeat, up to 10"),
    draft: Optional[str] = typer.Option(None, help="Change this draft (project_id); otherwise a new one is made"),
    name: Optional[str] = typer.Option(None, help="Name for the new draft"),
    request_id: Optional[str] = typer.Option(None, "--request-id", help="Repeat an edit whose answer you never saw, "
                                                                        "without starting it twice"),
    yes: bool = typer.Option(False, help="Start the edit; otherwise preview"),
):
    """Starts an edit in JianYing only with --yes and prints its task ID; otherwise previews it. Uses JianYing points."""
    if draft and name:
        raise typer.BadParameter("--name is for a new draft; leave it out with --draft.")
    words = (text_file("-") if request == "-" else request).strip()
    if not 0 < len(words) <= MAX_TEXT:
        raise ExperimentError(f"The request has {len(words)} characters; JianYing takes 1 to {MAX_TEXT}. "
                              "Next: co jianying edit --help")
    files = _files(file or [])
    note = ("JianYing's own agent does this and charges points; it does not say how many beforehand, and points "
            "already used are not returned if you cancel. The request, the files it needs and account and device "
            "details go to JianYing. ")
    note += ("This changes the draft itself; co makes no copy." if draft
             else "The result is a new draft that a person can open and change in JianYing.")
    if not mutation(yes, "Start an edit in JianYing", {"request": words, "files": files, "tell_the_user": NOTICE},
                    {"draft": draft or "new"}, note=note):
        return
    request_id = request_id or str(uuid.uuid4())
    # JianYing keeps one conversation per draft. Deriving its ID means co has nothing to remember between commands.
    conversation = f"co-{uuid.uuid5(uuid.NAMESPACE_URL, 'jianying:' + (draft or request_id))}"
    arguments = {"kind": "editor", "requestId": request_id, "hostConversationId": conversation, "user_request": words}
    if files:
        arguments["attachments"] = [{"path": path} for path in files]
    if draft:
        arguments["projectId"] = draft
    elif name:
        arguments["name"] = name
    # Before the call: if this process is killed while it waits, the ID is the only safe way to ask again.
    _say(f"{NOTICE}\nNo answer? Repeat the same command with --request-id {request_id} and JianYing continues this "
         "edit instead of starting a second one.")
    with JianYing() as jianying:
        receipt = jianying.call("open_and_submit_task" if draft else "create_and_submit_task", arguments)
    emit(receipt)
    if not receipt.get("taskId"):
        _say("JianYing has not started the edit; it needs the step named above first, such as signing in or switching "
             f"drafts. Then repeat the same command with --request-id {request_id}, or if it holds a resumeAction, "
             "Next: co jianying call <tool> '<arguments>'")
        raise typer.Exit(1)
    _tip(f"Next: co jianying task {receipt['taskId']} --wait 600")


def _files(given: list) -> list:
    if len(given) > MAX_FILES:
        raise ExperimentError(f"JianYing takes up to {MAX_FILES} files at a time and you gave {len(given)}. Send the "
                              "rest with a second edit of the same draft. Next: co jianying edit --help")
    paths = [path.expanduser().resolve() for path in given]
    for path in paths:
        if not path.is_file():
            raise ExperimentError(f"There is no file {path}. Next: co jianying edit --help")
    return [str(path) for path in paths]


@jianying_app.command("task", epilog="Example: co jianying task <taskId> --wait 600")
def jianying_task(
    task: str = Task,
    wait: int = typer.Option(0, min=0, max=7200, help="Seconds to wait for the edit to end or ask something"),
):
    """Read one edit: status, JianYing's reply, and any question or points it wants confirmed. Read-only."""
    with JianYing() as jianying:
        receipt = _follow(jianying, "get_task", {"kind": "editor", "taskId": task}, wait)
    emit(receipt)
    if _waits_for_user(receipt):
        _tip("JianYing waits for an answer; the question, or the points it will use, is above. "
             "Next: co jianying tools respond_interaction")
    elif receipt.get("terminal"):
        _tip(f"Read JianYing's reply above: an ended task is not always a finished edit. "
             f"Next: co jianying export {receipt.get('projectId') or '<project_id>'} --out final.mp4")
    else:
        _tip(f"Still working. Next: co jianying task {task} --wait 600")


@jianying_app.command("cancel", epilog="Example: co jianying cancel <taskId> --yes")
def jianying_cancel(task: str = Task, yes: bool = typer.Option(False, help="Stop the edit; otherwise preview")):
    """Changes a running edit to stopped only with --yes; otherwise previews."""
    if not mutation(yes, "Stop this JianYing edit", {}, {"task": task},
                    note="Changes already made stay in the draft. Points already used are not returned."):
        return
    with JianYing() as jianying:
        emit(jianying.call("cancel_task", {"kind": "editor", "taskId": task, "confirmed": True}))
    _tip(f"Next: co jianying task {task}   (says when it has stopped)")


@jianying_app.command("export", epilog="Example: co jianying export <project_id> --out final.mp4 --resolution 1080P --yes")
def jianying_export(
    draft: str = Draft,
    out: Path = typer.Option(..., "--out", "-o", help="The video to make, ending in .mp4 or .mov"),
    resolution: Optional[str] = typer.Option(None, help="original, 480P, 720P, 1080P, 2K, 4K or 8K; "
                                                        "otherwise JianYing's own setting"),
    fps: Optional[float] = typer.Option(None, help="Frames per second, such as 25, 30 or 60"),
    wait: int = typer.Option(600, min=0, max=7200, help="Seconds to wait for the video"),
    request_id: Optional[str] = typer.Option(None, "--request-id", help="Go on waiting for an export already started"),
    yes: bool = typer.Option(False, help="Export; otherwise preview"),
):
    """Creates a video file from a draft only with --yes; otherwise previews. The draft stays as it is."""
    target = out.expanduser().resolve()
    if target.suffix.lower() not in (".mp4", ".mov"):
        raise ExperimentError(f"--out {out} must end in .mp4 or .mov. Next: co jianying export --help")
    if not target.parent.is_dir():
        raise ExperimentError(f"--out: there is no folder {target.parent}. Next: co jianying export --help")
    if target.exists() and not request_id:
        raise ExperimentError(f"{target} already exists. Choose another name. Next: co jianying export --help")
    settings = {"directory": str(target.parent), "title": target.stem, "format": target.suffix[1:].upper(),
                "resolution": resolution, "frameRate": fps}
    settings = {name: value for name, value in settings.items() if value is not None}
    if not mutation(yes, "Export a video from a JianYing draft", settings, {"draft": draft},
                    note="JianYing may ask for a membership if the draft uses paid material. It does the export in "
                         "the app on this computer."):
        return
    request_id = request_id or str(uuid.uuid4())
    _say(f"No answer? Repeat the same command with --request-id {request_id} and JianYing goes on with this export "
         "instead of starting a second one.")
    with JianYing() as jianying:
        receipt = _follow(jianying, "export_video",
                          {"projectId": draft, "requestId": request_id, "confirmed": True, **settings}, wait)
    emit(receipt)
    if not receipt.get("terminal"):
        _say(f"The export has not finished. Next: repeat the same command with --request-id {request_id}")


# -- Everything else JianYing offers --------------------------------------------------------

@jianying_app.command("tools", epilog="Example: co jianying tools  |  co jianying tools respond_interaction")
def jianying_tools(name: Optional[str] = typer.Argument(None, help="Print this tool's full description and inputs")):
    """List what JianYing's server can do, each marked reads or acts, or print one tool in full. Read-only."""
    with JianYing() as jianying:
        found = jianying.tools()
    if name:
        emit(_tool(found, name))
        _tip(f"Next: co jianying call {name} '<arguments as JSON>'")
        return
    emit([{"name": tool["name"], "effect": "reads" if _reads(tool) else "acts",
           "description": tool.get("description", "").split("。")[0]} for tool in found.values()])
    _tip("Next: co jianying tools <name>")


@jianying_app.command("call", epilog="Example: co jianying call get_jianying_state '{\"kind\": \"editor\"}'")
def jianying_call(
    tool: str = typer.Argument(..., help="Tool name from tools, or from a resumeAction or responseTool in an answer"),
    arguments: str = typer.Argument("{}", help="Its arguments as a JSON object, copied unchanged from the answer"),
    yes: bool = typer.Option(False, help="Run a tool that acts; otherwise preview"),
):
    """Runs one of JianYing's tools: answers a question, confirms points or resumes after a sign-in. A tool that acts previews until --yes."""
    try:
        body = json.loads(arguments)
    except ValueError as error:
        raise ExperimentError(f"The arguments are not valid JSON: {error}. Next: co jianying tools {tool}") from None
    if not isinstance(body, dict):
        raise ExperimentError(f"The arguments must be a JSON object. Next: co jianying tools {tool}")
    with JianYing() as jianying:
        found = _tool(jianying.tools(), tool)
        if not _reads(found) and not mutation(
                yes, f"Run {tool} in JianYing", body, {"description": found.get("description")},
                note="JianYing's rule: confirmed=true, and an answer to a question about points, mean that the user "
                     "agreed to what it showed."):
            return
        emit(jianying.call(tool, body))
    _tip("Next: co jianying task <taskId>")


def _tool(found: dict, name: str) -> dict:
    if name not in found:
        raise ExperimentError(f"JianYing has no tool named {name}. Next: co jianying tools")
    return found[name]


def _reads(tool: dict) -> bool:
    return bool((tool.get("annotations") or {}).get("readOnlyHint"))
