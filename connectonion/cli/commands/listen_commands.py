"""
Purpose: The verbs of an inbox provider — `co feishu listen | receive | send | reply | done | check | ls | log | consume`
LLM-Note:
  Dependencies: imports from [json, os, subprocess, sys, threading, time, typing, rich.console, inbox/] | imported by [cli/main.py via _inbox_group()] | tested by [tests/unit/test_listen_commands.py]
  Data flow: handle_listen → provider.run(inbox) until Ctrl-C | handle_receive → inbox.receive() → one JSON line on stdout | handle_send/handle_reply → stdin or argument → provider.send() → sent.jsonl → the new message id on stdout | handle_consume → serve_with_listener(handler), which restarts a dead listener and stops on exit 3 → subprocess(stdin=message) → reply(stdout)
  State/Effects: everything durable lives in the inbox directory | listen holds listen.lock and returns stale cur/ files every minute | receive and serve start a background listener when none runs
  Integration: one set of handlers for every provider name in inbox.PROVIDERS; main.py registers the same nine commands under each group | exit codes: 0 ok, 1 failure, 2 usage (Typer), 3 configuration missing, 124 receive timed out (as timeout(1))
  Errors: a missing credential prints the item and the next action and exits 3 | a provider refusal prints its own words and exits 1 | nothing is printed on the success path of listen (Rule of Silence); the log has it
"""

import json
import re
import os
import shutil
import subprocess
import sys
import threading
import time
from typing import List, Optional

from rich.console import Console
from rich.markup import escape

from ...inbox import ANSWERING, Inbox, ListenerStopped, provider, reactions_enabled
from ...inbox.consumer import serve_with_listener
from .. import style
from .command_tips import print_tip

# The shared palette with Rich's auto-highlighting off (#2008): `co whatsapp
# check` came out with a path in two magentas and dates in bold cyan pieces.
console = style.console()
# No markup on stderr. Everything printed here is a sentence from a platform,
# a provider or a log, never our own formatting, and Rich read the `[whatsapp]`
# in `pip install 'connectonion[whatsapp]'` as a style tag and printed
# `pip install 'connectonion'` — a command that succeeds and fixes nothing.
# The same line went into the listener's log the same way.
# soft_wrap: a background listener's stderr is its log file, and Rich wrapped
# every line there at 80 columns, so a path or a pip command arrived in three
# pieces that no one can paste and no reader can match on.
errors = Console(stderr=True, markup=False, soft_wrap=True, highlight=False, theme=style.THEME)

EXIT_CONFIG = 3
EXIT_TIMEOUT = 124


# What the platform says when a bot token lacks a permission, e.g.
# "Lark error 230027: Lack of necessary permissions, ext=need scope: im:message.group_msg"
_NEEDS_SCOPE = re.compile(r"need scope:\s*([A-Za-z0-9_.:]+)")


def _missing_scope(text: str):
    """The one scope the platform asked for, or None for any other failure."""
    found = _NEEDS_SCOPE.search(text or "")
    return found.group(1) if found else None


def _configured(name: str, *, sends: bool = False, p=None):
    """The provider, or exit 3 with what is missing. Every verb that talks
    to the platform starts here so the message is the same everywhere.

    `sends`: this verb puts something on the wire. A provider whose sends go
    through its listener (WhatsApp: one socket per linked device) cannot send
    without one, and cannot start one without its SDK. Without this check
    `co whatsapp send` with no extra installed waited thirty seconds for a
    listener that could never exist and then exited 1, while `listen` and
    `check` said exit 3 and named the pip command at once.
    """
    if p is None:
        p = provider(name)
    problems = p.missing()
    start = False
    if not problems and sends and getattr(p, "via_listener", False) \
            and Inbox(name).listener_pid() is None:
        problems = getattr(p, "listen_requirements", list)()
        start = not problems
    if problems:
        for problem in problems:
            errors.print(problem, style="red")
        sys.exit(EXIT_CONFIG)
    if start:
        # Start one, as `receive` does (#1860). Waiting 30s for a listener
        # nobody had started was 5 of one owner's 7 failed sends.
        _listener_or_exit(Inbox(name))
    return p


# Words a platform uses when the credential itself is the problem. Every
# refusal must name a next command (the co-inbox SKILL: "a refusal that names
# no command is a bug"); for these the command is the one that tests the
# credential, and for anything else the log that has the whole story.
_CREDENTIAL_WORDS = re.compile(r"credential|unauthori[sz]ed|\b401\b|\b403\b|token", re.IGNORECASE)


def _refused(name: str, exc: Exception) -> None:
    """Print a platform's refusal with the command to run next, and exit 1."""
    text = str(exc)
    scope = _missing_scope(text) if name in ("feishu", "lark") else None
    if scope:
        from .feishu_auth import scan_to_enable_url

        link = scan_to_enable_url(name, provider(name).app_id, tenant=[scope])
        text = (f"{text.rstrip('. ')}. The bot does not have the scope {scope}. Open this link, approve it, "
                f"and run the same command again: {link}")
    if "Next:" not in text:
        verb = "check" if _CREDENTIAL_WORDS.search(text) else "log"
        text = f"{text.rstrip('. ')}. Next: co {name} {verb}"
    errors.print(text, style="red")
    sys.exit(1)


def _text_from(argument: Optional[str]) -> str:
    """The argument if given, else stdin, like mail(1). Never nothing.

    An empty message is not a message, and WhatsApp's own app disables the
    send button for one. Until #1602 this path read stdin, got EOF and
    delivered a blank bubble: an id was printed, the exit code was 0, and
    `sent.jsonl` got a row saying it worked — so every habit that catches a bad
    send reported success, because it *was* a successful send of nothing. Two
    of them reached real groups that way, one a client's, where the only
    remaining option is to delete a message a customer has already seen.

    Refusing costs a caller one retry and removes the class.
    """
    text = argument
    if text is None:
        if sys.stdin.isatty():
            errors.print("nothing to send: pass the text as an argument or on stdin", style="red")
            sys.exit(2)
        text = sys.stdin.read()
    if not text.strip():
        # Exit 2, the same usage error as a terminal with nothing on it: from
        # the caller's side these are one mistake, not two.
        errors.print("nothing to send: the text was empty. Pass it as an argument or on stdin",
                     style="red")
        sys.exit(2)
    return text.rstrip("\n")


def _wire(p, text: str, plain: bool) -> str:
    """The characters the platform will actually receive.

    Rendered here, not inside `send`, so the same string can go into
    `sent.jsonl`. Recording the Markdown a caller typed while sending its
    translation means `log` shows a message nobody in the chat ever saw — the
    record and the thing it records disagreeing, which is the whole shape this
    release has been chasing.

    Rendering is not idempotent, so what this rendered is sent as it stands
    (`_as_it_stands`): `*bold*` is Markdown italic and a second pass moves it
    to `_bold_`.
    """
    render = getattr(p, "render", None)
    if plain or render is None:
        return text
    return render(text)


def _as_it_stands(p, plain: bool) -> bool:
    """`send`'s `plain`: the caller asked for it, or `_wire` already rendered the text.

    Feishu and Lark have no `render`; their `send` marks the text as Markdown
    itself, and telling it `plain` delivered `**ready**` with the asterisks."""
    return plain or getattr(p, "render", None) is not None


# How long a listener we just started gets to say whether its connection is
# up before `receive` or `consume` is told it started. A revoked token is
# refused in one round trip; this is several.
SETTLE_SECONDS = 3.0


def _listener_or_exit(inbox: Inbox) -> None:
    """Make sure a listener is running, or say why one could not start."""
    if inbox.ensure_listener(settle=SETTLE_SECONDS) is None:
        _listener_died(inbox, inbox.listener_exit_code)


def _listener_died(inbox: Inbox, code, when: str = "at once") -> None:
    """Say the listener is gone and why, then exit with what it exited with.

    Exit 3 when the listener exited 3: a missing SDK or a token the platform
    refused needs a person, and `listen` and `check` already said 3 for the same
    thing. `receive` said 1, so a supervisor that stops on 3 and retries on 1
    retried a revoked token forever.
    """
    errors.print(f"the listener exited {when}:", style="red")
    # The reason is the child's last few lines; an agent that reads
    # stderr should not have to go and open the log to learn which
    # command restores a missing SDK.
    for line in inbox.why_listener_stopped():
        # Unwrapped: a pip command split across two lines cannot be copied.
        errors.print(f"  {line}", style="red", soft_wrap=True, highlight=False)
    errors.print(f"full log: {inbox.logfile}", style="dim")
    sys.exit(EXIT_CONFIG if code == EXIT_CONFIG else 1)


def _full_id(name: str, inbox: Inbox, given: str, *, received: bool = True, sent: bool = False) -> str:
    """The whole id for the last few characters of one (#3320); says which message it took.

    Not a row number: rows move when a message arrives, and a reply to the
    wrong row goes to the wrong person. An id nothing matches comes back as it
    was, for the caller to refuse in its own words."""
    found = inbox.ids_ending(given, received=received, sent=sent)
    if not found or given in found:
        return given
    for full, record in found.items():
        who = "you" if "ok" in record else record.get("sender_name") or record.get("sender") or "?"
        text = " ".join(str(record.get("text", "")).split())[:60]
        errors.print(f"{full}  {who}: {text}", style="dim", markup=False, highlight=False, soft_wrap=True)
    if len(found) > 1:
        errors.print(f"{len(found)} messages end with {given}. Nothing was done. "
                     f"Give more of the id. Next: co {name} log", style="red")
        sys.exit(1)
    return next(iter(found))


def handle_done(name: str, message_id: str) -> None:
    """Forget a taken message without replying, so it does not come back.

    Refuses an id this inbox has never received. `done` writes the id to
    done.jsonl, and `deliver` drops any id already there — so a mistyped id
    that "worked" silently would make the real message with that id vanish
    the day it arrived.
    """
    inbox = Inbox(name)
    message_id = _full_id(name, inbox, message_id)
    if not inbox.known(message_id):
        errors.print(f"no message {message_id} in {inbox.cur} or {inbox.received}; nothing to mark done. "
                     f"Next: co {name} ls", style="red")
        sys.exit(1)
    inbox.done(message_id, by="done")


def running_version() -> str:
    """The version of the code this process loaded."""
    from ... import __version__
    return __version__


def installed_version() -> Optional[str]:
    """The version pip has installed now, read from disk; None when unreadable."""
    from importlib import metadata
    try:
        return metadata.version("connectonion")
    except metadata.PackageNotFoundError:
        return None


def restart_if_upgraded(inbox: Inbox, *, running: str, installed: Optional[str], execv=os.execv) -> None:
    """Replace this listener with the installed code after an upgrade (#1859).

    In place, so the pid, the lock holder and the session stay one device and
    nothing re-pairs. Not while a send is in flight: a `.taken` request is one
    the listener has claimed and not answered, and restarting then would leave
    its sender waiting for an answer that never comes.
    """
    if not installed or installed == running:
        return
    if any((inbox.root / "outbox").glob("*.taken")):
        return
    # Once per installed version (#1878). A mismatch that survives a restart
    # is something the restart cannot fix; retrying it every minute would
    # only drop the connection every minute.
    marker = inbox.root / "restart.json"
    try:
        tried = json.loads(marker.read_text(encoding="utf-8")).get("for")
    except (OSError, ValueError, AttributeError):
        tried = None
    if tried == installed:
        if not getattr(inbox, "_restart_reported", False):
            inbox.log(f"still running {running} after restarting for {installed}; not restarting again. "
                      "Next: co <provider> listen --restart")
            inbox._restart_reported = True
        return
    marker.write_text(json.dumps({"for": installed, "from": running}), encoding="utf-8")
    inbox.log(f"installed {installed}, running {running}: restarting")
    args = [a for a in sys.argv[1:] if a != "--restart"]
    # From the inbox directory, so `-m` finds the installed package, not a
    # checkout in whatever directory the listener was started from (#1878).
    os.chdir(inbox.root)
    execv(sys.executable, [sys.executable, "-m", "connectonion.cli.main", *args])


def version_line(name: str, inbox: Inbox, pid, *, installed: Optional[str]) -> str:
    """What `check` says about the listener's code, or '' when it is current."""
    version = inbox.listener_version(pid)
    if version is None:
        return (f"listener {pid} started before version tracking, so it may be running code from an "
                f"older release. Replace it: co {name} listen --restart")
    if installed and version != installed:
        prefix = inbox.listener_prefix(pid)
        if prefix == sys.prefix:
            return (f"listener {pid} runs {version}; {installed} is installed. It restarts itself within a "
                    f"minute; to do it now: co {name} listen --restart")
        # Started from another install (or one that did not record where):
        # its self-update check compares against that install, never sees
        # this one, and never restarts (#3897). Say so instead of promising.
        where = f"from another install ({prefix})" if prefix else "from an install this co cannot see"
        return (f"listener {pid} runs {version} {where}; {installed} is installed here, and that "
                f"listener will not restart itself for it. Replace it: co {name} listen --restart")
    return ""


# A listener that has run this long with nothing arriving may be connected
# without delivering (#2681). Advice, not a failure: a quiet account is quiet.
QUIET_HOURS = 12


def quiet_line(name: str, inbox: Inbox, pid, *, now: Optional[float] = None) -> str:
    """What `check` adds when a connected listener has delivered nothing for a long time."""
    now = time.time() if now is None else now
    started = inbox.listener_started_at(pid)
    if started is None or now - started < QUIET_HOURS * 3600:
        return ""
    last = inbox.last_received_at()
    since = max(started, last) if last else started
    hours = int((now - since) // 3600)
    if hours < QUIET_HOURS:
        return ""
    return (f"nothing has arrived for {hours} hours. If messages should be coming in, the connection "
            f"may have stopped delivering. Next: co {name} listen --restart")


def _lock_holder_pid(inbox: Inbox) -> Optional[int]:
    """The pid a listener wrote inside listen.lock, from before listen.pid (#3702).

    Those releases wrote the bare pid into the lock file, so it is the only
    place naming the process that actually holds the lock. Windows keeps the
    locked byte unreadable to every other process, so this answers on posix.
    """
    try:
        return int(inbox.lock.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def _stop_listener(name: str, inbox: Inbox, pid: int) -> Optional[int]:
    """SIGTERM the listener `pid`; return the pid that was signalled, or None.

    listen.pid can name a listener that is already gone: one started by an
    older co holds the lock without recording its pid there. Those releases
    wrote it inside listen.lock, so look for the real holder instead of
    crashing with its traceback and leaving the old listener running.
    """
    import signal
    try:
        os.kill(pid, signal.SIGTERM)
        return pid
    except ProcessLookupError:
        holder = _lock_holder_pid(inbox)
        if not holder or holder <= 0:
            errors.print(f"listen.pid names pid {pid}, which is gone, and {inbox.lock.name} names "
                         f"no pid this co can read. Find the listener with `lsof {inbox.lock}` and "
                         f"stop it, then run `co {name} listen`.", style="red")
            return None
        inbox.log(f"listen.pid named {pid}, which is gone; stopping {holder} from listen.lock")
        try:
            os.kill(holder, signal.SIGTERM)
        except ProcessLookupError:
            errors.print(f"pid {holder} in {inbox.lock.name} is gone too, yet the lock is held. "
                         f"Find the listener with `lsof {inbox.lock}` and stop it, then run "
                         f"`co {name} listen`.", style="red")
            return None
        return holder


def _restart_listener(name: str, inbox: Inbox) -> None:
    """`listen --restart`: stop the running listener, start one in the background."""
    pid = inbox.listener_pid()
    if pid and pid > 0:
        stopped = _stop_listener(name, inbox, pid)
        if stopped is None:
            sys.exit(1)
        pid = stopped
        inbox.log(f"stopped by listen --restart (pid {pid})")
        for _ in range(100):  # up to 10s for it to let go of the lock
            if inbox.listener_pid() is None:
                break
            time.sleep(0.1)
        else:
            errors.print(f"listener {pid} did not stop within 10s; nothing was started. "
                         f"Next: co {name} log", style="red")
            sys.exit(1)
    new = inbox.ensure_listener(settle=SETTLE_SECONDS)
    if new is None:
        _listener_died(inbox, inbox.listener_exit_code)
    flags = " ".join(inbox.listener_flags())
    # A listener in a tmux pane was replaced by one in the background, which
    # its operator could not see (#1882); say where the new one runs.
    print(f"listener restarted in the background · pid {new}" + (f" · {flags}" if flags else ""))
    print_tip(f"Next: co {name} check")


def handle_listen(name: str, raw: bool = False, restart: bool = False, phone: str = "",
                  transcribe: bool = False) -> None:
    """Hold the connection and write every message to the inbox."""
    p = _configured(name)
    inbox = Inbox(name)
    # The SDK is needed by listen alone; asking here, before the lock, means
    # the answer is exit 3 with the pip command on stderr, the same shape as
    # a missing credential, and not "the listener exited at once". Before a
    # restart too: the new listener runs on this co's own Python, not the old
    # one's venv, and stopping a working listener that this co cannot replace
    # left none at all (#3001).
    needed = getattr(p, "listen_requirements", list)()
    if needed:
        for problem in needed:
            errors.print(problem, style="red")
        sys.exit(EXIT_CONFIG)
    if restart:
        _restart_listener(name, inbox)
        return
    if not inbox.hold_lock():
        errors.print(f"already listening (pid {inbox.listener_pid()}); one listener per directory", style="yellow")
        sys.exit(1)
    started_with = running_version()
    inbox.record_listener(started_with, (["--raw"] if raw else []) + (["--transcribe"] if transcribe else []))

    stop = threading.Event()

    def sweep():
        while not stop.wait(60):
            restart_if_upgraded(inbox, running=started_with, installed=installed_version())
            try:
                released = inbox.release_stale()
            except OSError as exc:  # the sweep must outlive one bad file
                inbox.log(f"stale sweep failed: {exc}")
                continue
            if released:
                inbox.log(f"returned {released} stale message(s) to new/")

    threading.Thread(target=sweep, daemon=True).start()
    acting = getattr(p, "acting_as", None)
    errors.print(f"listening · {inbox.root}" + (f" · as {acting()}" if acting else ""), style="dim")

    def terminated(signum, frame):
        # SIGTERM used to end the process with no line at all: the log showed
        # only the next listener starting (#1882).
        inbox.log(f"stopped by {signal.Signals(signum).name}")
        raise SystemExit(128 + signum)
    import signal
    # signal.signal works only in the main thread; the CLI is, an embedder may not be.
    main = threading.current_thread() is threading.main_thread()
    previous = signal.signal(signal.SIGTERM, terminated) if main else None
    try:
        p.run(inbox, raw=raw, **({"phone": phone} if phone else {}),
              **({"transcribe": True} if transcribe else {}))
    except KeyboardInterrupt:
        inbox.log("stopped by Ctrl-C")
    except ListenerStopped as exc:
        # Exit 3, the same code as a missing credential, because it is the same
        # kind of problem: a person has to do something before any amount of
        # restarting helps. A supervisor that retries on 1 and stops on 3 then
        # does the right thing without being told which failure this was.
        errors.print(str(exc), style="red")
        errors.print(f"details: {inbox.logfile}", style="dim")
        sys.exit(EXIT_CONFIG)
    except Exception as exc:
        # The platform's own sentence ("app_id is invalid"), once, and exit 1.
        # A forty-line traceback through Typer told the operator nothing the
        # sentence does not, and `receive` reads this log to say why its
        # background listener died.
        inbox.log(f"listen failed: {exc}")
        errors.print(str(exc), style="red")
        errors.print(f"details: {inbox.logfile}", style="dim")
        sys.exit(1)
    finally:
        if main:
            signal.signal(signal.SIGTERM, previous)
        stop.set()
        inbox.log("listener stopped")
        inbox.release_lock()


# While waiting with no deadline, look at the listener this often so a
# listener that died an hour into the wait is restarted, not waited for.
WATCH_SECONDS = 60


def _receive(inbox: Inbox, timeout: Optional[float], watch: bool):
    """Wait for a message, keeping an eye on the listener the wait depends on.

    Looked at every second, not every minute: a listener that was refused
    after it took the lock (Telegram 409, a Discord close code) is gone for
    good, and `receive -t 300` used to spend the whole five minutes and then
    say "no message within the timeout" about a listener that died in the
    first second. One that exited 3 is reported at once; any other exit is
    restarted, which reports it if the restart dies too.
    """
    if not watch:
        return inbox.receive(timeout)
    deadline = None if timeout is None else time.monotonic() + timeout
    looked = time.monotonic()
    while True:
        left = 1.0 if deadline is None else max(0.0, min(1.0, deadline - time.monotonic()))
        message = inbox.receive(left)
        if message is not None:
            return message
        if deadline is not None and time.monotonic() >= deadline:
            return None
        code = inbox.exited_listener()
        if code == EXIT_CONFIG:
            _listener_died(inbox, code, when="while this was waiting")
        if code is not None or time.monotonic() - looked >= WATCH_SECONDS:
            _listener_or_exit(inbox)
            looked = time.monotonic()


def _with_context(inbox: Inbox, message, count: int) -> str:
    """The message as JSON, with the conversation around it when asked for.

    Opt-in and zero by default. Context is real cost — tokens for a model, and
    in a busy group it is also other people's messages leaving the machine — so
    it is asked for rather than assumed, and the line is byte-identical to
    before when it is not.
    """
    if count <= 0:
        return message.to_json()
    record = message.to_dict()
    record["context"] = inbox.context(message.chat, count, before=message.id)
    return json.dumps(record, ensure_ascii=False, separators=(",", ":"))


def handle_receive(name: str, timeout: Optional[float] = None, start: bool = True,
                   context: int = 0) -> None:
    """Print the next message as one JSON line. Exit 124 if none arrived."""
    inbox = Inbox(name)
    message = None
    if start:
        _configured(name)
        # What is already queued needs no listener. Asking for one first made
        # a queued message unreachable whenever the listener would not start,
        # and of three `receive -t 0` racing to start one, only one got a
        # message and the others reported "already listening".
        message = inbox.receive(0)
        if message is None:
            _listener_or_exit(inbox)
    if message is None:
        message = _receive(inbox, timeout, watch=start)
    if message is None:
        # 124 is the contract, borrowed from timeout(1). Saying so costs one
        # line on stderr and saves a caller from reading an empty stdout as
        # "something went wrong" — or worse, as "no messages, ever".
        errors.print(f"no message within the timeout (exit {EXIT_TIMEOUT}). "
                     f"Next: co {name} ls", style="dim")
        sys.exit(EXIT_TIMEOUT)
    print(_with_context(inbox, message, context))


def _mentions(p, name: str, mentions: Optional[list]) -> dict:
    """The keyword that carries `--mention` to `p.send`, resolved to chat ids (#1862).

    Refused, with nothing sent, by a provider that cannot notify a person
    by mention, and for a name that is not a saved contact."""
    if not mentions:
        return {}
    resolve = getattr(p, "mention_ids", None)
    if resolve is None:
        _refused(name, ValueError(f"co {name} cannot @mention yet (--mention); nothing was sent"))
    try:
        return {"mentions": resolve(mentions)}
    except ValueError as exc:
        _refused(name, exc)


def handle_send(name: str, chat: str, text: Optional[str] = None, reply_to: Optional[str] = None,
                plain: bool = False, image: Optional[str] = None, file: Optional[str] = None,
                mentions: Optional[list] = None) -> None:
    """Send text, or a picture or file with an optional caption. Prints the new message id."""
    p = _configured(name, sends=True)
    inbox = Inbox(name)
    tagged = _mentions(p, name, mentions)
    body, media, extra = _body_and_media(p, name, "send", text, plain, image, file)
    extra.update(tagged)
    from ...inbox.whatsapp import WhatsApp

    if isinstance(p, WhatsApp):
        # A saved contact's name or a phone number, not only a JID (#2964).
        try:
            chat, extra["phone"] = p.resolve_chat(chat)
        except ValueError as exc:
            _refused(name, exc)
    try:
        # Lark and Feishu also take an email, a phone number, a saved contact
        # or a group name; what is recorded is the id it resolved to.
        chat = getattr(p, "resolve", str)(chat)
        sent = p.send(chat, body, reply_to=reply_to, plain=_as_it_stands(p, plain), **extra)
    except Exception as exc:
        inbox.record_sent(chat=chat, text=body, reply_to=reply_to, error=str(exc), by="send", media=media)
        _refused(name, exc)
    inbox.record_sent(chat=chat, text=body, reply_to=reply_to, provider_id=sent, by="send", media=media)
    print(sent)


def _mark_answering(p, inbox, message) -> None:
    """Change the queued message's mark from "seen" to "being answered".

    The last thing before the answer goes out, so it reports work that is
    actually starting rather than work that was planned. The listener put the
    first mark on as the message was queued; platforms replace a sender's
    previous reaction rather than stacking them, so this reads as one status
    changing.

    Never fatal. A mark that did not go out costs a receipt; a reply that did
    not go out because a receipt failed costs the answer.
    """
    react = getattr(p, "react", None)
    if react is None or not reactions_enabled() or not getattr(message, "mentioned", False):
        return
    try:
        sent = react(message.chat, message.id, ANSWERING, sender=message.sender)
    except Exception as exc:
        inbox.log(f"{ANSWERING} on {message.id} not sent: {exc}")
        return
    inbox.log(f"{ANSWERING} on {message.id} sent as {sent or 'no id'}")


def _body_and_media(p, name: str, verb: str, text: Optional[str], plain: bool,
                    image: Optional[str], file: Optional[str]) -> tuple:
    """The caption as it goes on the wire, what `sent.jsonl` records of the
    attachment, and the keywords that carry it to `p.send` (#1856).

    Checked here, before anything is marked or queued, so a bad path costs the
    caller one sentence and the chat nothing.
    """
    if not (image or file):
        return _wire(p, _text_from(text), plain), None, {}
    if not getattr(p, "sends_media", False):
        _refused(name, ValueError(f"co {name} {verb} cannot attach a picture or file yet "
                                  "(--image, --file); nothing was sent. Send the text alone"))
    try:
        attached = p.attachment(image=image, file=file)
    except ValueError as exc:
        _refused(name, exc)
    # With an attachment the caption is optional, and an omitted one is none:
    # reading stdin for it would hang a script that only sent a picture.
    body = _wire(p, text, plain) if text else ""
    return body, {key: attached[key] for key in ("kind", "path", "size")}, {"image": image, "file": file}


def handle_reply(name: str, message_id: str, text: Optional[str] = None, again: bool = False,
                 plain: bool = False, image: Optional[str] = None, file: Optional[str] = None,
                 mentions: Optional[list] = None) -> None:
    """Reply to a received message where it was asked. Prints the new id."""
    p = _configured(name, sends=True)
    inbox = Inbox(name)
    tagged = _mentions(p, name, mentions)
    message_id = _full_id(name, inbox, message_id)
    original = inbox.lookup(message_id)
    if original is None:
        errors.print(f"no message {message_id} in {inbox.received}. Next: co {name} log", style="red")
        sys.exit(1)
    if inbox.already_replied(message_id) and not again:
        errors.print(f"already replied to {message_id}; pass --again to reply once more", style="yellow")
        sys.exit(1)
    body, media, extra = _body_and_media(p, name, "reply", text, plain, image, file)
    extra.update(tagged)
    _mark_answering(p, inbox, original)
    try:
        sent = p.send(original.chat, body, reply_to=message_id, fresh=again,
                      plain=_as_it_stands(p, plain), **extra)
    except Exception as exc:
        inbox.record_sent(chat=original.chat, text=body, reply_to=message_id,
                          error=str(exc), by="reply", media=media)
        _refused(name, exc)
    inbox.record_sent(chat=original.chat, text=body, reply_to=message_id, provider_id=sent,
                      by="reply", media=media)
    inbox.done(message_id, by="reply")
    print(sent)


def _unsupported(p, name: str, verb: str,
                 endpoint: str = "PUT and DELETE on /im/v1/messages/<id>") -> None:
    """Say which provider cannot do this and what it would take, not "error".

    A verb that exists on `co whatsapp` and not on `co lark` has to say so in
    the terms the reader is in — otherwise the obvious reading of a bare
    failure is that the message id was wrong. A provider names its own
    endpoint in `unwired`; Feishu and Lark share the default, because a
    Telegram user told to look at /im/v1/messages is sent to the wrong docs.
    """
    where = (getattr(p, "unwired", None) or {}).get(verb) or \
        f"Feishu and Lark have the endpoint for it ({endpoint})"
    errors.print(
        f"co {name} {verb} is not implemented. WhatsApp is the only provider with it so far; "
        f"{where} and nobody has wired it up. Next: co {name} send",
        style="red")
    sys.exit(1)


def handle_edit(name: str, message_id: str, text: Optional[str] = None,
                plain: bool = False) -> None:
    """Replace the text of a message we sent. Prints the edit's id."""
    p = provider(name)
    if getattr(p, "edit", None) is None:
        _unsupported(p, name, "edit")
    p = _configured(name, sends=True, p=p)
    inbox = Inbox(name)
    message_id = _full_id(name, inbox, message_id, received=False, sent=True)
    original = inbox.lookup_sent(message_id)
    if original is None:
        # Deliberately not "no such message": we can only edit our own, so the
        # thing that is missing is a record of US sending it. Someone trying to
        # edit a message they received should be told that, not told to check
        # the id they read correctly off `log`.
        errors.print(f"{name} has no record of sending {message_id}. Only messages this account "
                     f"sent can be edited. Next: co {name} log", style="red")
        sys.exit(1)
    body = _wire(p, _text_from(text), plain)
    try:
        sent = p.edit(original["chat"], message_id, body, plain=True)
    except Exception as exc:
        _refused(name, exc)
    inbox.record_sent(chat=original["chat"], text=body, reply_to=original.get("reply_to"),
                      provider_id=sent, by=f"edit of {message_id}")
    print(sent)


def handle_delete(name: str, message_id: str) -> None:
    """Delete a message for everyone. Prints the deletion's id."""
    p = provider(name)
    if getattr(p, "revoke", None) is None:
        _unsupported(p, name, "delete")
    p = _configured(name, sends=True, p=p)
    inbox = Inbox(name)
    message_id = _full_id(name, inbox, message_id, sent=True)
    ours = inbox.lookup_sent(message_id)
    if ours is not None:
        chat, sender = ours["chat"], ""
    else:
        # Not ours: deleting somebody else's message is a group-admin action,
        # and WhatsApp needs to be told whose message it was.
        received = inbox.lookup(message_id)
        if received is None:
            errors.print(f"no message {message_id} in {inbox.received} or {inbox.sent}. "
                         f"Next: co {name} log", style="red")
            sys.exit(1)
        chat, sender = received.chat, received.sender
    try:
        sent = p.revoke(chat, message_id, sender=sender)
    except Exception as exc:
        _refused(name, exc)
    inbox.log(f"deleted {message_id} in {chat} as {sent or 'no id'}")
    print(sent)


def handle_group(name: str, phones: list, *, subject: str = "", chat: str = "") -> None:
    """Create a group (subject) or add to one (chat). One line per person.

    Asked to start a room for a new client, the answer used to be "a human has
    to create it on a phone, then add me" (#1617). The per-person lines are the
    point: WhatsApp calls the group a success while quietly leaving out anyone
    whose privacy settings forbid being added.
    """
    p = _configured(name, sends=True)
    try:
        result = p.create_group(subject, phones) if subject else p.add_to_group(chat, phones)
    except Exception as exc:
        errors.print(f"{exc}. A listener started before this version cannot do "
                     f"this; restart it. Next: co {name} listen", style="red")
        sys.exit(1)
    print(result["chat"])
    missing = 0
    for person in result["participants"]:
        added = person["outcome"] in ("added", "already in the group")
        missing += not added
        print(f"  {'✓' if added else '✗'} +{person['phone']}  {person['outcome']}")
    if result.get("invite_link"):
        print(f"  invite_link: {result['invite_link']}")
    what = f"created group {subject!r}" if subject else "added to group"
    Inbox(name).log(f"{what} {result['chat']}: {len(phones) - missing}/{len(phones)} in")
    print_tip(f"Next: co {name} send {result['chat']} \"<text>\"")
    if missing:
        sys.exit(1)


def handle_react(name: str, message_id: str, emoji: str) -> None:
    """React to any message — ours, or somebody else's. "" removes our reaction.

    The automatic SEEN/ANSWERING receipts only land on messages the bot will
    answer. In a group, people acknowledge each other with a 👍; the bot could
    only stay silent or send a whole message, which is louder than the moment
    deserves (#1633). Prints the reaction's id so a script can check it landed.
    """
    p = provider(name)
    if getattr(p, "react", None) is None:
        _unsupported(p, name, "react", "POST /im/v1/messages/<id>/reactions")
    p = _configured(name, sends=True, p=p)
    inbox = Inbox(name)
    message_id = _full_id(name, inbox, message_id, sent=True)
    ours = inbox.lookup_sent(message_id)
    if ours is not None:
        chat, sender, mine = ours["chat"], "", True
    else:
        received = inbox.lookup(message_id)
        if received is None:
            errors.print(f"no message {message_id} in {inbox.received} or {inbox.sent}. "
                         f"Next: co {name} log", style="red")
            sys.exit(1)
        chat, sender, mine = received.chat, received.sender, False
    try:
        sent = p.react(chat, message_id, emoji, sender=sender, mine=mine)
    except Exception as exc:
        _refused(name, exc)
    what = f"reacted {emoji}" if emoji else "removed our reaction"
    inbox.log(f"{what} on {message_id} in {chat} as {sent or 'no id'}")
    print(sent)


def handle_check(name: str) -> None:
    """Credentials, connectivity, listener, unread. Exit 3 on any problem."""
    p = provider(name)
    problems = p.check()
    for problem in problems:
        # A problem that names its next step says so on the Next line every
        # result ends with, not in the middle of the sentence before it.
        said, _, then = problem.partition(" Next: ")
        console.print(f"{style.error('✗')} {escape(said)}")
        if then:
            print_tip(f"Next: {then}")
    if problems:
        # A fix outside co (`pip install 'connectonion[whatsapp]'`) names no
        # co command; the step after it is to check again (#2008).
        if not any(" Next: " in problem for problem in problems):
            print_tip(f"Next: co {name} check")
        sys.exit(EXIT_CONFIG)
    inbox = Inbox(name)
    recovery_error = inbox.root / "recovery-error.txt"
    if recovery_error.exists():
        # The reason, not a category. "Check bot history permissions and
        # network" named no command and covered two unrelated causes, so a
        # reader could not tell a missing scope from a dropped connection
        # without opening the file themselves. The file's first line is the
        # platform's own sentence — print it.
        reason = recovery_error.read_text(encoding="utf-8").strip()
        first = reason.splitlines()[0] if reason else "no reason recorded"
        errors.print(f"History recovery is incomplete: {first}", style="red")

        # A missing scope is one click away, so say which click. The platform
        # names the scope it wanted in its own error; turning that into the
        # scan-to-enable link is the difference between "your bot lacks a
        # permission" and a thing the reader can do. Anything else — a dropped
        # connection, a revoked app — has no link, and gets the log instead.
        missing = _missing_scope(reason)
        if missing:
            from .feishu_auth import scan_to_enable_url

            app_id = p.app_id
            errors.print("The bot is missing a permission. This is a sensitive scope: it lets "
                         f"the app read every message in the groups it is in.", style="red")
            print(f"Open this, approve it, and the listener picks it up on its next retry:")
            print(scan_to_enable_url(name, app_id, tenant=[missing]))
            print_tip(f"Next: co {name} check")
        else:
            errors.print(f"The listener retains its checkpoint and retries. Details: {recovery_error}",
                         style="red")
            print_tip(f"Next: co {name} log")
        sys.exit(1)
    missed_live = inbox.root / "missed-live.txt"
    if missed_live.exists():
        # History found a message the bot received while this listener was
        # connected: another client on the same app took it (#2690). The
        # message itself is in the inbox now; the split is still there.
        errors.print(f"Last split delivery: {missed_live.read_text(encoding='utf-8').strip()}",
                     style="yellow")
        print_tip(f"Next: stop the other client using this app_id, then rm {missed_live}")
    pid = inbox.listener_pid()
    listener = f"listener pid {pid}" if pid else "no listener running (receive starts one)"
    console.print(f"{style.ok('✓')} {escape(name)} configured · {escape(listener)} · "
                  f"{style.count(len(inbox.unread()))} unread · {style.path(inbox.root)}")
    acting = getattr(p, "acting_as", None)
    if acting:
        # Which account a send goes out as: the bot, or the owner's own.
        console.print(f"  acting as {escape(acting())}")
    stale = version_line(name, inbox, pid, installed=installed_version()) if pid else ""
    if stale:
        errors.print(stale, style="yellow")
    # Slack: what works but could do more (read scopes, the search token).
    for line in getattr(p, "advice", list)():
        errors.print(line, style="yellow")
    _report_connection(name, inbox, pid)


def _report_connection(name: str, inbox: Inbox, pid) -> None:
    """What the listener says about its socket, which is the only thing that knows.

    This line used to read "reachable", inferred from a package being
    importable, a row in SQLite and a pid holding a lock — none of which is the
    network. A connection that had quietly stopped still got a green tick, which
    is the failure this whole release has been about, sitting inside the command
    people run to check for it.

    The listener's own record is only worth reading while that listener is
    alive: a `connected` left behind by a process that has since exited says
    what was true once, and reading it as current is how a stale file becomes a
    confident wrong answer.
    """
    if not pid:
        errors.print("not connected: no listener is running, so nothing is arriving.",
                     style="yellow")
        print_tip(f"Next: co {name} listen")
        sys.exit(EXIT_CONFIG)
    state = inbox.connection_state()
    if not state or state.get("pid") != pid:
        # An older listener's record, or one from before this was written. Say
        # that rather than guessing in either direction — and do not exit 3:
        # "I cannot tell" is not "it is broken", and a caller that stops on it
        # stops on a listener that may be perfectly healthy.
        errors.print(f"listener {pid} is running; it has not said whether its socket is up.",
                     style="dim")
        print_tip(f"Next: co {name} log")
        return
    if state.get("state") == "connected":
        account = state.get("account") or "unknown"
        console.print(f"{style.ok('✓')} connected as {escape(account)} since {escape(str(state.get('at', '?')))}")
        quiet = quiet_line(name, inbox, pid)
        if quiet:
            said, _, then = quiet.partition(" Next: ")
            errors.print(said, style="yellow")
            print_tip(f"Next: {then}")
            return
        print_tip(f"Next: co {name} receive")
        return
    errors.print(f"listener {pid} is running but {state.get('state', 'not connected')} "
                 f"since {state.get('at', '?')}"
                 + (f": {state['reason']}" if state.get("reason") else ""), style="yellow")
    print_tip(f"Next: co {name} log")
    sys.exit(EXIT_CONFIG)


def _saved_names(name: str):
    """jid -> the name the owner saved for it, for a provider that keeps contacts (#2964)."""
    return getattr(provider(name), "contact_name", lambda jid: "")


def _named(record: dict, saved) -> dict:
    """The record with the owner's saved name for its sender, and what it replies to.

    A message received before #3226 was stored without `reply_to`; the log adds
    it from `quoted` so an old reply reads like a new one.
    """
    from ...inbox.store import reply_line
    chosen = saved(record.get("sender", ""))
    line = "" if "reply_to" in record else reply_line(record.get("quoted"), record.get("kind") or "text")
    if not (chosen or line):
        return record
    named = {**record, **({"sender_name": chosen} if chosen else {})}
    if line:
        named = {key: value for pair in named.items() for key, value in
                 ([pair, ("reply_to", line)] if pair[0] == "text" else [pair])}
    return named


def handle_ls(name: str) -> None:
    """Unread messages, one per line: id, chat, sender, text. The sender is
    the saved contact name when the owner gave it one."""
    inbox = Inbox(name)
    saved = _saved_names(name)
    for message in inbox.list_messages():
        record = message.to_dict()
        text = " ".join(str(record.get("text", "")).split())
        sender = saved(record.get("sender", "")) or record.get("sender", "")
        print(f"{record['id']}\t{record['chat']}\t{sender}\t{text}")


def _handled_lines(inbox: Inbox) -> List[str]:
    """Who handled the last few messages, for `log`. Descriptive only: a
    record from before `by` existed shows `-`, and a malformed value never
    crashes the display."""
    lines = []
    for record in inbox.recent_records(inbox.sent, 5):
        lines.append(f"sent to {record.get('chat') or '-'}"
                     f" reply_to {record.get('reply_to') or '-'}"
                     f" by {record.get('by') or '-'}")
    for record in inbox.recent_records(inbox.completed, 5):
        lines.append(f"done {record.get('id') or '-'} by {record.get('by') or '-'}")
    return lines


def _since_to_iso(value: Optional[str]) -> Optional[str]:
    """`30d`, `2w`, or a date, as the timestamp the records are written with.

    The mail CLIs already parse exactly this spelling, and a second grammar for
    the same idea is how `7d` comes to mean two different things in one tool.
    """
    if not value:
        return None
    from .mail_window import parse_since

    try:
        return parse_since(value).strftime("%Y-%m-%dT%H:%M:%SZ")
    except ValueError as error:
        errors.print(str(error), style="red")
        sys.exit(2)


def handle_chats(name: str) -> None:
    """The conversations this inbox has seen, busiest last."""
    inbox = Inbox(name)
    rows = inbox.chats()
    if not rows:
        errors.print("no conversations yet — nothing has arrived in this inbox.", style="dim")
        print_tip(f"Next: co {name} listen")
        return
    saved = _saved_names(name)
    # A group row showed only its id (#2971); the name comes from the last `group ls`.
    if name == "whatsapp":
        from .whatsapp_commands import group_names
        titles = group_names()
    else:
        titles = {}
    for row in rows:
        who = saved(row["last_sender"]) or row["last_sender_name"] or row["last_sender"]
        if titles.get(row["chat"]):
            who = f"{titles[row['chat']]}: {who}"
        text = " ".join(str(row["last_text"]).split())[:60]
        # Plain print, not Rich: Rich expands \t into spaces, and `cut -f1` has
        # to give the chat id — the one thing every other verb needs and nothing
        # else prints. The same reason `ls` writes its rows this way.
        kind = row.get("chat_type") or ("group" if row["group"] else "direct")
        print(f"{row['chat']}\t{kind}\t"
              f"{row['messages']}\t{row['mentioned']}\t{row['last_at']}\t{who}\t{text}")
    if name == "whatsapp" and not titles and any(row["group"] for row in rows):
        print_tip("Groups show as ids until co whatsapp group ls has named them once.")
    print_tip(f"Next: co {name} log --chat <id>")


def handle_log(name: str, follow: bool = False, chat: Optional[str] = None,
               sender: Optional[str] = None, since: Optional[str] = None,
               last: Optional[int] = None) -> None:
    """Every message ever received; -f keeps printing new ones."""
    inbox = Inbox(name)
    saved = _saved_names(name)
    if chat or sender or since or last is not None:
        # A filtered read is a query, not a tail: it answers from the record and
        # stops, so `--follow` with a filter would mean two different things at
        # once.
        window = _since_to_iso(since)
        rows = [_named(record, saved) for record in inbox.history(chat=chat, since=window, ours=True)]
        if sender:
            rows = [r for r in rows if sender in (r.get("sender", ""), r.get("sender_name", ""))]
        for record in rows[max(0, len(rows) - last):] if last is not None else rows:
            print(json.dumps(record, ensure_ascii=False, separators=(",", ":")))
        return
    for line in _handled_lines(inbox):
        print(line)
    inbox.received.touch()
    with inbox.received.open("r", encoding="utf-8") as handle:
        while True:
            line = handle.readline()
            if line:
                sys.stdout.write(_named_line(line, saved))
                sys.stdout.flush()
                continue
            if not follow:
                return
            time.sleep(0.5)


def _named_line(line: str, saved) -> str:
    """A log line as written, or re-encoded with the saved name for its sender."""
    if not line.endswith("\n"):
        return line  # still being written; the next read has the rest
    try:
        record = json.loads(line)
    except ValueError:
        return line  # a torn line the store skips too; the tail shows it as it is
    named = _named(record, saved)
    return line if named is record else json.dumps(named, ensure_ascii=False,
                                                   separators=(",", ":")) + "\n"


def _caller_gate(p, name: str):
    """Who each sender is under this project's host.yaml trust, or None when nothing decides (#3340).

    A provider with channel identities (WhatsApp) is checked against the same
    lists and policy as a web caller of `co host`. Without a .co/host.yaml there
    is no policy, every sender reaches the command as before, and consume says so.
    """
    if not hasattr(p, "caller_identity"):
        return None
    from ...network.trust.channel import admits, channel_level, host_policy
    from ...project import project_co_dir
    co_dir = project_co_dir()
    if not (co_dir / "host.yaml").is_file():
        errors.print(f"no .co/host.yaml here: every {name} sender reaches the command, unchecked. "
                     f"Next: co init ./ to give it a trust policy", style="yellow", soft_wrap=True)
        return None
    policy = host_policy(co_dir)
    errors.print(f"trust from {co_dir / 'host.yaml'}: senders it does not admit are not answered. "
                 f"Admit one: co trust add {name}:+<phone>", style="dim", soft_wrap=True)

    def judge(message):
        identity = p.caller_identity(message.sender)
        level = channel_level(identity, p.chat_identity(message.chat), co_dir)
        return identity, level, admits(level, policy)
    return judge


def handle_consume(name: str, command: List[str], once: bool = False, workers: int = 1,
                   context: int = 0, no_reply: bool = False) -> None:
    """For each message: run COMMAND with the message on stdin, send its
    stdout back as the reply. Empty stdout or a non-zero exit sends nothing.

    `no_reply`: the command's stdout is printed here instead of sent, and the
    message is not marked in the chat. Always so for a read-only provider
    (GitHub), which has nowhere it may post an answer."""
    p = _configured(name)
    no_reply = no_reply or bool(getattr(p, "read_only", False))
    inbox = Inbox(name)
    if not command or shutil.which(command[0]) is None:
        # Found out now, before a message is taken. A typo used to claim the
        # message into cur/ and then traceback, one stranded message per
        # restart.
        errors.print(f"cannot run {command[0] if command else '(no command)'}: not found or not executable", style="red")
        sys.exit(2)
    _listener_or_exit(inbox)
    consumer = f"consume:{os.path.basename(command[0])}"
    gate = _caller_gate(p, name)

    def failed(message, why: str) -> None:
        # On stderr as well as in the log, while the loop carries on: the
        # SKILL tells a reader that consume reports its commands' failures
        # there, and a reply the platform refused used to be one log line
        # nobody watching the terminal would ever see. Raising leaves the
        # message taken, for the hourly sweep to offer again.
        errors.print(f"{message.id}: {why}. The message stays taken and comes back in an hour. "
                     f"Next: co {name} log", style="red", soft_wrap=True, highlight=False)
        raise RuntimeError(why)

    def answer(message) -> None:
        caller = {}
        if gate:
            identity, level, allowed = gate(message)
            if not allowed:
                inbox.log(f"consume: {message.id} from {identity or message.sender} is {level} "
                          f"under host.yaml trust; not answered")
                return
            caller = {"CO_CALLER_ADDRESS": identity, "CO_CALLER_TRUST": level}
        # Only this check says who the caller is: a CO_CALLER_TRUST=admin left in
        # consume's own environment must not reach a handler for a stranger.
        inherited = {key: value for key, value in os.environ.items() if not key.startswith("CO_CALLER_")}
        env = dict(
            inherited,
            CO_PROVIDER=name,
            CO_CHAT=message.chat,
            CO_THREAD=message.thread or "",
            CO_SENDER=message.sender,
            CO_MSG_ID=message.id,
            CO_CHAT_DIR=str(inbox.root / "chats" / message.chat),
            PYTHONIOENCODING="utf-8",
            **caller,
        )
        os.makedirs(env["CO_CHAT_DIR"], exist_ok=True)
        # Before the command, not before the send. Here the command *is* the
        # answering — a model can think for minutes — and that interval is the
        # one the chat cannot currently distinguish from the bot being down.
        # Marking after it would light up for the millisecond before the reply
        # lands, which is the same as not marking at all.
        if not no_reply:
            _mark_answering(p, inbox, message)
        run = subprocess.run(command, input=_with_context(inbox, message, context) + "\n",
                             capture_output=True, text=True, env=env,
                             # UTF-8 both ways, not the locale: on Windows that is
                             # cp1252, and Chinese replies arrived as "â€¢".
                             encoding="utf-8", errors="replace")
        # Returning finishes the message; raising leaves it in cur/ for the
        # sweep to offer again in an hour. So a command that failed, or a
        # reply the platform refused, raises: completing it here turned every
        # transient failure into an unanswered question. A command that exited
        # 0 with nothing to say returns, because silence is an answer.
        if run.returncode != 0:
            failed(message, f"command exited {run.returncode}: {run.stderr.strip()[:500]}")
        if no_reply:
            # Local: what the command said stays on this terminal, and the
            # message is finished by the exit code alone.
            sys.stdout.write(run.stdout)
            sys.stdout.flush()
            sys.stderr.write(run.stderr)
            inbox.log(f"consume: {message.id} handled locally; no reply sent")
            return
        if not run.stdout.strip():
            inbox.log(f"consume: nothing to say for {message.id}")
            return
        reply = run.stdout.rstrip("\n")
        try:
            sent = p.send(message.chat, _wire(p, reply, False), reply_to=message.id,
                          plain=_as_it_stands(p, False))
        except Exception as exc:
            inbox.record_sent(chat=message.chat, text=reply, reply_to=message.id,
                              error=str(exc), by=consumer)
            failed(message, f"reply failed: {exc}")
        inbox.record_sent(chat=message.chat, text=reply, reply_to=message.id,
                          provider_id=sent, by=consumer)

    try:
        # workers=1: a shell command written for this has always run one at a
        # time, and some of them are not safe to run twice at once. The lanes
        # still give it ordering, lease renewal and the give-up rule; anyone
        # who wants the parallelism asks for it with --workers.
        # Watched, not just started: the docs promise consume restarts a
        # listener that died, and it had only checked once, at the start.
        code = serve_with_listener(
            inbox, answer, workers=workers, once=once, by=consumer,
            say=lambda line: errors.print(line, style="red", soft_wrap=True, highlight=False))
    except KeyboardInterrupt:
        return
    if code is not None:
        sys.exit(EXIT_CONFIG if code == EXIT_CONFIG else 1)
