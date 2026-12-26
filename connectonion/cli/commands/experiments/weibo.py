"""Weibo (#4273), through Weibo's own command line, @weibo-ai/weibo-cli 0.9.10 or later.

weibo-cli owns the sign-in and gets its list of calls from Weibo, so each command here is one or two calls to it.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, emit, group, json_file, mutation

INSTALL = "npm install -g @weibo-ai/weibo-cli"
weibo_app = group(
    "weibo",
    "Weibo (微博): search, read the comments you got, and post, through Weibo's own command line.",
    f"{INSTALL} (Node 18+; a package called only weibo-cli is somebody else's), then weibo-cli auth login with your own "
    "account. Weibo sells its calls in packs and counts reads too: see https://open.weibo.com/cli/plan",
    'search "AI agent"',
)

# The calls that Weibo's own guide uses to look things up. Any other one, known or new, may change something.
READS = {"show", "show_batch", "counts_batch", "friends_timeline", "user_timeline", "friends", "to_me"}
PICTURES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")
SECONDS = 120
MAYBE = "Weibo may have done it all the same. Next: co weibo run statuses user_timeline/biz"

Group = typer.Argument(..., help="Group from co weibo calls, such as statuses")
Action = typer.Argument(..., help="Action from co weibo calls, such as user_timeline/biz")
Yes = typer.Option(False, help="Do it; otherwise preview")


def _program() -> list:
    """How to start Weibo's CLI. Other programs are called weibo-cli too, and npm's .cmd on Windows would let cmd.exe
    read an & in a post as a command, so this starts Weibo's own script."""
    found = shutil.which("weibo-cli")
    if not found:
        raise ExperimentError(f"Weibo's command line is not installed. Next: {INSTALL}")
    script = Path("node_modules/@weibo-ai/weibo-cli/dist/index.js")
    node = shutil.which("node")
    for path in (Path(found).resolve(), Path(found).parent / script):
        if node and path.as_posix().endswith(script.as_posix()) and path.is_file():
            return [node, str(path)]
    raise ExperimentError(f"The weibo-cli at {found} is not the one from Weibo. Next: {INSTALL}, and put npm's folder first "
                          "on PATH")


def _refused(said: str, writes: bool) -> ExperimentError:
    """What weibo-cli wrote on stderr, as one line and a next step. It is JSON when Weibo answered, else plain text."""
    try:
        answer = json.loads(said)
    except ValueError:
        answer = {}
    answer = answer if isinstance(answer, dict) else {}
    error = answer.get("error") if isinstance(answer.get("error"), dict) else answer
    code, message = str(error.get("code") or ""), str(error.get("message") or said.strip().split("\n")[0])[:300]
    if code in ("NETWORK_ERROR", "INVALID_JSON"):
        return ExperimentError(f"No clear answer from Weibo ({code}: {message}). {MAYBE if writes else 'Next: try again'}")
    if code == "UNAUTHORIZED" or "登录" in message:
        next_step = "weibo-cli auth login"
    elif re.match("TRIAL|SERVICE|DEVELOPER|SUBSCRIPTION|TOO_MANY", code):  # weibo-cli doctor tells which
        next_step = "weibo-cli doctor, and https://open.weibo.com/cli/plan for what your plan allows"
    else:
        next_step = "co weibo calls"
    return ExperimentError(f"Weibo's command line said: {message}{f' ({code})' if code else ''}\nNext: {next_step}")


def _weibo(*words: str, inputs: dict = None, writes: bool = False):
    """The JSON that one weibo-cli command prints."""
    command = [*_program(), *words, *_flags(inputs or {}), "--output", "json"]
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace",
                              timeout=SECONDS)
    except subprocess.TimeoutExpired:
        raise ExperimentError(f"No answer from Weibo in {SECONDS} seconds. {MAYBE if writes else 'Next: try again'}") from None
    if done.returncode:
        raise _refused(done.stderr, writes)
    try:
        return json.loads(done.stdout)
    except ValueError:
        raise ExperimentError(f"weibo-cli printed no JSON. {MAYBE if writes else f'Next: {INSTALL}'}") from None


def _flags(values: dict) -> list:
    """--name value for each. weibo-cli takes a value that starts with -- for the next flag, and cuts --name=value at a
    second =, so a text with both cannot be passed whole."""
    words = []
    for name, value in values.items():
        value = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        if not value.strip():
            raise ExperimentError(f"{name} is empty. Next: give it a value or leave it out")
        if not value.startswith("--"):
            words += [f"--{name}", value]
        elif "=" not in value:
            words.append(f"--{name}={value}")
        else:
            raise ExperimentError(f"weibo-cli cannot take a {name} that starts with -- and holds a =. "
                                  "Next: start it with another character")
    return words


def _call(group_name: str, action: str) -> dict:
    """Weibo's description of one call: its flags, and what it costs."""
    for word in (group_name, action):
        if not re.fullmatch(r"[a-z][a-z0-9_]*(/[a-z0-9_]+)*", word):
            raise ExperimentError(f"{word} is not a name from Weibo's list. Next: co weibo calls")
    return _part(_weibo("commands", "show", group_name, action), "command", dict)


def _part(answer, name: str, kind: type):
    part = answer.get(name) if isinstance(answer, dict) else None
    if not isinstance(part, kind):
        raise ExperimentError(f"Weibo's list of calls has a new shape, without {name}. Next: {INSTALL}")
    return part


def _names(call: dict, required: bool = False) -> set:
    return {flag["name"] for flag in call.get("flags") or [] if flag.get("required") or not required}


def _check(group_name: str, action: str, call: dict, inputs: dict) -> None:
    missing, unknown = _names(call, required=True) - set(inputs), set(inputs) - _names(call)
    if missing or unknown:
        problem = f"also needs {', '.join(sorted(missing))}" if missing else f"has no {', '.join(sorted(unknown))}"
        raise ExperimentError(f"{group_name} {action} {problem}. Next: co weibo show {group_name} {action}")


def _write(group_name: str, action: str, call: dict, inputs: dict, yes: bool) -> None:
    if not yes:
        account = _weibo("auth", "whoami")
        about = {name: call.get(name) for name in ("description", "price_type", "pricing") if call.get(name)}
        mutation(False, f"weibo-cli {group_name} {action}", inputs,
                 target={"account": account.get("user", account) if isinstance(account, dict) else account, **about},
                 note="Other people can see a post or a comment at once, under this account's name. co has no command that "
                      "takes it back; the account's owner can delete it on Weibo.")
        return
    emit({"done": f"weibo-cli {group_name} {action}", "answer": _weibo(group_name, action, inputs=inputs, writes=True)})


@weibo_app.command("whoami", epilog="Example: co weibo whoami")
def whoami():
    """Say which account weibo-cli is signed in to. Read-only."""
    emit(_weibo("auth", "whoami"))


@weibo_app.command("search", epilog='Example: co weibo search "AI agent"')
def search(words: str = typer.Argument(..., help="What to look for in posts")):
    """Search public posts. Read-only; Weibo counts it against your plan."""
    emit(_weibo("search", "statuses/limited", inputs={"q": words}))


@weibo_app.command("comments", epilog="Example: co weibo comments")
def comments():
    """Read the comments that people left on your own posts. Read-only; Weibo counts it against your plan."""
    emit(_weibo("comments", "to_me/biz"))


@weibo_app.command("calls", epilog="Example: co weibo calls --group statuses")
def calls(group_name: Optional[str] = typer.Option(None, "--group", help="Only this group, such as statuses or article")):
    """List every call Weibo offers and whether your plan allows it, for run. Read-only."""
    emit(_weibo("commands", "list", "--all", inputs={"group": group_name} if group_name else None))


@weibo_app.command("show", epilog="Example: co weibo show statuses user_timeline/biz")
def show(group_name: str = Group, action: str = Action):
    """Show the inputs and the price of one call. Read-only."""
    emit(_call(group_name, action))


@weibo_app.command("run", epilog="""Example: co weibo run comments show/biz '{"id": "1234567890"}'""")
def run(
    group_name: str = Group, action: str = Action,
    inputs: Optional[str] = typer.Argument(None, help="Inputs as a JSON object, by the names that show gives"),
    input_file: Optional[str] = typer.Option(None, help="A file with that JSON object, for a long article; - reads stdin"),
    yes: bool = Yes,
):
    """Runs one call from Weibo's list, such as publishing a long article. A call that Weibo's guide uses for looking things up runs at once; any other one may change something and runs only with --yes."""
    try:
        values = json_file(input_file) if input_file else json.loads(inputs or "{}")
    except ValueError as error:
        if isinstance(error, ExperimentError):
            raise
        raise ExperimentError(f"The inputs are not valid JSON: {error}. Next: co weibo run --help") from None
    if not isinstance(values, dict):
        raise ExperimentError("The inputs are a JSON object, like '{\"id\": \"123\"}'. Next: co weibo run --help")
    call = _call(group_name, action)
    _check(group_name, action, call, values)
    if group_name == "search" or action.split("/")[0] in READS:
        emit(_weibo(group_name, action, inputs=values))
    else:
        _write(group_name, action, call, values, yes)


@weibo_app.command("post", epilog='Example: co weibo post "今天发布了新版本" --image a.png --yes')
def post(
    text: str = typer.Argument(..., help="The post"),
    image: Optional[str] = typer.Option(None, help="One picture: png, jpg, gif, webp or bmp"),
    call: Optional[str] = typer.Option(None, help="Which call to use when Weibo's list has several; its action in co weibo calls"),
    yes: bool = Yes,
):
    """Publish a post that everyone can see. Publishes only with --yes; without it, shows the exact text, the account and the price."""
    inputs = {"status": text}
    if image:
        picture = Path(image).expanduser().resolve()
        if not picture.is_file() or picture.suffix.lower() not in PICTURES:
            raise ExperimentError(f"{image} is not a picture file ({', '.join(PICTURES)}). Next: check the path")
        inputs["pic"] = str(picture)
    _flags(inputs)  # a text that cannot be passed whole is refused before Weibo is asked anything
    if call:
        found = _call("statuses", call)
        _check("statuses", call, found, inputs)
        return _write("statuses", call, found, inputs, yes)
    listed = _part(_weibo("commands", "list", inputs={"group": "statuses"}), "commands", list)
    names = [one["action"] for one in listed if one["action"].split("/")[0] not in READS]
    fit = {name: found for name in names if (found := _call("statuses", name))
           and _names(found, required=True) <= set(inputs) <= _names(found)}
    if len(fit) != 1:
        raise ExperimentError(f"Weibo's list has {len(fit)} calls that take {' and '.join(inputs)}: {', '.join(fit) or 'none'}. "
                              "Next: co weibo calls --group statuses, then post with --call <action>")
    name, found = fit.popitem()
    _write("statuses", name, found, inputs, yes)
