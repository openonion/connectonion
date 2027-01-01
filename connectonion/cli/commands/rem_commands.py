"""Experimental co rem inspection. No collection or provider startup on import."""

import json
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

import typer

from ...rem.files import MAP_DAYS
from . import rem_look
from .rem_help import NIGHT_STAGES, json_first, only_stage, show, spelled, verbatim
from .rem_output import render


def _upgrade_schedule_state(config, install, job):
    """Describe eligibility separately from the presence of scheduler files."""
    if not config.get("enabled"):
        reason = "disabled"
    elif config.get("channel") == "pinned" or config.get("pinned_version"):
        reason = "pinned"
    elif not install.get("supported"):
        reason = "unsupported install"
    elif job.get("scheduler") == "none":
        reason = "unsupported scheduler"
    elif not job.get("installed"):
        reason = "scheduler not installed"
    elif job.get("loaded") is True:
        return {"effective": True, "reason": "scheduler active"}
    elif job.get("loaded") is None:
        return {"effective": "unknown", "reason": "scheduler installed (loading not verified)"}
    else:
        reason = "scheduler not loaded"
    return {"effective": False, "reason": reason}


def _reconcile_upgrade_scheduler():
    """Install the independent upgrade job when an eligible reader has none."""
    from ...rem import auto_upgrade
    from ...rem.files import RemError

    config = auto_upgrade.read_upgrade_config()
    install = auto_upgrade.detect_install_method()
    scheduler = auto_upgrade.DailyUpgradeScheduler()
    state = _upgrade_schedule_state(config, install, scheduler.describe())
    if state["reason"] not in ("scheduler not installed", "scheduler not loaded"):
        return
    try:
        hour, minute = map(int, config["time"].split(":"))
        scheduler.install(hour=hour, minute=minute)
    except (RemError, OSError, ValueError, subprocess.SubprocessError) as error:
        # Installation may have written files before the service manager rejected it.
        try:
            scheduler.uninstall()
        except (RemError, OSError, subprocess.SubprocessError) as cleanup_error:
            rem_look.line(f"Could not clean up the upgrade scheduler: {cleanup_error}", err=True)
        rem_look.line(f"Could not install the auto-upgrade scheduler: {error}. Run co rem upgrade enable to retry.", err=True)


def _next(ctx, arguments):
    """The next command, spelled the way the user invoked this one.

    A thin wrapper (`remi status`) that forwards to `co rem` is only a product
    if the tips agree with it; a user told `co rem --root /long/path logs` has
    been handed the wiring. The wrapper names itself in CO_REM_PROGRAM and every
    Next line follows. The root is spelled out only when it is not the default,
    which is also what makes a tip short enough to copy.
    """
    from ...rem.migrate import program
    program = shlex.split(program())
    root = ctx.obj["root"]
    default = (Path.home() / ".co/rem").expanduser().resolve()
    location = [] if root == default else ["--root", str(root)]
    return shlex.join([*program, *location, *spelled(arguments)])


def _carry_over(ctx):
    """Bring a co wiki notebook, its schedule and wrapper variable over to co rem (#1932)."""
    from ...rem import migrate
    from ...rem.files import RemError
    root = ctx.obj["root"]
    lines = [migrate.old_program_notice()]
    try:
        if ctx.obj["default_root"]:
            lines.append(migrate.move_notebook(root))
        old = migrate.old_root() if ctx.obj["default_root"] else root
        if root.is_dir():
            lines.append(migrate.replace_schedule(root, old))
    except (RemError, OSError) as error:
        _emit(ctx, str(error), ["status"], failed=True)
    for line in filter(None, lines):
        rem_look.line(line, err=True)


def _absent_mail(selected, available, failed, sources, chosen_by_hand) -> dict:
    """Why each mailbox is not in this map, in the words of the fix it needs.

    Four states the init contract requires to stay apart, because each sends the
    user somewhere different: never connected (co auth), connected but switched
    off (subscribe), connected and asked for but it would not open (co auth
    status), and deliberately left out of this run by --mail. From inside the
    map they are one thing -- an absent client -- so the answer is assembled
    here, where the command already knows all four (#1616).
    """
    reasons = {}
    for kind, provider in (("gmail", "google"), ("outlook", "microsoft")):
        if kind in selected and kind not in failed:
            continue
        if kind in failed:
            reasons[kind] = (f"authorized but could not be opened ({failed[kind]}); not searched. "
                             f"Check access with co auth status")
        elif kind not in available:
            reasons[kind] = f"not connected; not searched. Connect it with co auth {provider}"
        elif sources.get(kind, {}).get("unsubscribed"):
            reasons[kind] = (f"unsubscribed by the user; not searched. "
                             f"Restore it with co rem subscribe {kind}")
        elif chosen_by_hand:
            reasons[kind] = "connected, left out of this run by --mail; not searched"
        else:
            reasons[kind] = "connected but not read this run; not searched"
    return reasons


def _owner_next(root, arguments):
    """Scheduled writing belongs to REM; private projects and held contacts need an owner request."""
    from ...rem.files import Notebook
    from ...rem.map import needs_review
    from ...rem.project_pages import private
    from ...rem.schedule import default_scheduler
    from ...rem.service import worker_state
    if arguments[:1] != ["investigate"] or not worker_state(root).get("enabled"):
        return arguments
    target = arguments[1] if len(arguments) > 1 else ""
    if target.startswith("people/") and target in needs_review(root):
        return arguments
    if target.startswith("projects/") and private(target, Notebook(root).read(target)):
        return arguments
    return ["status"] if default_scheduler(root).installed(root) else arguments


DRIVEN_NEXT = "End your turn: the co rem exec that started this task takes the next one."


def _emit(ctx, value, arguments, *, failed=False, draw=None, code=1):
    """Print a result and its Next line: styled in a terminal, the same words anywhere else.

    `draw` turns a result into markup of its own (status's card); any
    other result is `render`'s text with commands, counts and errors marked.
    """
    from ..style import next_line
    command = _next(ctx, _owner_next(ctx.obj["root"], arguments or ["status"]))
    driven = isinstance(value, dict) and value.get("driven") and arguments == ["next"]
    if driven:
        # A worker `co rem exec` runs has one task: a next of its own makes a task nobody drives (#3083).
        command = None
    if ctx.obj["json"]:
        typer.echo(json.dumps({"ok": not failed, "data": value, "next": command}, ensure_ascii=False))
    elif isinstance(value, dict) and value.get("outcome") == "busy":
        typer.echo(value["reason"])
        rem_look.say(next_line(command))
    elif draw and not isinstance(value, str) and (drawn := draw(value)) is not None:
        # A drawing may decline a result of another shape (sync's dry run) by
        # returning None; a failed result it draws ends on its Next line too.
        from .rem_output import printable
        rem_look.say(printable(drawn), hanging=True)
        tip = f"run {command} now (same turn)" if isinstance(value, dict) and value.get("same_turn") else command
        if isinstance(value, dict) and value.get("continuation"):
            tip += ". " + value["continuation"]
        rem_look.say(next_line(DRIVEN_NEXT if driven else tip))
    else:
        path, parent = [ctx.info_name or "status"], ctx.parent
        while parent is not None and parent.info_name not in (None, "rem") and parent.parent is not None:
            path.insert(0, parent.info_name)
            parent = parent.parent
        text = render(value, " ".join(path), failed=failed)
        rem_look.say(rem_look.result(text, titled=not isinstance(value, str)), err=failed, plain=text)
        rem_look.say(next_line(command), err=failed)
    if failed:
        raise typer.Exit(code)


# The pages this process wrote, in order: what a Ctrl-C summary names (#2008).
# `_logged` adds to it; each command starts it empty.
_WRITTEN: list = []


def _stopped() -> str:
    """One line for a run stopped with Ctrl-C: what it wrote before the stop (#2008).

    1.9.0a5 stopped with no summary and no Next line; what was written is kept,
    and naming the pages makes that visible.
    """
    written = list(dict.fromkeys(_WRITTEN))
    if not written:
        return "Stopped: nothing was written before the stop."
    return (f"Stopped: {len(written)} page{'s' if len(written) != 1 else ''} written before the stop "
            f"({', '.join(written)}), and kept.")


def _interrupted(ctx, resume, data=None):
    """Say what a stopped run wrote and what continues it, then exit 130 (#2008)."""
    value = ({**(data or {}), "stopped": True, "written": list(dict.fromkeys(_WRITTEN))}
             if ctx.obj["json"] else _stopped())
    _emit(ctx, value, resume)
    raise typer.Exit(130)


def _file_error(error) -> str:
    """What failed, and on which file when it is known (2026-11-12).

    A PNG read as a research capture raised UnicodeDecodeError and was reported
    as "Cannot read or write", which sent the owner hunting a permission problem.
    """
    from ...rem.files import RemError
    if isinstance(error, RemError):
        return str(error)
    if isinstance(error, OSError):
        return f"Cannot access file or folder: {error}"
    if isinstance(error, UnicodeDecodeError):
        where = _decoding(error.__traceback__)
        return (f"{where or 'A co rem file'} is not UTF-8 text ({error.reason} at position {error.start}); "
                "it was read, so this is not a permission problem")
    return f"Cannot write co rem text: {error}"


def _decoding(trace):
    """The path a failed Path.read_text was reading, from its own frame; None when not a read_text."""
    from pathlib import PurePath
    while trace:
        frame = trace.tb_frame
        if frame.f_code.co_name == "read_text" and isinstance(frame.f_locals.get("self"), PurePath):
            return frame.f_locals["self"]
        trace = trace.tb_next
    return None


def _map_devices(ctx, root, source: str, dry_run: bool):
    """Preview or map local and SSH device evidence."""
    from ...rem.devices import map_devices
    from ...rem.files import Notebook, RemError, maintenance_lock
    if source:
        raise RemError("Device discovery uses local files. Run co rem map devices without --source")
    if dry_run:
        rows = map_devices(Notebook(root), dry_run=True)
    else:
        with maintenance_lock(root):
            rows = map_devices(Notebook(root))
    local = next((row for row in rows if row["source"] == "local"), None)
    record = next((row["record"] for row in rows if row["record"]), "")
    follow = ["map", "devices"] if dry_run else (["show", record] if record else ["init"])
    if ctx.obj["json"]:
        return {"record": local["record"] if local else "", "written": bool(local and local["written"] and not dry_run),
                "dry_run": dry_run, "devices": rows}, follow
    if not rows:
        return "No local or SSH device evidence found.", follow
    lines = []
    for row in rows:
        if row.get("ambiguous"):
            lines.append(f"{row['name']}: several existing devices match ({', '.join(row['ambiguous'])})")
            continue
        changed = row["written"] or row["policy_written"]
        said = ("would write" if dry_run else "written") if changed else "already up to date"
        lines.append(f"{row['record']}: {said} ({row['source']})")
    return "\n".join(lines), follow


def _map_summary(report: dict, dry_run: bool) -> str:
    """`co rem map` in words: per source and kind, each count with its own names; names on the owner's terminal.

    The names follow the count they belong to: a release check once read "not worth a page 10: <15 names>" as the
    skipped contacts when they were the created ones (#3339)."""
    verb = "would create" if dry_run else "created"
    named = lambda rows: ", ".join(names[:20]) + (" …" if len(names) > 20 else "") if (names := [  # noqa: E731
        row["name"] if isinstance(row, dict) else str(row) for row in rows]) else ""
    lines, made = [], []
    for name, kinds in report.items():
        for kind, out in kinds.items():
            created = named(out["create"])
            lines.append(f"{name} · {kind}: {verb} {len(out['create'])}" + (f": {created}" if created else ""))
            merged = named(out["merge"])
            rest = [f"merged {len(out['merge'])}" + (f" ({merged})" if merged else ""),
                    f"already there {out['known']}", f"not worth a page {out['skip']}"]
            if out.get("not_person"):
                rest.append(f"not a person by your mark {out['not_person']}")
            if out.get("retitled"):
                rest.append(("would retitle" if dry_run else "retitled") + f" {len(out['retitled'])} pages named only by punctuation")
            lines.append("  " + " · ".join(rest))
            if out["create"] and kind == "people":
                made.append(name)
    from ...rem.onboard import coverage, sync_hint
    for kinds in report.values():
        for out in kinds.values():
            if found := coverage(out):
                lines.append(found)   # the address book against the chats found (#3347)
    hint = next((h for kinds in report.values() for out in kinds.values() if (h := sync_hint(out))), "")
    if hint:
        lines.append(hint)  # once: few of the owner's WeChat friends have chats on this Mac (#3347)
    if dry_run:
        lines.append("Dry run: nothing was written.")
    elif made:
        # Next stays `status` while the schedule writes (_owner_next); the line says what happens to the new pages.
        lines.append(f"New pages are first in the queue; the night investigates them. Now instead: "
                     f"co rem investigate people --source {made[0]} --new")
    return "\n".join(lines) or "No enabled source yields that kind."


def _new_page(root, kind, name, *, handle=(), path=(), domain=(), person=(), email=""):
    """(record, created) for a subject the map did not find: its page with every section Unknown. An existing page is left alone."""
    from ...rem.files import Notebook, RemError
    slug = re.sub(r"[^a-z0-9一-鿿]+", "-", name.lower()).strip("-") or "page"
    notebook = Notebook(root)
    if kind == "person":
        return f"people/{slug}.md", notebook.stub_person(f"people/{slug}.md", name, handle, email=email)
    if kind == "project":
        return f"projects/{slug}.md", notebook.stub_project(f"projects/{slug}.md", name, path)
    if kind == "org":
        return f"orgs/{slug}.md", notebook.stub_org(f"orgs/{slug}.md", name, domain, people=person)
    raise RemError("A page made by hand is a person, an org or a project")


def _handle(ctx, operation, recovery, *, retry=None, draw=None, resume=None):
    """Run a command's operation and print its result; `resume` is the Next line after Ctrl-C."""
    from ...rem.files import RemError

    _WRITTEN.clear()
    preparation_error = response = None
    try:
        response = operation(ctx.obj["root"])
        value, arguments = response[:2]
        failed = response[2] if len(response) > 2 else False
    except KeyboardInterrupt:
        _interrupted(ctx, resume or retry or recovery)
    except (RemError, OSError, UnicodeError) as error:
        preparation_error = error
        message = _file_error(error)
        # An error that says what to run is the Next line too. `sync` before
        # `start` said "run co rem start" and then printed "Next: co rem logs".
        named = re.search(r"`co rem ([^`<>]+)`", message)
        next_step = (shlex.split(named.group(1)) if named else
                     retry if retry and getattr(error, "_rem_retry_page", False) else recovery)
        # A usage refusal (a kind the source doesn't yield) exits 2, like any wrong usage; other failures 1.
        _emit(ctx, message, next_step, failed=True, code=getattr(error, "exit_code", 1))
        return
    finally:
        # The scheduled turn's receipt is decided from what its own commands report.
        if ctx.info_name == "next":
            from ...rem.codex_exec import record_preparation
            record_preparation(ctx.obj["root"], preparation_error or sys.exc_info()[1], response and response[0])
        elif ctx.info_name == "submit" and response:
            from ...rem.codex_exec import record_submission
            record_submission(ctx.obj["root"], response[0])
    _emit(ctx, value, arguments, failed=failed, draw=draw)


def _card(ctx, verbose=False, show_private=False):
    """How status draws its result: a small status card, internals only with --verbose (#1996)."""
    from .rem_status import card
    return lambda value: card(ctx.obj["root"], value, lambda arguments: _next(ctx, arguments), verbose=verbose,
                                   show_private=show_private)


def _moved(ctx, old: str, new: list):
    """An old name still works, and says what it is called now (#1656)."""
    rem_look.line(f"`co rem {old}` is now `{_next(ctx, new)}`; the old name remains a compatibility alias.", err=True)


# What a queue weighs each kind of page by; a skill has no weight, so no unit ("0 s" in 1.9.2b3).
UNITS = {"people": ("mail",), "projects": ("session",), "orgs": ("person", "people")}


def _queued(row: dict) -> str:
    """One line of `investigate CATEGORY --list`: the page, its weight, when it was last investigated."""
    from .rem_people import counted
    unit = UNITS.get(row["path"].split("/")[0])
    return (f"{row['path']}  (" + (f"{counted(row['weight'], *unit)}, " if unit else "")
            + (f"investigated {row['last_investigated']}" if row["last_investigated"] else "not investigated")
            + (", skipped: this week" if row["recent"] else "") + ")")


def _by_stage(chars, phase: str) -> dict:
    """{stage: chars}: a runner outcome carries one number, an investigation a table."""
    return chars if isinstance(chars, dict) else {phase: chars} if chars else {}


def _history_progress(done: int, total: int) -> None:
    rem_look.line(f"Codex history: {done:,} of {total:,} checked", err=True)


def _logged(root, record, phase, call, quiet=False):
    """Run one investigation and keep a run record of it, whatever happens.

    Investigations are co rem's most expensive calls and `co rem logs` did
    not list a single one: on a notebook with a dozen investigated pages it
    said "No runs recorded". A manual run is not charged to the background
    daily cap (runner_attempts stays 0), but its usage counts in logs --usage.
    """
    import uuid
    from ...rem.config import read_config
    from ...rem.files import state_path, write_json
    from ...rem.runner import RunFailed
    from ...rem.service import now
    from ...rem import quota
    from ...rem.investigate import NothingFound, NothingNew
    from ...rem.service import abandon_stale_runs, running_marker
    from ...rem.inquiry import stage_config
    from ...rem.runner import worker_effort
    # The model and effort its turns run at: investigation's level (#3099), which the
    # weekly budget charges by. It said the notebook's level-3 model and no effort.
    config = stage_config(root, read_config(root), "investigate")
    abandon_stale_runs(root)
    # Manual investigation counts toward the weekly budget like the round (#1842).
    run = {"id": "run_" + uuid.uuid4().hex, "started_at": now().isoformat(), "phase": phase,
           "record": record, "harness": config["runner"], "model": config["model"],
           "speed": config["speed"], "effort": worker_effort(config), "outcome": "running",
           "runner_attempts": 0, "usage": None, "changed": [], "sources": [], "items": 0,
           "quota": {"before": quota.read(config)}, **running_marker()}
    path = state_path(root, f"runs/{run['id']}.json")
    write_json(path, run)
    from .rem_output import Turn
    turn = Turn({"investigate me": "Writing your page…", "projects write": f"Writing {record}…",
                 "enrich": f"Enriching {record}…", "muse": f"Musing on {record}…"}
                .get(phase, f"Investigating {record}…"), quiet=quiet)

    # Where the time went, stage by stage: a one-day investigation took 8
    # minutes and the record could not say whether it was gathering, the
    # model or validation (#2002, #2016).
    open_stage = {"name": None, "at": None}

    def close_stage(at):
        if open_stage["name"]:
            seconds = run.setdefault("stage_seconds", {})
            seconds[open_stage["name"]] = round(seconds.get(open_stage["name"], 0)
                                                + (at - open_stage["at"]).total_seconds(), 1)

    def update(stage, processed=None, total=None, usage=None):
        moment = now()
        # "gathering codex sessions: 40 scanned" is one stage at a count, not a
        # stage of its own: keyed on the full text, a record had 47–51 (#2030).
        name = re.sub(r":\s*[\d,]+\b.*$", "", stage)
        if name != open_stage["name"]:
            close_stage(moment)
            open_stage.update(name=name, at=moment)
        run["stage"] = stage
        run["stage_updated_at"] = moment.isoformat()
        if processed is not None:
            run["stage_processed"] = processed
        else:
            run.pop("stage_processed", None)
        if total is not None:
            run["stage_total"] = total
        else:
            run.pop("stage_total", None)
        if usage is not None:
            run["usage"] = usage
        write_json(path, run)
        detail = f" ({processed}/{total})" if processed is not None and total is not None else ""
        turn.stage(f"{stage}{detail}")

    from ...rem.files import Notebook
    from ...rem.page_runs import added_counts
    book = Notebook(root)
    before = {record: book.read(record)} if book.exists(record) else {}
    try:
        with turn:
            result = call(update)
        run["added_lines"] = added_counts(book, before, [record] if record in (result.get("changed") or []) else [])
        run.update(outcome="completed", usage=result.get("usage"), usage_by_stage=result.get("usage_by_stage") or {},
                   changed=result.get("changed") or [], items=result.get("items", 0),
                   chars_in=result.get("chars_gathered") or 0, coverage=result.get("coverage") or [],
                   instructions_chars=_by_stage(result.get("instructions_chars"), phase),
                   evidence=result.get("evidence") or [], report=result.get("report") or "",
                   **{key: result[key] for key in ("hedged_lines", "rounds", "refused_rounds") if result.get(key)})
        run.update({key: result[key] for key in ("mode", "feedback_items", "feedback_deferred") if key in result})
        if result.get("quick"):
            run["quick"] = True
        _WRITTEN.append(record)
        # Said, not left to the record: an accepted page had no outcome line (#2044).
        if not quiet:
            rem_look.step(f"Updated {record}: accepted, {len(run['changed'])} page"
                          f"{'' if len(run['changed']) == 1 else 's'} changed")
        return result
    except BaseException as error:
        run.update(outcome=("refused" if isinstance(error, RunFailed) and "rejected" in str(error) else
                            "nothing_new" if isinstance(error, NothingNew) else
                            "nothing_found" if isinstance(error, NothingFound) else
                            "interrupted" if isinstance(error, KeyboardInterrupt) else "failed"),
                   error=str(error)[:1000], usage=getattr(error, "usage", None) or run.get("usage"))
        if isinstance(error, KeyboardInterrupt):
            raise
        from ...rem.files import RemError
        if isinstance(error, RemError):
            error._rem_retry_page = True
            raise
        # Where it broke, for co rem logs: a UnicodeDecodeError on a real project
        # page (2026-10-15) said only its type, and nothing could find the file.
        import traceback
        run["traceback"] = "".join(traceback.format_exception(error))[-4000:]
        failure = RemError(f"Investigation could not finish ({type(error).__name__}); "
                            "check co rem logs and retry this page")
        failure._rem_retry_page = True
        raise failure from error
    finally:
        close_stage(now())
        open_stage["name"] = None
        run["finished_at"] = now().isoformat()
        run["quota"]["after"] = quota.read(config)
        from datetime import datetime
        run["seconds"] = round((datetime.fromisoformat(run["finished_at"])
                                - datetime.fromisoformat(run["started_at"])).total_seconds(), 1)
        write_json(path, run)


def _investigation_pages(notebook):
    return [path for path in notebook.list()
            if path.startswith(("people/", "projects/", "orgs/", "skills/catalog/", "knowledge/"))
            and path != "skills/catalog/index.md"]


def _resolve_page(notebook, selector, *, next_args=("list",)):
    from ...rem.files import RemError
    from ...rem.merge import aliases, resolve
    pages = _investigation_pages(notebook)
    # A page merged into another (#1974) answers to its old record and stem.
    table = aliases(notebook.root)
    selector = resolve(notebook.root, selector)
    if selector in notebook.list():
        return selector
    candidate = notebook.root / selector
    if selector.endswith(".md") and (candidate.exists() or candidate.is_symlink()):
        # A file that is there but is not a page (a symlink, over 1 MB, not
        # UTF-8, hidden): say why, as show does, not "No page matches".
        notebook.read(selector)
    people = {person["path"]: person for person in notebook.people()}
    named_people = {person["path"] for person in notebook.find_people(selector)}
    old_matches = {resolve(notebook.root, old) for old in table if Path(old).stem == selector}
    matches = [path for path in pages if path in old_matches]
    for path in pages:
        text = notebook.read(path)
        title = next((line[2:].strip() for line in text.splitlines()
                      if line.startswith("# ")), "")
        person = people.get(path, {})
        # `projects/orchard` for projects/orchard-0a1b2c3d4e.md: the listing shows the id, nobody types it (#1989).
        slug = re.sub(r"-[0-9a-f]{10}$", "", path.removesuffix(".md"))
        names = [title, Path(path).stem, slug, *person.get("emails", []), *person.get("aliases", [])]
        if path.startswith('knowledge/'):
            from ...rem.topic_map import topic_aliases
            names += topic_aliases(text)
        if path.startswith("projects/"):
            from ...rem.investigate import project_paths
            names += [Path(folder).name for folder in project_paths(text)]
        if (path in named_people or selector.casefold() in [name.casefold() for name in names]) and path not in matches:
            matches.append(path)
    if len(matches) == 1:
        return matches[0]
    if matches:
        rows = [path + "  " + ", ".join(people.get(path, {}).get("emails", [])) for path in matches]
        raise RemError(f'More than one page matches "{selector}". Use an exact path:\n' + "\n".join(rows))
    raise RemError(f'No page matches "{selector}" in people, projects, orgs, skills or topics. '
                   f'Search names and paths with `co rem {shlex.join(spelled(next_args))}`.')


def _owner_page(root) -> str:
    from ...rem.files import RemError, read_json, state_path
    page = (read_json(state_path(root, "map.json"), {}).get("owner") or {}).get("record")
    if not page:
        raise RemError("No page for you yet: init makes it from a connected mailbox or from your "
                       "name. Run `co rem init --name \"Your Name\"`")
    return page


def _in_editor(record: str, text: str, save):
    """Open the page in the owner's editor and `save` what they leave. A version that can't be saved is kept."""
    import os
    import tempfile
    from ...rem.files import RemError
    windows = os.name == "nt"
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or ("notepad" if windows else "vi")
    draft = Path(tempfile.mkdtemp(prefix="co-rem-")) / Path(record).name
    draft.write_bytes(text.encode("utf-8"))
    try:
        ended = subprocess.run([*(part.strip('"') for part in shlex.split(editor, posix=not windows)), str(draft)]).returncode
    except OSError as error:
        raise RemError(f"Could not open the editor {editor!r} ({error.strerror}). Set EDITOR, or give the new text "
                       "with --body-file FILE") from error
    if ended:
        raise RemError(f"The editor ended with an error, so {record} was not changed. What you wrote is in {draft}")
    try:
        saved = save(draft.read_text(encoding="utf-8"))
    except (RemError, UnicodeError) as error:
        raise RemError(f"{error}. What you wrote is in {draft}") from error
    draft.unlink()
    draft.parent.rmdir()
    return saved


def _interactive() -> bool:
    """Someone at a terminal, who can read what is about to be spent and press Ctrl-C."""
    import sys
    return sys.stdin.isatty() and sys.stdout.isatty()


def _mail_clients(root, *, mail=()):
    """Investigating is an explicit request, so any mailbox this machine can
    already read is read, whether or not background sync is subscribed to it --
    `init` read the same mailboxes to build the map. Only a mailbox the user
    explicitly unsubscribed is left alone. Init's --mail limits this run's clients."""
    from ...rem.service import mail_available, mail_client, subscriptions
    sources = subscriptions(root)
    return {kind: mail_client(kind, attachments=True) for kind in ("outlook", "gmail")
            if (not mail or kind in mail) and mail_available(kind) and not sources.get(kind, {}).get("unsubscribed")}


def _mail_progress(kind, stop, count):
    rem_look.line(f"  {kind}: to {stop:%Y-%m-%d}, {count} mails", err=True)


def _investigate_me(root, *, days, quick, handle=(), quiet=False, rounds=None, mail=()):
    """The owner's page from what they sent: `investigate me`, and init's last step (#1943)."""
    from ...rem.files import Notebook, RemError, read_json, state_path
    from ...rem.investigate import investigate
    from ...rem.service import subscriptions
    owner = read_json(state_path(root, "map.json"), {}).get("owner") or {}
    if not owner.get("record"):
        raise RemError("No page for you yet: init makes it from a connected mailbox or from your "
                        "name. Run `co rem init --name \"Your Name\"`")
    record = owner["record"]
    if not owner.get("addresses") and not handle:
        # A page made from --name alone has no address to find your own
        # mail by, and investigating it would run a model on nothing.
        raise RemError(f"Your page {record} has no mail address yet, and investigate me reads what "
                        "you sent. Connect a mailbox with co auth google or co auth microsoft; "
                        "background updates prepare your page after sign-in.")
    title = next((line[2:].strip() for line in Notebook(root).read(record).splitlines()
                  if line.startswith("# ")),
                 "Account owner")
    result = _logged(root, record, "investigate me", lambda update: investigate(
        root, record, title, [*owner.get("addresses", []), *handle], days=days or 30,
        clients=_mail_clients(root, mail=mail), subscriptions=subscriptions(root), progress=_mail_progress,
        sent_only=True, stage_progress=update, quick=quick, rounds=rounds), quiet=quiet)
    return result, record


def _first_page_skipped(ctx, root, result, *, want, problem, fix, retry, init, runner="") -> str:
    """Why init does not go on to write the owner's page, in one line, or ''.

    The owner decided (#1943) that investigating "me" starts by itself, so a
    first run needs no second command to discover. It does not start when it
    cannot succeed (no runner, no address of yours), when it would pay twice (the
    page is already written), or when --no-investigate was explicitly requested.
    """
    from ...rem.files import Notebook
    owner = result.get("owner") or {}
    if not owner.get("record") or not owner.get("addresses"):
        return ("Your page was not written: no mailbox gave an address of yours, and it is written from "
                "what you sent. Connect one with co auth google or co auth microsoft; "
                "background updates prepare your page after sign-in.")
    if want is False or problem:
        return f"Your page was not written: {_spending_skipped(ctx, want=want, problem=problem, fix=fix, runner=runner)} " \
               "Background updates can write it when enabled."
    book = Notebook(root)
    status = next((line for line in book.read(owner["record"]).splitlines()
                   if line.startswith("Investigation:")), "") if book.exists(owner["record"]) else ""
    if status and "not investigated" not in status:
        return "Your page was already written; scheduled runs handle refreshes. Nothing spent."
    shared = _spending_skipped(ctx, want=want, problem=problem, fix=fix, runner=runner)
    return f"Your page was not written: {shared} Background updates can write it when enabled." if shared else ""


def _spending_skipped(ctx, *, want, problem, fix, runner="") -> str:
    """Why init spends nothing on a model after the map, or ''.

    The same rules for the owner's page and the rest of the first run: an
    explicit map-only request, or a runner that cannot run. When the runner
    cannot run, name it and how to switch (#2444): "Codex is not installed"
    alone left people who expected Claude Code unsure what was configured.
    """
    if want is False:
        return "--no-investigate was given."
    if problem:
        named = f"{problem} (configured runner: {runner})" if runner else problem
        line = f"{named}; fix it with {fix}."
        switch = {"codex": ["config", "set", "runner", "claude-code"],
                  "claude-code": ["config", "set", "runner", "codex"],
                  "antigravity": ["config", "set", "runner", "codex"],
                  "coai": ["config", "set", "runner", "codex"]}.get(runner)
        if switch:
            line += f" Or switch with {_next(ctx, switch)}."
        return line
    return ""


def _investigate_page(root, notebook, record, *, handle=(), days=None, eval_dir=(), progress=None,
                      quiet=False, retry_refused=False, rounds=None, mail=(), mode=""):
    """One page of `co rem investigate PAGE|CATEGORY`, and of the first run's organisations."""
    from ...rem import investigate as rem_investigate
    from ...rem.files import RemError
    from ...rem.service import subscriptions
    if record.startswith("skills/"):
        if retry_refused:
            raise RemError("--retry-refused applies to people, projects and orgs pages")
        from ...rem.skill_runs import investigate_skill_page
        return _logged(root, record, "investigate", lambda update: investigate_skill_page(
            root, record, eval_dir or [Path.home() / ".co/evals"]), quiet=quiet)
    if eval_dir:
        raise RemError("--eval-dir applies only to skills pages")
    text = notebook.read(record)
    title, handles = rem_investigate.page_handles(notebook, record, handle)
    clients = _mail_clients(root, mail=mail)
    if record.startswith("projects/"):
        clients = {kind: client for kind, client in clients.items() if handle}
    skipped = "" if clients or not record.startswith("projects/") else \
        "not read for a project page; name its mail with --handle"
    return _logged(root, record, "investigate", lambda update: rem_investigate.investigate(
        root, record, title, handles, days=days or rem_investigate.window_since(text, root=root), clients=clients,
        subscriptions=subscriptions(root), progress=progress, mail_skipped=skipped,
        stage_progress=update, retry_refused=retry_refused, rounds=rounds, mode=mode), quiet=quiet)


def _page_steps(root, record, *, enrich=False, insights=False, rewrite=False, handle=(), days=None, eval_dir=(),
                progress=None, retry_refused=False, quiet=False):
    """`co rem investigate PAGE`: write or append, then enrich, then study for insights, each if asked (#3105, #4165).

    The page before the run is kept for --undo; a rewrite that lost a quote or a
    source is held as a draft and the page put back. The later steps run even when there was nothing new to
    append: following a page's leads or thinking it through needs no new mail."""
    from ...rem import page_versions
    from ...rem.files import Notebook, RemError
    from ...rem.investigate import NothingFound
    notebook = Notebook(root)
    if rewrite and (enrich or insights):
        step = "--enrich" if enrich else "--insights"
        raise RemError(f"--rewrite works alone; run it first, then co rem investigate {record} {step}")
    if rewrite and not record.startswith(("people/", "orgs/", "projects/")):
        raise RemError("--rewrite applies to people, orgs and projects pages")
    before = notebook.read(record)
    try:
        # The owner naming a page is the retry: the refusal ledger is for
        # scheduled runs, and made them add --retry-refused to their own request.
        result = _investigate_page(root, notebook, record, handle=handle, days=days, eval_dir=eval_dir,
                                   progress=progress, quiet=quiet, mode="rewrite" if rewrite else "",
                                   retry_refused=retry_refused or not record.startswith("skills/"))
    except NothingFound as nothing:
        # Nothing new is a finished run, not a failure: it read every source and
        # made no model call. It printed "Error:", exited 1 and told the user to
        # run the same command again (#2034). The later steps have sources of their
        # own (the saved archive, the page and its links), so they run after either.
        from ...rem.investigate import NothingNew
        if not (enrich or insights):
            if isinstance(nothing, NothingNew):
                return str(nothing)
            raise
        result = {"record": record, "investigate": str(nothing), "changed": []}
    if rewrite:
        result["rewrite"] = page_versions.settle_rewrite(root, record, before)
        return result
    try:
        if enrich:
            result["enrich"] = _step_result(_depth_stage(root, record, "enrich", quiet=quiet), "leads")
        if insights:
            result["insights"] = _step_result(_depth_stage(root, record, "muse", quiet=quiet), "result")
    finally:
        # A later step that fails leaves what the earlier ones saved, so --undo must still reach it.
        page_versions.keep_previous(root, record, before, notebook.read(record))
    return result


def _step_result(found, report):
    """What one step did to the page, as `investigate` prints it."""
    return {"changed": "yes" if found["changed"] else "no",
            "page_chars": "{:,} -> {:,}".format(*found["page_chars"]), report: found["report"]}


def _depth_stage(root, record, name, *, quiet=True):
    from ...rem import muse as muse_module
    function = muse_module.enrich if name == "enrich" else muse_module.muse
    return _logged(root, record, name, lambda update: function(root, record, stage_progress=update), quiet=quiet)


# The first run investigates the owner and every eligible mapped page. The
# configured weekly budget is an advisory target here; explicit --first-*
# flags cap a kind for a trial.
# Three rounds per page saved $11.37 to $8.87 in real first runs (2026-10-09).
FIRST_RUN_ROUNDS = 3    # parts read in full per page; the rest stay searchable in files


def _capped(rows: list, cap) -> list:
    return rows if cap is None else rows[:cap]


def _first_people_rows(root, cap, recent_days: int) -> list[dict]:
    """Eligible people in queue order, recent first; automated and own addresses excluded."""
    from ...rem.people_pages import queue
    return _capped(queue(root, recent_days=recent_days), cap)


def _first_project_rows(root, cap, *, sessions=None) -> list[dict]:
    """Unwritten messages, then mapped projects with readable local evidence."""
    from ...rem.files import Notebook
    from ...rem.investigate import project_file_inventory
    from ...rem.project_material import extract
    from ...rem.project_pages import queue
    from ...rem.queue import order
    from ...rem.service import subscriptions
    # The map just extracted its full window and filed attributed folders.
    # Read only new messages; the project count already shown stays fixed.
    extract(root, subscriptions(root), create_pages=False, sessions=sessions)
    rows = queue(root)
    selected = {row['record'] for row in rows}
    notebook = Notebook(root)
    for row in order(root, 'projects'):
        record = row['path']
        if record in selected or row['last_investigated']:
            continue
        page = notebook.read(record)
        if project_file_inventory(page):
            rows.append({'record': record, 'mode': 'full', 'recent': False,
                         'new_messages': 0, 'chars': len(page), 'left_out': 0})
    return _capped(rows, cap)


def _first_org_rows(root, cap) -> list[dict]:
    """Every pending mapped organisation, most relevant first."""
    from ...rem.queue import order
    rows = [row for row in order(root, "orgs") if not row["recent"]]
    return _capped(rows, cap)


def _in_parallel(jobs, *, workers, gate, done, spent=lambda error: ""):
    """Run `jobs` with up to `workers` at once; `gate()` says why not to start the next, or ''.

    A refused or failed page does not stop the others. `done(job, outcome)` is
    called in this thread as each one finishes; the jobs it returns join the
    end of the queue. `spent(error)` says who ran out of quota, or ''; that stops the
    queue at this page. Returns (outcomes, stopped).
    """
    from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

    from ...rem.files import RemError
    pending, running, outcomes, stopped = list(jobs), {}, [], ""
    pool = ThreadPoolExecutor(max_workers=workers)
    try:
        while pending or running:
            while pending and len(running) < workers and not stopped:
                stopped = gate()
                if not stopped:
                    job = pending.pop(0)
                    running[pool.submit(job["run"])] = job
            if not running:
                break
            finished, _ = wait(running, return_when=FIRST_COMPLETED)
            for future in finished:
                job, error = running.pop(future), future.exception()
                if error is not None and not isinstance(error, RemError):
                    raise error
                if error is not None:
                    from ...rem.investigate import NothingFound
                    from ...rem.runner import model_denial
                    if model_denial(error):
                        stopped = "The selected model denied access; sign in or choose an available model"
                outcome = {"page": job["record"], "mode": job["mode"], "outcome": "accepted"} if error is None else {
                    "page": job["record"], "mode": job["mode"], "why": str(error)[:300],
                    "outcome": "refused" if "rejected" in str(error) else
                               "nothing_new" if isinstance(error, NothingFound) else "failed"}
                if outcome["outcome"] == "failed" and not stopped and (who := spent(error)):
                    stopped = f"{who} ran out of quota"
                    outcome["quota"] = True
                if outcome["outcome"] == "failed" and not stopped and not job.get("retried"):
                    # A timeout or a dropped connection under load (1.9.2b2 lost three
                    # pages so): once more, behind the pages still waiting.
                    pending.append({**job, "retried": True})
                    continue
                outcomes.append((job, outcome))
                pending.extend(done(job, outcome) or [])
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return outcomes, stopped


def _people_jobs(root, rows, *, mail=()) -> list[dict]:
    from ...rem import people_pages
    from ...rem.service import subscriptions

    def job(row):
        investigate = lambda update: people_pages.investigate_person(  # noqa: E731
            root, row, clients=_mail_clients(root, mail=mail), subscriptions=subscriptions(root), stage_progress=update)
        return {"kind": "people", "record": row["record"], "mode": row["mode"], "row": row,
                "run": lambda: _logged(root, row["record"], "investigate", investigate, quiet=True)}
    return [job(row) for row in rows]


def _project_jobs(root, config, rows, *, mail=()) -> list[dict]:
    from ...rem.files import Notebook
    from ...rem import project_pages

    def job(row):
        if row['mode'] == 'full':
            return {'kind': 'projects', 'record': row['record'], 'mode': 'full', 'row': row,
                    'run': lambda: _investigate_page(root, Notebook(root), row['record'], quiet=True,
                                                     rounds=FIRST_RUN_ROUNDS, mail=mail)}
        write = lambda update: project_pages.write_page(root, row["record"], config=config)  # noqa: E731
        return {"kind": "projects", "record": row["record"], "mode": row["mode"], "row": row,
                "run": lambda: _logged(root, row["record"], "projects write", write, quiet=True)}
    return [job(row) for row in rows]


def _org_jobs(root, rows, *, mail=()) -> list[dict]:
    from ...rem.files import Notebook

    def job(row):
        return {"kind": "orgs", "record": row["path"], "mode": "full", "row": row,
                "run": lambda: _investigate_page(root, Notebook(root), row["path"], quiet=True,
                                                 rounds=FIRST_RUN_ROUNDS, mail=mail)}
    return [job(row) for row in rows]


def _owner_full_job(root, days, *, mail=()) -> dict:
    """Your whole page, from everything you sent, after the quick pass wrote the first one."""
    from ...rem.files import read_json, state_path
    record = read_json(state_path(root, "map.json"), {})["owner"]["record"]
    return {"kind": "me", "record": record, "mode": "full",
            "run": lambda: _investigate_me(root, days=days, quick=False, quiet=True, rounds=FIRST_RUN_ROUNDS, mail=mail)}


KEYS = {"me": "owner_full", "people": "people_pages", "projects": "project_pages", "orgs": "org_pages",
        "skills": "skill_pages"}
LABELS = {"me": "Your full", "people": "People", "projects": "Project", "orgs": "Organisation", "skills": "Skill"}


def _first_pages(ctx, root, config, say, gate, *, people, projects, orgs, skills=(), me_days=None, owner_full=False,
                 mail=()) -> dict:
    """After your own page: your whole page, people, projects and organisations, sharing limits.workers.

    One line per page as it finishes. Returns owner_full, people_pages,
    project_pages and org_pages, each in the shape its own command reports.
    """
    # The first pass reads only the mapped window, already on disk, so no page
    # waits on the provider; the rest of each person's two years is fetched
    # alongside, and a person it found older mail for is deepened as soon as
    # their first page is written -- not after every other page (rc1 waited 80 minutes).
    from datetime import date, timedelta
    from ...rem.files import MAP_DAYS
    workers = config["limits"]["workers"]
    deep = [row for row in people if row.get("mode") == "full" and (row.get("days") or 0) > MAP_DAYS]
    # Attachments too: a fresh notebook asked the provider once per archived mail.
    first = [{**row, "rounds": FIRST_RUN_ROUNDS, **({"days": MAP_DAYS, "attachments": False} if row in deep else {})}
             for row in people]
    backfill = _start_backfill(root, deep, mail=mail)
    before = (date.today() - timedelta(days=MAP_DAYS)).isoformat()
    deep_rows = {row["record"]: row for row in deep}
    if deep:
        say(f"Fetching up to two years of mail for {len(deep)} people in the background…")
    kinds = {"me": [_owner_full_job(root, me_days, mail=mail)] if owner_full else [],
             "people": _people_jobs(root, first, mail=mail), "projects": _project_jobs(root, config, projects, mail=mail),
             "orgs": _org_jobs(root, orgs, mail=mail), "skills": _skill_jobs(root, skills)}

    from itertools import zip_longest
    from .rem_output import FirstRunProgress
    jobs = [*kinds["me"], *(job for group in zip_longest(kinds["people"], kinds["projects"],
                                                        kinds["orgs"], kinds["skills"]) for job in group if job)]
    progress = FirstRunProgress({kind: len(rows) for kind, rows in kinds.items()}, quiet=ctx.obj["json"])
    if jobs:
        say(f"Investigating 0/{len(jobs)} pages with up to {workers} workers…")

    def done(job, outcome):
        if job["kind"] == "deepen":
            said = {"nothing_new": "nothing older"}.get(outcome["outcome"], outcome["outcome"])
            say(f"  deepened {job['record']}: {said if job['older']() else 'no older mail'}")
            return []
        why = f" ({outcome['why'][:120]})" if outcome["outcome"] != "accepted" else ""
        say(f"  {progress.finish(job['kind'])} {job['record']}: "
            f"{'written' if not why else 'not written' + why}")
        row = deep_rows.get(job["record"])
        if job["kind"] == "people" and row and outcome["outcome"] == "accepted":
            return [_deepen_job(root, row, backfill[row["record"]], before, mail=mail)]
        return []

    from ...rem.investigate import warm_session_windows
    from ...rem.runner import quota_spent
    from ...rem.service import subscriptions
    if jobs:
        warm_session_windows(root, subscriptions(root))
    try:
        outcomes, stopped = _in_parallel(jobs, workers=workers, gate=gate, done=done,
                                         spent=lambda error: quota_spent(error, config))
    finally:
        progress.close()
    if stopped:
        if "model denied access" in stopped:
            fix = {"claude-code": "claude auth login", "codex": "codex login",
                   "antigravity": "agy login"}.get(config["runner"], "co auth status")
            say(f"Stopped before the rest: {stopped}. Run {fix}, then retry {_next(ctx, ['init'])}; "
                "completed pages are retained.")
        elif "ran out of quota" in stopped:
            say(f"Stopped before the rest: {stopped}.")
        else:
            say(f"Stopped before the rest: {stopped}. Write them later with "
                f"{_next(ctx, ['investigate', 'all'])} and {_next(ctx, ['projects', 'write'])}.")
    result = {KEYS[kind]: _kind_result(kind, jobs, outcomes, stopped) for kind, jobs in kinds.items()}
    if stopped.endswith("ran out of quota"):
        at = next(outcome["page"] for _, outcome in outcomes if outcome.get("quota"))
        result["quota_stop"] = {"reason": stopped, "at": at, "pages": len(jobs), "written": sum(
            outcome["outcome"] in ("accepted", "nothing_new") for job, outcome in outcomes if job["kind"] != "deepen")}
    deepened = [outcome for job, outcome in outcomes if job["kind"] == "deepen" and job["older"]()]
    result["people_deepened"] = {"started": bool(deepened),
                                 "backfilled": sum(future.result() for future in backfill.values()
                                                   if future.done() and future.exception() is None),
                                 "pages": deepened, **({"stopped": stopped} if stopped else {})}
    return result


def _start_backfill(root, rows, *, mail=()) -> dict:
    """Each person's older mail, fetched into the archive in the background, four people at a time."""
    from concurrent.futures import ThreadPoolExecutor
    from ...rem.people_pages import backfill_person
    from ...rem.service import subscriptions
    if not rows:
        return {}
    pool = ThreadPoolExecutor(max_workers=4)
    futures = {row["record"]: pool.submit(backfill_person, root, row, clients=_mail_clients(root, mail=mail),
                                          subscriptions=subscriptions(root)) for row in rows}
    pool.shutdown(wait=False)
    return futures


def _deepen_job(root, row, backfill, before: str, *, mail=()) -> dict:
    """A second pass on one person once their older mail has arrived: the parts dated before the mapped window."""
    older = lambda: backfill.exception() is None and backfill.result() > 0  # noqa: E731 -- waits for the fetch
    person = _people_jobs(root, [{**row, "rounds": FIRST_RUN_ROUNDS, "read_before": before}], mail=mail)[0]
    return {**person, "kind": "deepen", "older": older, "run": lambda: person["run"]() if older() else None}


def _skill_jobs(root, rows) -> list[dict]:
    from ...rem.files import Notebook

    def job(row):
        return {"kind": "skills", "record": row["path"], "mode": "full", "row": row,
                "run": lambda: _investigate_page(root, Notebook(root), row["path"], quiet=True)}
    return [job(row) for row in rows]


def _not_finished(ctx, stop, background) -> str:
    """A first run cut short by quota (#2172): how far it came, where it stopped, and what goes on by itself."""
    done = stop["written"]
    nights = ("The nights go on from there by themselves once there is quota again"
              if background.get("started") else "Nothing goes on by itself yet: background upkeep is off")
    return (f"Not finished: {stop['reason']} at {stop['at']}. {done} of {stop['pages']} pages investigated "
            f"({100 * done // max(1, stop['pages'])}%). {nights}. To go on yourself when it is back: "
            + _next(ctx, ["catchup"]))


def _first_tidy(root, say) -> dict:
    """Code's pass over the pages just written, no model (#2349).

    A person written before their employer's page leaves `Company: Unknown`
    (28 of 53 on a real notebook); pages that are probably one person are
    named for the owner to merge, never merged by name.
    """
    from ...rem.files import Notebook
    from ...rem.merge import likely_pairs
    from ...rem.people_pages import fill_companies
    companies = fill_companies(root)
    if companies:
        say(f"Company filled from the organisation pages on {len(companies)} "
            f"{'person' if len(companies) == 1 else 'people'}.")
    return {"companies": companies, "pairs": likely_pairs(Notebook(root))}


def _first_translation(root, config, say, *, language="", reason="") -> dict:
    """Init's final stage has its own worker lanes and no daily translation cap."""
    from uuid import uuid4
    from ...rem.files import state_path, write_json
    from ...rem.service import now
    from ...rem.translate import translate_pages, written_pages
    if reason:
        return {"started": False, "reason": reason}
    records = written_pages(root)
    say(f"Translating {len(records)} pages into {language}…")
    started = now().isoformat()
    report = translate_pages(root, language, records, workers=config["limits"]["workers"],
                             say=lambda line: say(line) if ": failed:" in line else None)
    write_json(state_path(root, f"runs/run_{uuid4().hex}.json"), {
        "started_at": started, "finished_at": now().isoformat(), "phase": "init-translation",
        "outcome": "partial" if report["failed"] else "completed", **report})
    return {"started": True, **report}


def _first_abstract(root, config, say, result) -> dict:
    """Decisions, knowledge, then principles, from the pages the first run just wrote.

    The owner (2026-10-08): the first run should also leave the settled
    questions and standing rules, not only people and projects. `co rem
    abstract` reads pages, never sources; one failure leaves the pages intact.
    """
    written = sum(page.get("outcome") == "accepted" for key in ("people_pages", "project_pages", "org_pages")
                  for page in (result.get(key) or {}).get("pages") or [])
    if not written:
        return {"started": False}
    from ...rem.files import Notebook
    from ...rem.runner import RunFailed, run_stage
    say("Drawing decisions, knowledge and principles from the pages just written…")
    try:
        out = run_stage(Notebook(root), [], config, stage="abstract")
    except RunFailed as error:
        say(f"Decisions, knowledge and principles were not written ({str(error)[:160]}); retry with co rem catchup --only abstract.")
        return {"started": True, "outcome": "failed", "why": str(error), "usage": error.usage}
    pages = [page for page in out.get("changed", []) if page.startswith(("decisions/", "knowledge/", "principles/"))]
    counts = {category: sum(page.startswith(category + '/') for page in pages)
              for category in ('decisions', 'knowledge', 'principles')}
    say(f"Pages written: {counts['decisions']} decisions · {counts['knowledge']} knowledge · {counts['principles']} principles.")
    return {"started": True, "outcome": "completed", "pages": pages, "usage": out.get("usage")}


def _kind_result(kind, jobs, outcomes, stopped) -> dict:
    """One kind's share of the first run, in the shape its own command reports."""
    pages = [outcome for job, outcome in outcomes if job["kind"] == kind]
    if not jobs:
        return {"started": False, "reason": ""}
    if not pages:
        return {"started": False, "reason": f"{LABELS[kind]} pages were not written: {stopped}."}
    return {"started": True, "category": kind, "pages": pages,
            "left": len(jobs) - sum(page["outcome"] == "accepted" for page in pages),
            **({"stopped": stopped} if stopped else {})}


def _pair_lines(ctx, pairs) -> list[str]:
    """One line per pair of pages that are probably one person, with the merge that joins them."""
    from ...rem.files import Notebook
    notebook = Notebook(ctx.obj["root"])

    def title(record):
        return next((line[2:] for line in notebook.read(record).splitlines() if line.startswith("# ")), record)
    return [f"Possibly one person (check, then merge): {title(pair['kept'])} and {title(pair['other'])}, "
            f"{pair['why']}. {_next(ctx, ['merge', pair['kept'], pair['other']])}" for pair in pairs]


def _init_done(ctx, result) -> str:
    """init's last word (#1996): what is in the notebook, skills included, what was written, what is next.

    The map's summary is printed before anything is spent; by the end it has
    scrolled away under the model turns, so the counts are said once more.
    """
    skills = result.get("skills") or {}
    names = len({str(row.get("name", "")).casefold() for row in skills.get("skills") or []})
    counts = [f"{len(result.get(kind) or [])} {label}" for kind, label in
              (("people", "people"), ("orgs", "organisations"), ("projects", "projects"))]
    written = (["your page"] if (result.get("investigate_me") or {}).get("outcome") == "completed" else [])
    people = sum(page.get("outcome") == "accepted" for page in (result.get("people_pages") or {}).get("pages") or [])
    written += [f"{people} {'person' if people == 1 else 'people'}"] if people else []
    projects = sum(page.get("outcome") == "accepted" for page in (result.get("project_pages") or {}).get("pages") or [])
    written += [f"{projects} project page{'s' if projects != 1 else ''}"] if projects else []
    orgs = sum(page.get("outcome") == "accepted" for page in (result.get("org_pages") or {}).get("pages") or [])
    written += [f"{orgs} organisation page{'s' if orgs != 1 else ''}"] if orgs else []
    reviewed = sum(page.get("outcome") == "accepted" for page in (result.get("skill_pages") or {}).get("pages") or [])
    written += [f"{reviewed} skill page{'s' if reviewed != 1 else ''}"] if reviewed else []
    owner = (result.get("owner_page") or {}).get("path") or ""
    missed = sum(page.get("outcome") not in ("accepted", "nothing_new")
                 for key in KEYS.values() for page in (result.get(key) or {}).get("pages") or [])
    pairs = _pair_lines(ctx, (result.get("tidy") or {}).get("pairs") or [])
    from ...rem.sessions import summary
    return "\n".join([
        # A failed result is printed after "Error: "; this line is what it says.
        f"{missed} page{' was' if missed == 1 else 's were'} not written this run; each is named above with why."
        if missed else "",
        f"Your notebook: {', '.join(counts)} and {names} skill{'s' if names != 1 else ''}.",
        *([result["nothing_to_write"]] if result.get("nothing_to_write") else []),
        "Written this run: " + (", ".join(written[:-1]) + " and " + written[-1] if len(written) > 1
                                else written[0] if written else "nothing yet") + ".",
        *([summary(result["sessions"])] if result.get("sessions") else []),
        *_translation_line(ctx, result.get("translation") or {}),
        *pairs,
        *([f"Your page: {owner}"] if owner else [])])


def _translation_line(ctx, report: dict) -> list[str]:
    """How many written pages can now be read in the owner's other language, and how to retry the rest."""
    if not report.get("started"):
        return []
    done = report["translated"] + report["cached"]
    line = f"Translated into {report['language']}: {done} of {len(report['pages'])} pages."
    if report["failed"]:
        line += f" {report['failed']} failed; queued for the next translation pass."
    return [line]


def _start_consent(ctx, summary, *, yes: bool) -> bool:
    """Use the same visible source and schedule approval in init and start."""
    import sys

    terminal = sys.stdin.isatty()
    if ctx is not None and ctx.obj["json"] and not terminal:
        return yes
    message = render(summary, "start — source access and schedule")
    if ctx is not None:
        message = message.replace("co rem config", _next(ctx, ["config"]))
        message = message.replace("co rem stop", _next(ctx, ["stop"]))
    if not yes and not terminal:
        rem_look.say(rem_look.result(message), err=True, plain=message)
        rem_look.line("A noninteractive run cannot consent silently. Run with --yes after reading "
                      "the source and schedule summary, or use a terminal.", err=True)
        return False
    err = yes or bool(ctx and ctx.obj["json"])
    rem_look.say(rem_look.result(message), err=err, plain=message)
    if 'changes' not in summary:
        _init_undo(Path(summary['root']), ctx=ctx, err=err)
    return True


def _scheduler_name(result: dict) -> str:
    scheduler = result.get("scheduler", "none")
    return {"codex-native": "Codex Scheduled task", "launchd": "launchd",
            "systemd": "systemd user timer"}.get(scheduler, scheduler)


def init_global_rem(*, yes: bool = False, codex: dict | None = None) -> None:
    """Grant source access, install upkeep and build without questions."""
    if sys.platform not in ("darwin", "linux"):
        typer.echo(f"REM upkeep is not installed yet: No supported background scheduler on {sys.platform}. "
                   "Next: co rem start")
        return
    from ...rem.config import prepare
    from ...rem.files import maintenance_lock
    from ...rem.schedule import default_root
    from ...rem.service import grant_init_sources, MAIL_KINDS, mail_available
    root = default_root()
    if (root / "config.yaml").is_file():
        typer.echo("REM is already initialized. Watch: co rem status")
        _init_undo(root)
        return
    with maintenance_lock(root):
        prepare(root)
    grant_init_sources(root)
    if not any(mail_available(kind) for kind in MAIL_KINDS):
        typer.echo("No mailbox connected; using local sessions. Connect: co auth google or co auth microsoft; mail joins the next scheduled round.")
    waiting = _init_runner_waiting(root, codex)
    if waiting:
        typer.echo(waiting)
        result = {"scheduler": "none"}
    else:
        result = _init_upkeep(root)
    from click import Command
    ctx = typer.Context(Command("init"), info_name="init",
                        obj={"root": root, "default_root": True, "json": False})
    deferred = {"runner_problem": (waiting, codex["next_action"])} if waiting else {}
    built = init_rem_flow(ctx, yes=True, start_background=False, **deferred)
    summary = _init_done(ctx, built).strip().replace("\n", " ")
    installed = _scheduler_name(result) + (f" ({result['fallback']})" if result.get("fallback") else "")
    state = "REM initialized" if waiting else "REM ready"
    clock = "Scheduler waiting for Codex login" if waiting else f"Scheduler installed: {installed}"
    typer.echo(f"{state}; {summary} {clock}. Next: co rem open. Watch: co rem status")
    _init_undo(root)


def _init_upkeep(root) -> dict:
    """An unavailable scheduler must not prevent global setup or the first build."""
    from subprocess import SubprocessError
    from ...rem.files import RemError
    from ...rem.schedule import Unsupported, default_scheduler

    try:
        scheduler = default_scheduler(root, for_start=True)
        if not isinstance(scheduler, Unsupported):
            typer.echo("Installing REM upkeep. Resume setup with co rem start.")
            return _install_upkeep(root, lambda summary: True, scheduler)
        reason = f"No supported background scheduler on {sys.platform}"
    except (RemError, OSError, SubprocessError) as error:
        reason = " ".join(str(error).split())
    typer.echo(f"REM upkeep is not installed yet: {reason}. Next: co rem start")
    return {"scheduler": "none"}


def _init_runner_waiting(root, codex):
    """Keep a missing OAuth click from aborting the rest of global setup."""
    if codex is None or codex["ready"]:
        return ""
    from ..codex_setup import claude_ready
    from ...rem.config import default_config, read_config, set_config
    from ...rem.files import state_path, write_json
    from ...rem.runner import ready
    config = read_config(root)
    if config["runner"] == "coai" and not ready(config)[0]:
        return ""
    if claude_ready():
        set_config(root, ["runner", "claude-code", "model", "claude-sonnet-5-5"])
        typer.echo("Codex login pending; using signed-in Claude Code for REM.")
        return ""
    set_config(root, ["runner", "codex", "model", default_config()["model"], "schedule.runner", "codex-exec"])
    reason = f"REM schedule waiting for Codex login. Run: {codex['next_action']}; then co rem start"
    write_json(state_path(root, "worker.json"), {"enabled": False, "waiting_for": reason})
    return reason


def _init_undo(root, *, ctx=None, err=False) -> None:
    message = (f"Undo REM setup:\n"
               "  co rem stop — turn scheduling off\n"
               "  co rem sources — see sources; co rem sources remove SOURCE — remove one\n"
               "  co auth logout — remove OpenOnion credentials; revoke mailbox access in your Google/Microsoft account\n"
               f"  Delete the notebook folder: {root}")
    if ctx is not None:
        message = message.replace('co rem stop', _next(ctx, ['stop']))
        message = message.replace('co rem sources', _next(ctx, ['sources']))
    typer.echo(message, err=err)


def _install_upkeep(root, confirm, scheduler) -> dict:
    """Start upkeep; when Codex does not register its task, launchd keeps the clock (#2758).

    The Codex app watches one home. Closed, or watching another, it never adopts
    the task and the native install raises after its wait. The first run ended in
    a traceback there and left no upkeep at all.
    """
    from ...rem.codex_schedule import CodexNative
    from ...rem.files import RemError
    from ...rem.schedule import Launchd
    from ...rem.service import start
    try:
        return start(root, confirm=confirm, scheduler=scheduler, run_first_batch=False,
                     history_progress=_history_progress)
    except RemError as error:
        if not isinstance(scheduler, CodexNative):
            raise
        typer.echo(f"{error}\nUsing launchd for upkeep meanwhile.")
    result = start(root, confirm=confirm, scheduler=Launchd(), run_first_batch=False,
                   history_progress=_history_progress)
    return {**result, "fallback": "Codex did not register the task; co rem start switches to "
                                  "Codex Scheduled once the app is open"}


def _people_table(ctx, root, category, *, company, open_only, sort):
    """`co rem search --in people --table`: rows from the index (#2067), most recent contact first."""
    from ...rem.files import RemError
    from ...rem.store import db_path, people_table
    if category != "people":
        raise RemError("--table goes with people")
    if not db_path(root).is_file():
        return "No people table yet; the next scheduled run builds it.", []
    rows = people_table(root, company=company, open_only=open_only, sort=sort,
                        descending=sort in ("activity", "last_contact", "first_contact", "mails", "open_threads"))
    return rows, (["show", rows[0]["record"]] if rows else ["list", "people"])


def _init_session_summary(root, result, progress, *, problem, estimate_only):
    """Keep session model turns behind the first-run estimate confirmation."""
    if problem or estimate_only:
        return
    from ...rem.sessions import summarise_line, summarise_sessions
    result["sessions_summary"] = summarise_sessions(root, limit=40)
    progress(summarise_line(result["sessions_summary"]))
    progress.close()


def _owner_material(root, result):
    """Count mapped mail and usable sessions from the same parsed material in both init modes."""
    from ...rem.scan import project_exclusion
    from ...rem.service import subscriptions
    parsed = getattr(result, "sessions", None)
    sources = subscriptions(root)
    paths = {str(path) for name, files in (parsed.files.items() if parsed else [])
             if sources[name].get("consented") for path in files}
    sessions = sum(not reason and bool(session.get("messages"))
                   and not Path(session.get("cwd") or "").resolve().is_relative_to(root)
                   and project_exclusion(Path(session.get("cwd") or "")) != "temporary execution directory"
                   for path, (session, reason) in (parsed.imports.items() if parsed else []) if path in paths)
    return (result.get("source_inventory") or {}).get("mail_observed", 0) + sessions


def init_rem_flow(ctx, *, days=MAP_DAYS, skills_dir=(), mine=(), mail=(), name="",
                  languages=None, no_translate=False, archive_mail=True, write_mine=None,
                  all_history=False, investigate_all=False, estimate_only=False,
                  start_background=True, yes=False, first_people=None, first_projects=None,
                  first_orgs=None, first_skills=None, runner_problem=None):
    """Build the first notebook in-process for both global setup and co rem init."""
    from ...rem.config import prepare, read_config, set_config
    from ...rem.languages import native_name, owner_languages
    from ...rem.files import Notebook, state_path
    from ...rem.map import build_map, owner_summary
    from ...rem import runner as rem_runner
    from ...rem.service import ensure_consent, mail_available, mail_client, subscribe_read_mail, subscriptions
    from ...rem.source import KINDS
    from .rem_output import StageProgress
    all_history = all_history or investigate_all
    # One run confirms several addresses: `--mine a,b,c` as well as repeating it.
    owned = [part.strip() for value in mine for part in value.split(",") if part.strip()]
    run_state = {}

    def run(root):
        prepare(root)
        if languages is not None:
            set_config(root, ["languages", languages])
        # Before the ten-minute map, not after it: a missing or signed-out
        # runner used to surface only when the first model turn failed.
        config = read_config(root)
        problem, fix = runner_problem or rem_runner.ready(config)
        window = [] if days == MAP_DAYS else ["--days", str(days)]
        init_window = [*window, *(["--all-history"] if all_history else [])]
        map_days = 36500 if all_history else days
        from ...rem.files import RemError
        selected = set(mail)
        if selected - {"gmail", "outlook"}:
            raise RemError("--mail must be gmail or outlook")
        sources = subscriptions(root)
        available = {kind for kind in ("gmail", "outlook") if mail_available(kind)}
        if not mail:
            # A mailbox the user explicitly unsubscribed stays out, the same
            # rule investigate follows; anything else authorized is mapped.
            selected.update(kind for kind in available
                            if not sources.get(kind, {}).get("unsubscribed"))
            selected.update(sub["kind"] for sub in sources.values()
                            if sub.get("kind") in ("gmail", "outlook") and sub.get("enabled"))
        subscribe_read_mail(root, selected)
        run_state["consented"] = ensure_consent(
            root, confirm=lambda summary: _start_consent(ctx, summary, yes=yes), mail=mail,
            report_unchanged=sys.stdin.isatty())
        sources = subscriptions(root)
        clients, errors = {}, []
        for kind in sorted(selected):
            try:
                clients[kind] = mail_client(kind)
            except Exception as error:
                errors.append({"source": kind, "stage": "client", "error": type(error).__name__})
        failed = {row["source"]: row["error"] for row in errors}
        # One line per stage on the terminal; every step in the log (#1943).
        progress = StageProgress(log=state_path(root, "init-progress.log"), quiet=ctx.obj["json"], days=map_days)
        try:
            result = build_map(root, sources, clients, days=map_days, all_history=all_history,
                               skill_directories=skills_dir or None, mine=owned, source_errors=errors,
                               absent=_absent_mail(selected, available, failed, sources, bool(mail)), name=name,
                               capture_sources=True, progress=progress, session_days=days)
            run_state["result"] = result
            if not estimate_only:
                from ...rem.sessions import import_sessions
                result["sessions"] = import_sessions(root, days=days, consented_only=True,
                                                     sessions=getattr(result, "sessions", None))
            if archive_mail and not estimate_only and result.get("source_inventory"):
                from ...rem.files import read_json, write_json
                from ...rem.mail_archive import archive_init
                previous = read_json(state_path(root, "mail/archive.json"), {})
                incomplete_scan = any(row.get("source") in ("gmail", "outlook") and not row.get("later")
                                      for row in result.get("errors", []))
                if previous and (not clients or incomplete_scan):
                    body_report = {"phase": "previous_preserved", "started": previous.get("started"),
                                   "target": previous.get("target", 0),
                                   "reason": "Current mail enumeration unavailable; previous private archive retained"}
                else:
                    body_report = archive_init(root, result, clients, progress=progress,
                                               archive_days=MAP_DAYS if all_history else None)
                result["mail_archive"] = body_report
                write_json(state_path(root, "map.json"), result)
        finally:
            progress.close()
        # A mailbox whose oldest years are left for the nights is a working mailbox (#2298).
        failures = [row for row in result.get("errors") or [] if not row.get("later")]
        unread = {row.get("source") for row in failures}
        subscribe_read_mail(root, [kind for kind in clients if kind not in unread])
        tips = []
        waiting = [name for name, source in sources.items()
                   if source.get("kind") in KINDS and source.get("enabled") and not source.get("consented")]
        if waiting:
            tips.append("Skipped " + ", ".join(waiting) + ": waiting for approval; not scanned. Approve with "
                        + _next(ctx, ["init", *init_window, "--yes"]) + ".")
        from ...rem.mail_history import left_in_words
        for kind in sorted({row["source"] for row in result.get("errors") or [] if row.get("later")}):
            why = next(row["error"] for row in result["errors"] if row.get("later") and row["source"] == kind)
            tips.append(f"{kind.title()}: mail from {left_in_words(root, kind)} is not read yet ({why}). What was read is "
                        "kept. Nightly upkeep reads on from there; to go on now: " + _next(ctx, ["catchup"]) + ".")
        unsaved = (result.get("mail_archive") or {}).get("failed")
        if unsaved:
            # A cache miss, not a mailbox problem: a real first run lost every
            # page to one body that timed out of 1,880 (2026-10-01).
            tips.append(f"{unsaved} mail bod{'y' if unsaved == 1 else 'ies'} could not be saved; the "
                        "rest of the first run goes on, and the next scheduled run retries "
                        f"{'it' if unsaved == 1 else 'them'}.")
        for kind, provider in (("gmail", "google"), ("outlook", "microsoft")):
            if kind not in available:
                tips.append(f"Connect {provider.title()} for People: co auth {provider}; "
                            "background updates pick up the mailbox after sign-in.")
        if result.get("needs_review"):
            tips.append(f"Held for review, not investigated or listed (no name, never replied): "
                        f"{len(result['needs_review'])}. See " + _next(ctx, ["list", "people", "--review"]))
        if tips:
            result["tips"] = tips
        candidates = result.get("possible_own_addresses") or []
        if candidates:
            # The owner is the only one who can answer this, so the question
            # arrives with the command that answers it, spelled for the root
            # they actually used. Asked once, in one place: the owner's first
            # run ended with twelve questions and a command for each (#1943).
            shown = candidates[:6]
            more = len(candidates) - len(shown)
            result["confirm_own_addresses"] = [
                "Possibly yours too (you wrote, they never replied): "
                + ", ".join(f"{row['address']} ({row['sent']} sent, none received)" for row in shown)
                + (f", and {more} more in .state/map.json" if more else "")
                + ".\nConfirm the ones that are yours in one run: "
                + _next(ctx, ["init", *init_window, "--mine", ",".join(row["address"] for row in shown)])
                + " (leave out an assistant's or a relative's; nothing is merged without --mine)."]
        summary = owner_summary(Notebook(root), result) if result.get("owner") else None
        if summary:
            result["owner_page"] = summary
        if not selected:
            result["people_setup"] = "No connected mail source. Local maps are ready; connect mail to add People."
        result["languages"] = owner_languages(root)
        language = next((tag for tag in result["languages"]["languages"]
                         if tag.split("-")[0].lower() != "en"), "")
        translation_skip = ("Skipped by --no-translate." if no_translate else
                            "Skipped by --no-investigate." if write_mine is False else
                            "Runner not ready: " + problem if problem else
                            "English-only owner languages (or none detected)." if not language else "")
        result["translation"] = {"started": False, "reason": translation_skip or
                                 ("Estimate only; no translations started." if estimate_only else
                                  "First run has not reached translation yet.")}
        if failures:
            retry = ["init", *init_window]
            if mail:
                retry += [part for kind in mail for part in ("--mail", kind)]
            result["recovery"] = ("Check mailbox access with co auth status; retry init after resolving access. "
                                  "Completed maps and saved mail bodies are reused.")
            if not estimate_only:
                _emit(ctx, result, retry, failed=True)
                raise typer.Exit(1)
        result["runner"] = {"runner": config["runner"], "model": config["model"], "ready": not problem,
                            **({"problem": problem, "fix": fix} if problem else {})}
        retry_me = ["investigate", "me", *window]
        reason = _first_page_skipped(
            ctx, root, result, want=None if estimate_only else write_mine,
            problem="" if estimate_only else problem, fix=fix,
            retry=retry_me, init=["init", *init_window], runner=config["runner"])
        if not ctx.obj["json"]:
            # The map's summary and your page's facts first: value before any spending.
            text = render(result, "init")
            typer.echo(err=True)   # the stage lines above are stderr; a gap, then the map
            rem_look.say(rem_look.result(text), plain=text, hanging=True)
            typer.echo()
        say = ((lambda text: None) if ctx.obj["json"] else
               lambda text: rem_look.say(rem_look.highlight(text, counts=True), plain=text))
        names = ", ".join(native_name(tag) for tag in result["languages"]["languages"]) or "not detected yet"
        origin = ("set with co rem config set languages" if result["languages"]["from"].startswith("set")
                  else "detected from your sent mail and typed sessions")
        writing = "Pages are written in English" + (f" and translated into {native_name(language)}"
                                                   if language and not translation_skip else "")
        basis = f" ({origin})" if result["languages"]["languages"] else ""
        say(f"Languages: {names}{basis}. {writing}. To change: "
            + _next(ctx, ["config", "set", "languages", ",".join(result["languages"]["languages"])])
            + " (current)" + (" — or `" + _next(ctx, ["config", "set", "languages", "en"])
                              + "` for English only." if language else ""))
        if translation_skip:
            say("Translation: Runner not ready." if translation_skip.startswith("Runner not ready:")
                else "Translation: " + translation_skip)
        plan = rem_runner.PLAN.get(config["runner"], "on the configured runner")
        from ...rem.files import RemError
        skipped = _spending_skipped(ctx, want=write_mine, problem=problem, fix=fix, runner=config["runner"])
        mapped_people = [row for row in result.get("people", []) if row.get("classification") != "account owner"]
        owner_material = _owner_material(root, result)
        if reason:
            result["investigate_me"] = {"started": False, "reason": reason}
            say(reason)
        # One total before the first page (#2008): 1.9.0a5 said "~90k per
        # project page, about a minute" and spent 614k-922k and 4-5 minutes
        # each, on every project active in the window, with no total at all.
        from ...rem import first_run
        from .rem_people import counted
        from ...rem.service import run_logs
        empty_map = not (mapped_people or result.get("projects") or owner_material)
        people_rows = [] if empty_map else _first_people_rows(root, first_people, days)
        project_rows = (_first_project_rows(root, first_projects, sessions=getattr(result, "sessions", None))
                        if not empty_map and first_projects != 0 else [])
        org_rows = [] if empty_map else _first_org_rows(root, first_orgs)
        from ...rem.queue import order
        skill_rows = (_capped([row for row in order(root, "skills") if not row["recent"]], first_skills)
                      if mapped_people or result.get("projects") else [])
        total = first_run.plan(run_logs(root), owner=not reason, people=len(people_rows),
                               owner_material=owner_material,
                               projects=len(project_rows), orgs=len(org_rows), skills=len(skill_rows),
                               workers=config["limits"]["workers"],
                               translation=language if not translation_skip else "")
        result["first_run"] = {**total, "people": [row["record"] for row in people_rows],
                               "projects": [row["record"] for row in project_rows],
                               "orgs": [row["path"] for row in org_rows],
                               "skills": [row["path"] for row in skill_rows],
                               "source_coverage": "incomplete" if result.get("errors") else "complete"}
        if not total["pages"]:
            result["nothing_to_write"] = ("Nothing to write yet: connect a mailbox (co auth google|microsoft) "
                                          "or work in a project with Codex. Background updates pick up new material.")
            if estimate_only:
                result["estimate_only"] = True
            return (result if ctx.obj["json"] else _init_done(ctx, result)), retry_me, bool(result.get("errors"))
        if skipped and not estimate_only:
            result["people_pages"] = {"started": False, "reason": "People pages were not written: " + skipped}
            result["project_pages"] = {"started": False, "reason": "Project pages were not written: " + skipped}
            if skipped not in (reason or ""):  # said once: the owner-page line may already say why
                say(result["project_pages"]["reason"])
            if yes or not sys.stdin.isatty():
                _init_session_summary(root, result, progress, problem=problem, estimate_only=estimate_only)
            return (result if ctx.obj["json"] else _init_done(ctx, result)), ["open"]
        me_days = days if window else 30  # what `investigate me` reads without --days
        steps = ([f"your page (quick first, then full; {me_days} days of your mail and sessions)"]
                 if total["counts"]["owner"] else [])
        steps += ([f"{counted(len(people_rows), 'person', 'people')} "
                   + ("(every mapped person; current source window per page)" if investigate_all else
                      "(recent first; up to two years of evidence each)")]
                  if people_rows else [])
        steps += ([f"{counted(len(project_rows), 'project')}" +
                   (" (every mapped project)" if investigate_all else " (recent first)")]
                  if project_rows else [])
        steps += ([f"{counted(len(org_rows), 'related organisation')}"] if org_rows else [])
        steps += ([f"{counted(len(skill_rows), 'installed skill')} (source and retained run evidence)"] if skill_rows else [])
        if not translation_skip:
            steps.append(f"translation of the written pages into {native_name(language)}/{language}")
        if not steps:
            # No estimate to confirm, so a terminal spends nothing here; a --yes or
            # non-tty run already agreed to the model work.
            if yes or not sys.stdin.isatty():
                _init_session_summary(root, result, progress, problem=problem, estimate_only=estimate_only)
            return (result if ctx.obj["json"] else _init_done(ctx, result)), ["open"]
        cost = (f"First run with {config['runner']} ({config['model']}): "
                + ", ".join(steps) + f"; up to {config['limits']['workers']} at a time.\n"
                + "Estimate: " + first_run.announce(total, plan) + "\n"
                + "Input estimate includes cached tokens; it is not weekly quota points.\n"
                + "No REM page or weekly quota cap stops this first run; the selected queue "
                "continues through failures. The model provider may still enforce its own limit.\n"
                "Controls: --first-people, --first-projects, --first-orgs and --first-skills cap a kind; Ctrl-C "
                "keeps the map and completed pages; --no-investigate skips model work.")
        rem_look.say(rem_look.highlight(cost, counts=True), err=ctx.obj["json"], plain=cost)
        if estimate_only:
            result["estimate_only"] = True
            state = ("Partial estimate: one or more sources failed; counts are a lower bound. "
                     if result.get("errors") else "Estimate only: ")
            say(state + "No model turn or mail body archive was started. The map and coverage are saved.")
            return ((result if ctx.obj["json"] else _init_done(ctx, result)),
                    ["init", *init_window], bool(result.get("errors")))
        _init_session_summary(root, result, progress, problem=problem, estimate_only=estimate_only)
        if not problem:
            say("Checking access to the selected model before the page queue…")
            access_problem, access_fix = rem_runner.model_access(root, config)
            if access_problem and (who := rem_runner.quota_spent(access_problem, config)):
                result["quota_stop"] = {"reason": f"{who} ran out of quota", "at": "the start", "written": 0,
                                        "pages": total["pages"]}
                return (result if ctx.obj["json"] else _init_done(ctx, result)), ["open"]
            if access_problem:
                from datetime import datetime, timezone
                from uuid import uuid4
                from ...rem.files import write_json
                stamp = datetime.now(timezone.utc).isoformat()
                write_json(state_path(root, f"runs/run_{uuid4().hex}.json"), {
                    "started_at": stamp, "finished_at": stamp, "phase": "model access",
                    "outcome": "failed", "error": access_problem[:300], "changed": [], "items": 0,
                    "harness": config["runner"], "model": config["model"], "speed": config["speed"],
                    "sources": []})
                result["model_access"] = {"ready": False, "problem": access_problem, "fix": access_fix}
                say(f"Model access failed: {access_problem}. Run {access_fix}, then retry init; "
                    "the map and saved mail are retained.")
                return (result if ctx.obj["json"] else _init_done(ctx, result)), ["init", *init_window], True
        gate = lambda: ""
        if total["counts"]["owner"]:
            try:
                # Quick first, so your page is there in minutes; the whole page runs
                # with the others (2026-10-01: the full pass alone was refused in two
                # of seven real first runs and nearly empty in a third).
                _investigate_me(root, days=days if window else None, quick=True, mail=mail)
            except KeyboardInterrupt:
                result.update(investigation="interrupted",
                              investigate_me={"started": True, "outcome": "interrupted"})
                _interrupted(ctx, retry_me, result)
            except (RemError, rem_runner.RunFailed) as error:
                if "rejected" not in str(error) and (who := rem_runner.quota_spent(error, config)):
                    result.update(investigate_me={"started": True, "outcome": "failed", "why": str(error)},
                                  quota_stop={"reason": f"{who} ran out of quota", "at": "your page", "written": 0,
                                              "pages": total["pages"]})
                    return (result if ctx.obj["json"] else _init_done(ctx, result)), ["open"]
                # One page among the first run's: the others still go on (2026-10-01).
                result.update(investigation="failed",
                              investigate_me={"started": True, "outcome": "failed", "why": str(error)})
                say(f"Your page was not written: {error} The rest of the first run goes on; "
                    f"retry your page with {_next(ctx, retry_me)}.")
            else:
                record = summary["record"] if summary else result["owner"]["record"]
                result.update(investigation="completed",
                              investigate_me={"started": True, "outcome": "completed", "page": record})
                say("Your page is written: " + str(Notebook(root).path(record)))
        try:
            result.update(_first_pages(ctx, root, config, say, gate, people=people_rows,
                                       projects=project_rows, orgs=org_rows, skills=skill_rows,
                                       me_days=days if window else None,
                                       owner_full=result.get("investigation") == "completed", mail=mail))
        except KeyboardInterrupt:
            result.update({key: {"started": True, "outcome": "interrupted"} for key in KEYS.values()})
            _interrupted(ctx, ["investigate", "all"], result)
        for key in KEYS.values():
            if result[key].get("reason"):
                say(result[key]["reason"])
        result["tidy"] = _first_tidy(root, say)
        if result.get("quota_stop"):
            result["translation"] = {"started": False, "reason": result["quota_stop"]["reason"] + "; the nights translate."}
            return (result if ctx.obj["json"] else _init_done(ctx, result)), ["open"]
        result["abstract"] = _first_abstract(root, config, say, result)
        result["translation"] = _first_translation(root, config, say, language=language, reason=translation_skip)
        if result.get("investigation") == "failed":
            return (result if ctx.obj["json"] else _init_done(ctx, result)), retry_me, True
        return (result if ctx.obj["json"] else _init_done(ctx, result)), ["open"]
    def run_and_start(root):
        response = run(root)
        value, next_step = response[:2]
        result = run_state.get("result", {})
        incomplete = any((result.get(key) or {}).get("left", 0) for key in KEYS.values())
        failed = bool(response[2]) if len(response) > 2 else False
        # Out of quota is not a page to repair: the nights are what finishes it, so they start (#2172).
        stop = result.get("quota_stop")
        incomplete = incomplete and not stop
        if incomplete and next_step == ["open"]:
            failed_page = next((page for key in KEYS.values()
                                for page in (result.get(key) or {}).get("pages", [])
                                if page.get("outcome") != "accepted"), None)
            next_step = (["investigate", failed_page["page"],
                          *(["--retry-refused"] if failed_page["outcome"] == "refused" else [])]
                         if failed_page else ["init"])
        from ...rem.service import worker_state
        scheduled = worker_state(root)
        if scheduled.get("enabled"):
            background = {**scheduled, "started": True}
        elif estimate_only:
            background = {"started": False, "reason": "Estimate only; no schedule installed."}
        elif not start_background:
            background = {"started": False, "reason": "Background upkeep left off by --no-start."}
        elif write_mine is not False and "not installed" in ((result.get("runner") or {}).get("problem") or ""):
            runner = result["runner"]
            background = {"started": False, "reason": f"{runner['problem']}; run `{runner['fix']}`."}
        elif failed or (write_mine is not False and
                        (incomplete or (result.get("runner") or {}).get("problem"))):
            background = {"started": False, "reason": "First run needs attention; finish its pages before enabling nightly upkeep."}
        elif not run_state["consented"]:
            background = {"started": False, "reason": "Background upkeep needs approval. Run "
                          + _next(ctx, ["start", "--yes"]) + " after reviewing its summary."}
        else:
            from ...rem import schedule as rem_schedule
            from ...rem.files import RemError
            from ...rem.service import start
            try:
                background = start(root, confirm=lambda summary: _start_consent(ctx, summary, yes=yes),
                                   scheduler=rem_schedule.default_scheduler(root, for_start=True), run_first_batch=False,
                                   history_progress=_history_progress, mail=mail)
                if not background["started"]:
                    background["reason"] = ("Background upkeep needs approval. Run "
                                            + _next(ctx, ["start", "--yes"]) + " after reviewing its summary.")
            except RemError as error:
                background = {"started": False, "reason": f"Background upkeep could not start: {error}"}
        if stop:
            stop["message"] = _not_finished(ctx, stop, background)
            next_step = ["open"] if background["started"] else ["catchup"]
        if isinstance(value, dict):
            value["background"] = background
        else:
            if stop:
                value = stop["message"] + "\n" + value
            detail = (f"Background upkeep: scheduled ({_scheduler_name(background)})." if background["started"] else
                      "Background upkeep: " + background["reason"])
            value += "\n" + detail
        return (value, next_step, failed or incomplete)

    _handle(ctx, run_and_start, ["sources"])
    return run_state.get("result", {})


def make_rem_app(factory):
    rem = factory(help="co rem", no_args_is_help=False)
    base = verbatim("co rem", rem.info.cls)

    class RemGroup(base):
        def parse_args(self, ctx, args):
            return super().parse_args(ctx, json_first(self, list(args)))

        def invoke(self, ctx):
            # The callback below runs before Click prints a subcommand's help,
            # and by then the subcommand's arguments are gone from ctx; here
            # they are still visible. `co rem projects --help` moved the
            # owner's real notebook and replaced their schedule: reading a help
            # page writes nothing.
            rest = [*getattr(ctx, "_protected_args", []), *ctx.args]
            from .rem_task_db import is_storage_command
            ctx.meta["rem_skip_carry_over"] = ("--help" in rest or is_storage_command(rest)
                                                or rest[:2] == ["policy", "migrate"])
            return super().invoke(ctx)

        def resolve_command(self, ctx, args):
            # `catchup --only tag ...` is that stage's command, with that stage's own options and help (#4165).
            stage, rest = only_stage(args)
            if stage:
                ctx.meta["rem_only"] = stage
            return super().resolve_command(ctx, [stage, *rest] if stage else args)

    rem.info.cls = RemGroup

    @rem.callback(invoke_without_command=True)
    def overview(ctx: typer.Context,
                 root: Optional[Path] = typer.Option(None, "--root", help="Notebook root (default ~/.co/rem)"),
                 json_out: bool = typer.Option(False, "--json", help="Machine-readable output with next command")):
        ctx.obj = {"root": (root or Path.home() / ".co/rem").expanduser().resolve(),
                   "default_root": root is None, "json": json_out}
        if not ctx.resilient_parsing and not ctx.meta.get("rem_skip_carry_over"):
            _carry_over(ctx)
        if ctx.invoked_subcommand is None:
            if ctx.obj["json"]:
                inspect_status(ctx, verbose=False)
            else:
                from ...rem.service import status
                show("co rem")
                typer.echo()
                def operation(root):
                    result = status(root, cached=True)
                    return result, ["investigate"] if result["configured"] else ["init"]
                _handle(ctx, operation, ["config"], draw=_card(ctx))

    V = verbatim

    def night_stage(stage):
        """Register one stage: `catchup --only STAGE` runs it, and so does its old name, which says the new one."""
        base = V(f"co rem catchup --only {stage}")

        class NightStage(base):
            def make_context(self, info_name, args, parent=None, **extra):
                # A usage error and a result's title name the command as it is spelled now.
                return super().make_context(f"catchup --only {stage}", args, parent=parent, **extra)

            def invoke(self, ctx):
                if ctx.meta.get("rem_only") != stage:
                    _moved(ctx, stage, [stage])
                return super().invoke(ctx)
        return rem.command(stage, cls=NightStage, help=f"Old name for `co rem catchup --only {stage}`; "
                                                       "retained as a compatibility alias.")

    # ------------------------------------------------------------------ Build

    @rem.command("init", cls=V("co rem init"))
    def init_rem(ctx: typer.Context,
                  days: int = typer.Option(MAP_DAYS, "--days", min=1),
                  skills_dir: List[Path] = typer.Option([], "--skills-dir"),
                  mine: List[str] = typer.Option([], "--mine"),
                  mail: List[str] = typer.Option([], "--mail"),
                  name: str = typer.Option("", "--name"),
                  languages: Optional[str] = typer.Option(None, "--languages", help="Owner language tags, such as zh,en"),
                  no_translate: bool = typer.Option(False, "--no-translate", help="Skip first-run page translations"),
                  archive_mail: bool = typer.Option(True, "--archive-mail/--no-mail-archive"),
                  write_mine: Optional[bool] = typer.Option(None, "--investigate/--no-investigate"),
                  all_history: bool = typer.Option(False, "--all-history", help="Map every available mail year; archive only recent bodies"),
                  investigate_all: bool = typer.Option(False, "--investigate-all", help="Select every mapped person and project"),
                  estimate_only: bool = typer.Option(False, "--estimate-only", help="Map and estimate the selected work without model turns or body archive"),
                  start_background: bool = typer.Option(True, "--start/--no-start", help="Install nightly upkeep after the first run"),
                  yes: bool = typer.Option(False, "--yes", help="Approve source access in a noninteractive run"),
                  first_people: Optional[int] = typer.Option(None, "--first-people", min=0),
                  first_projects: Optional[int] = typer.Option(None, "--first-projects", min=0),
                  first_orgs: Optional[int] = typer.Option(None, "--first-orgs", min=0),
                  first_skills: Optional[int] = typer.Option(None, "--first-skills", min=0)):
        init_rem_flow(ctx, days=days, skills_dir=skills_dir, mine=mine, mail=mail, name=name,
                      languages=languages, no_translate=no_translate, archive_mail=archive_mail,
                      write_mine=write_mine, all_history=all_history, investigate_all=investigate_all,
                      estimate_only=estimate_only, start_background=start_background, yes=yes,
                      first_people=first_people, first_projects=first_projects,
                      first_orgs=first_orgs, first_skills=first_skills)

    @rem.command("investigate", cls=V("co rem investigate"))
    def investigate_page(ctx: typer.Context,
                         target: str = typer.Argument("", metavar="KIND"),
                         name: str = typer.Argument("", metavar="NAME"),
                         handle: List[str] = typer.Option([], "--handle"),
                         days: Optional[int] = typer.Option(None, "--days", min=1),
                         quick: bool = typer.Option(False, "--quick", help="Bounded first pass for your own page"),
                         limit: Optional[int] = typer.Option(None, "--limit", min=0),
                         workers: Optional[int] = typer.Option(None, "--workers", "-w", min=1, max=32,
                                                               help="Number of concurrent investigation workers (default: limits.workers, 16; 1 with --limit/--budget)"),
                         budget: Optional[int] = typer.Option(None, "--budget", min=1, max=100),
                         list_only: bool = typer.Option(False, "--list"),
                         recent_days: Optional[int] = typer.Option(None, "--recent-days", min=1),
                         eval_dir: List[Path] = typer.Option([], "--eval-dir"),
                         retry_refused: bool = typer.Option(False, "--retry-refused"),
                         enrich: bool = typer.Option(False, "--enrich"),
                         insights: bool = typer.Option(False, "--insights"),
                         deepen: bool = typer.Option(False, "--deepen"),
                         rewrite: bool = typer.Option(False, "--rewrite"),
                         accept_rewrite: bool = typer.Option(False, "--accept-rewrite"),
                         discard_rewrite: bool = typer.Option(False, "--discard-rewrite"),
                         undo: bool = typer.Option(False, "--undo"),
                         email: str = typer.Option("", "--email"),
                         domain: List[str] = typer.Option([], "--domain"),
                         path: List[str] = typer.Option([], "--path"),
                         person: List[str] = typer.Option([], "--person"),
                         source: str = typer.Option("", "--source"),
                         new_only: bool = typer.Option(False, "--new"),
                         existing_only: bool = typer.Option(False, "--existing"),
                         all_pages: bool = typer.Option(False, "--all")):
        from ...rem.files import Notebook, RemError, read_json, state_path
        from ...rem import queue as rem_queue
        from ...rem.queue import CATEGORIES, order
        pages_limit = limit if limit is not None else 0
        runnable = (*CATEGORIES, "all")
        from ...rem.runner import RunFailed
        from ...rem.service import subscriptions
        from ...rem.config import read_config
        clients_for, progress = _mail_clients, _mail_progress

        def one(root, notebook, record):
            return _investigate_page(root, notebook, record, handle=handle, days=days, eval_dir=eval_dir,
                                     progress=progress, retry_refused=retry_refused)

        def by_source(root):
            # The pages one source reaches by handle, new ones first (#3331); an investigated page is appended to.
            from ...rem import onboard
            from ...rem.files import MAP_DAYS
            subs = subscriptions(root)
            if source not in subs:
                raise RemError(f"No source named {source}; see `co rem sources`")
            onboard.check_kinds(source, subs[source], ("people",))
            pages = onboard.touched(root, onboard.rows(root, source, subs[source], MAP_DAYS))
            picked = pages["new"] if new_only else pages["existing"] if existing_only else pages["new"] + pages["existing"]
            chosen = picked if pages_limit == 0 else picked[:pages_limit]
            again = ["investigate", "people", "--source", source]
            if list_only:
                return {"source": source, "new": pages["new"], "existing": pages["existing"]}, again
            notebook, done = Notebook(root), []
            for record in chosen:
                try:
                    one(root, notebook, record)
                    done.append({"page": record, "outcome": "accepted"})
                except RunFailed as error:
                    done.append({"page": record, "outcome": "refused", "why": str(error)})
                except RemError as error:
                    done.append({"page": record, "outcome": "failed", "why": str(error)})
            return ({"source": source, "investigated": done, "left": len(picked) - len(chosen)}, again,
                    any(row["outcome"] != "accepted" for row in done))

        def overview(root):
            from ...rem import census
            from ...rem.people_pages import queue as people_queue
            from .rem_people import owner_first
            state = read_json(state_path(root, "map.json"), {})
            owner = (state.get("owner") or {}).get("record")
            if not owner and not Notebook(root).list():
                return "No pages available to investigate: the map has not been built yet.", ["init"]
            rows = {}
            # Your own page first while it has never been investigated (#1943,
            # #1974); "has an Unknown" kept the Next line on it forever.
            first_lines = owner_first(ctx, root)
            from ...rem.queue import last_investigated
            book = Notebook(root)
            pending = bool(owner) and book.exists(owner) and last_investigated(book.read(owner)) is None
            if owner:
                rows["me"] = {"page": owner, "investigated": not pending}
            if first_lines:
                rows["first"] = first_lines
            # Written of mapped is the census `co rem status` counts (UI audit #3):
            # "Unfinished: 27" beside status's "27 of 28 written" counted pages
            # investigated this week, and an investigated page with new mail.
            # Those are "to refresh" now: written, and due another pass.
            found = census.pages(root)
            tally = census.counts(root, found)
            for category in CATEGORIES:
                # People: the same queue `investigate people --list` prints and runs (#1974).
                queue = ([row["record"] for row in people_queue(root)] if category == "people" else
                         [row["path"] for row in order(root, category) if not row["recent"]])
                counted = tally[CATEGORIES[category].split('/')[0]]
                rows[category] = {"written": counted["written"], "mapped": counted["mapped"],
                                  "to_refresh": sum(bool(found.get(record, {}).get("written")) for record in queue),
                                  "next": queue[:3]}
            first = next((c for c in CATEGORIES if rows[c]["next"]), None)
            return rows, (["investigate", "me"] if pending
                          else ["investigate", first] if first else ["list"])

        def by_category(root, category, effective_workers):
            ranked = (lambda: rem_queue.order_all(root)) if category == "all" else (lambda: order(root, category))
            queue = [row for row in ranked() if not row["recent"]]
            chosen = queue if pages_limit == 0 else queue[:pages_limit]
            if list_only:
                # Heaviest evidence first (UI audit #10): five 0-session projects
                # led the list above Corin's 274 mails, because his page was read
                # this week. A skipped page keeps its place, marked; the pages a
                # run takes are still in the order it takes them.
                rows = sorted(ranked(), key=lambda row: -row["weight"])
                if not ctx.obj["json"]:
                    rows = [_queued(row) for row in rows]
                return {"category": category, "order": rows}, ["investigate", category]
            from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
            notebook, done, stopped = Notebook(root), [], ""
            gate = budget_gate(root)
            if chosen:
                rem_look.line(f"Investigating {len(chosen)} of {len(queue)} pending {category} pages "
                              f"with up to {min(effective_workers, len(chosen))} workers.", err=True)

            def investigate_one(record):
                try:
                    one(root, notebook, record)
                    return {"page": record, "outcome": "accepted"}
                except RunFailed as error:
                    return {"page": record, "outcome": "refused", "why": str(error)}
                except RemError as error:
                    from ...rem.investigate import NothingNew
                    outcome = "nothing_new" if isinstance(error, NothingNew) else "failed"
                    return {"page": record, "outcome": outcome, "why": str(error)}

            if chosen:
                from ...rem.investigate import warm_session_windows
                warm_session_windows(root, subscriptions(root))
            pending, running = iter(chosen), {}
            with ThreadPoolExecutor(max_workers=effective_workers) as pool:
                while True:
                    while len(running) < effective_workers and not stopped:
                        row = next(pending, None)
                        if row is None:
                            break
                        stopped = gate()
                        if not stopped:
                            running[pool.submit(investigate_one, row["path"])] = row
                    if not running:
                        break
                    finished, _ = wait(running, return_when=FIRST_COMPLETED)
                    for future in finished:
                        running.pop(future)
                        outcome = future.result()
                        done.append(outcome)
                        rem_look.line(f"[{len(done)}/{len(chosen)}] {outcome['page']}: {outcome['outcome']}", err=True)
            if stopped:
                rem_look.line(f"Stopped: {stopped}", err=True)
            skipped = [row["path"] for row in ranked() if row["recent"]]
            accepted = [row["page"] for row in done if row["outcome"] == "accepted"]
            failed = any(row["outcome"] not in ("accepted", "nothing_new") for row in done)
            return ({"category": category, "pages": done, "left": max(len(queue) - len(accepted), 0),
                     **({"show_accepted": _next(ctx, ["show", accepted[0]])} if accepted else {}),
                     **({"skipped_recent": skipped} if skipped else {}),
                     **({"stopped": stopped} if stopped else {})},
                    ["logs"] if failed else ["show", accepted[0]] if accepted else ["list", category], failed)

        def budget_gate(root):
            """Before each page: the weekly safety floor or an explicit --budget."""
            from ...rem import quota
            from ...rem.config import read_config
            from ...rem.service import now, run_logs
            config = read_config(root)
            start, began = quota.read(config), now().isoformat()

            def gate():
                meter, logs = quota.read(config), run_logs(root)
                stop = quota.blocks(meter, quota.points_spent(logs, meter), config["limits"])
                if stop or not budget or "unknown" in meter or "unknown" in start:
                    return stop
                used = quota.run_spent(start, meter, logs, began)
                return f"this run has used {used} of its {budget}-point budget" if used >= budget else ""
            return gate

        def me(root):
            result, record = _investigate_me(root, days=days, quick=quick, handle=handle)
            return result, ["show", record]

        def topics(root, limit, list_only):
            """Every tag page that is due (#3140): shared by enough pages, unwritten or with new or changed pages."""
            from ...rem import tag_nodes
            due = tag_nodes.due(root)
            if list_only:
                return {"category": "tags", "order": due}, (["investigate", "tags"] if due else ["status"])
            report = tag_nodes.write_nodes(root, limit=limit or 50,
                                           say=lambda line: rem_look.line(line, err=True))
            return (report if ctx.obj["json"] else tag_nodes.summary(report)), (["logs"] if report["failed"] else ["open"]), \
                bool(report["failed"])

        def deepen_round(root, records):
            """Enrich, then insights, on the pages named or on the ones that need it most (`all`)."""
            from ...rem import depth
            extra = {"--enrich": enrich, "--insights": insights, "--rewrite": rewrite, "--quick": quick,
                     "--accept-rewrite": accept_rewrite, "--discard-rewrite": discard_rewrite, "--undo": undo,
                     "--retry-refused": retry_refused, "--list": list_only, "--budget": budget, "--workers": workers,
                     "--days": days, "--handle": handle, "--eval-dir": eval_dir, "--source": source,
                     "--recent-days": recent_days, "--limit": records and limit}
            wrong = [flag for flag, on in extra.items() if on]
            if wrong:
                raise RemError(f"--deepen does not take {wrong[0]}. It follows leads and adds insights by itself; "
                               "with all it takes --limit N, the number of pages")
            return depth.slot(root, records=records, pages=limit or None, stage=_depth_stage, say=rem_look.step), ["logs"]

        def run(root):
            nonlocal target
            from ...rem.named_pages import canonical
            target = canonical(target)  # topic and topics are the same words as tag and tags (#3140)
            config = read_config(root)
            effective_workers = workers if workers is not None else (1 if (limit or budget) else config["limits"]["workers"])
            steps = {"--enrich": enrich, "--insights": insights, "--rewrite": rewrite, "--accept-rewrite": accept_rewrite,
                     "--discard-rewrite": discard_rewrite, "--undo": undo}
            asked = [flag for flag, on in steps.items() if on]
            one_page = bool(name) or "/" in target
            if deepen and not one_page:
                if target != "all":
                    raise RemError("--deepen needs one page or all: co rem investigate person \"NAME\" --deepen, "
                                   "or co rem investigate all --deepen")
                return deepen_round(root, None)
            if asked and not one_page:
                raise RemError(f"{asked[0]} needs one page: co rem investigate person \"NAME\" {asked[0]}")
            if quick and not one_page and target != "me":
                raise RemError("--quick goes with me or one page: co rem investigate me --quick, or person \"NAME\" --quick")
            if retry_refused and not one_page:
                raise RemError("--retry-refused needs one page: co rem investigate person \"NAME\" --retry-refused")
            belongs = {"--email": (email, "person"), "--domain": (domain, "org"), "--person": (person, "org"), "--path": (path, "project")}
            for flag, (given, kind) in belongs.items():
                if given and not (target == kind and name):
                    raise RemError(f"{flag} goes with one {kind}: co rem investigate {kind} \"NAME\" {flag} …")
            if budget and target not in runnable and target not in ("tags", "topics"):
                raise RemError("--budget goes with a category: co rem investigate all --budget 10")
            if list_only and target not in runnable and target not in ("tags", "topics"):
                raise RemError("--list goes with a category: co rem investigate people --list "
                                "(or projects, orgs, skills)")
            if recent_days is not None and target != "people":
                raise RemError("--recent-days goes with people: co rem investigate people --recent-days 14")
            from ...rem import named_pages, tag_nodes
            if (new_only or existing_only or all_pages) and not source:
                raise RemError("--new, --existing and --all go with --source: co rem investigate people --source wechat --new")
            if source:
                if target not in ("", "people") or name:
                    raise RemError("--source goes with people: co rem investigate people --source NAME")
                return by_source(root)
            if not target:
                return overview(root)
            if name and target not in named_pages.KINDS:
                raise (named_pages.unknown_kind(target) if target not in named_pages.PLURALS else
                       RemError(f"{target} means every due page of that kind; for one page name its kind: "
                                f"co rem investigate {named_pages.PLURALS[target]} \"{name}\""))
            if target in named_pages.PLURALS and target not in runnable and target != "tags":
                raise RemError(f"{target} are not investigated as a batch; name one: "
                               f"co rem investigate {named_pages.PLURALS[target]} \"NAME\"")
            if (target not in named_pages.KINDS and target not in runnable and target not in ("me", "tags")
                    and "/" not in target):
                raise named_pages.unknown_kind(target)
            if target == "people":
                # An agent searching each person's prepared evidence (#1943, #1850).
                from .rem_people import run_people
                return run_people(ctx, root, limit=pages_limit, recent_days=recent_days or 14, days=days,
                                  list_only=list_only, gate=None if list_only else budget_gate(root),
                                  clients_for=clients_for, subscriptions=subscriptions, logged=_logged,
                                  workers=effective_workers)
            if target == "me":
                return me(root)
            if target == "tags":
                return topics(root, pages_limit or None, list_only)
            if target in runnable:
                return by_category(root, target, effective_workers)
            notebook = Notebook(root)
            # KIND NAME is one page (owner, 2026-11-19: a bare name is ambiguous); a path is the old form.
            try:
                record = (named_pages.resolve(root, target, name) if target in named_pages.KINDS
                          else _resolve_page(notebook, target, next_args=["investigate"]))
            except named_pages.NoSuchPage as missing:
                known = {"person": email, "org": domain, "project": path}
                if target not in known:
                    raise
                if not known[target]:
                    raise RemError(f"{missing}. If it has no page yet, say how to recognise it and it gets one: "
                                   + {"person": "--email ADDRESS", "org": "--domain DOMAIN", "project": "--path DIR"}[target])
                record, _ = _new_page(root, target, name, handle=handle, path=path, domain=domain, person=person, email=email)
                rem_look.step(f"Created {record}")
            if (insights or deepen) and not record.startswith(("people/", "orgs/", "projects/")):
                raise RemError(f"{'--deepen' if deepen else '--insights'} applies to people, orgs and projects pages")
            if deepen:
                return deepen_round(root, [record])
            slug = tag_nodes.topic_slug(root, record) if record.startswith("knowledge/") else ""
            if slug and not (accept_rewrite or discard_rewrite or undo):
                # A tag page (#3140): the pages carrying the tag are its material; written when missing, appended to.
                report = tag_nodes.write_nodes(root, only=slug)
                if report["failed"]:
                    raise RemError(f"{slug}: " + "; ".join(report["errors"])[:400])
                return ({**report, "tag": slug, "page": record} if ctx.obj["json"] else
                        f"Investigated the tag {slug}: {record}"), ["show", record]
            from ...rem import page_versions
            if len(asked) > 1 and set(asked) - {"--enrich", "--insights", "--rewrite"}:
                raise RemError("Use one of --accept-rewrite, --discard-rewrite and --undo at a time")
            if accept_rewrite or discard_rewrite or undo:
                action = (page_versions.accept_rewrite if accept_rewrite else
                          page_versions.discard_rewrite if discard_rewrite else page_versions.undo)
                return action(root, record), ["show", record]
            result = _page_steps(root, record, enrich=enrich, insights=insights, rewrite=rewrite, handle=handle, days=days,
                                 eval_dir=eval_dir, progress=progress, retry_refused=retry_refused)
            if isinstance(result, str):
                return result, ["show", record]
            if rewrite and result["rewrite"].get("lost"):
                return result, ["investigate", record, "--accept-rewrite"]
            return result, ["show", result["report"] if record.startswith("skills/") else record]
        retry = ["investigate", *([target] if target else []), *([name] if name else []),
                 *(["--days", str(days)] if days is not None else []),
                 *(["--quick"] if quick else []),
                 *(["--retry-refused"] if retry_refused else []),
                 *(["--enrich"] if enrich else []), *(["--insights"] if insights else []),
                 *(["--deepen"] if deepen else []), *(["--rewrite"] if rewrite else [])]
        from .rem_output import depth_summary
        _handle(ctx, run, ["investigate"], retry=retry, resume=retry, draw=depth_summary if deepen else None)

    @rem.command("enrich", help="Old name for `co rem investigate KIND NAME --enrich`; retained as a compatibility alias.")
    def enrich_page(ctx: typer.Context, page: str = typer.Argument(..., metavar="PAGE")):
        from ...rem.files import Notebook

        def operation(root):
            record = _resolve_page(Notebook(root), page)
            # #3105: enrich is a step of investigate now; say so once, then do it.
            rem_look.line("co rem enrich moved: it runs co rem investigate KIND NAME --enrich "
                          f"(co rem investigate {record} --enrich).", err=True)
            result = _page_steps(root, record, enrich=True)
            return (result, ["show", record])

        retry = ["investigate", page, "--enrich"]
        _handle(ctx, operation, retry, retry=retry, resume=retry)

    @rem.command("muse", help="Old name for `co rem investigate KIND NAME --insights`; retained as a compatibility alias.")
    def muse_page(ctx: typer.Context, page: str = typer.Argument(..., metavar="PAGE")):
        from ...rem.files import Notebook

        def operation(root):
            record = _resolve_page(Notebook(root), page)
            _moved(ctx, "muse", ["investigate", record, "--insights"])
            return ({"page": record, **_step_result(_depth_stage(root, record, "muse", quiet=False), "result")},
                    ["show", record])

        retry = ["muse", page]
        _handle(ctx, operation, retry, retry=retry, resume=retry)

    @rem.command("deepen", help="Old name for `co rem investigate all --deepen`; retained as a compatibility alias.")
    def deepen_pages(ctx: typer.Context,
                     page: Optional[List[str]] = typer.Argument(None, metavar="PAGE..."),
                     pages: int = typer.Option(None, "--pages", min=1)):
        from ...rem import depth
        from ...rem.files import Notebook
        from .rem_output import depth_summary

        def operation(root):
            notebook = Notebook(root)
            records = [_resolve_page(notebook, selector) for selector in page] if page else None
            _moved(ctx, "deepen", ["investigate", records[0] if records else "all", "--deepen",
                                   *(["--limit", str(pages)] if pages and not records else [])])
            return depth.slot(root, records=records, pages=pages, stage=_depth_stage, say=rem_look.step), ["logs"]
        _handle(ctx, operation, ["investigate", "all", "--deepen"], draw=depth_summary)

    # ------------------------------------------------------------------- Read

    @rem.command("open", cls=V("co rem open"))
    def open_page(ctx: typer.Context,
                  launch: bool = typer.Option(True, "--launch/--no-launch"),
                  live: bool = typer.Option(False, "--live"),
                  local: bool = typer.Option(False, "--local"),
                  morning: bool = typer.Option(False, "--morning"),
                  pair: bool = typer.Option(False, "--pair")):
        from ...rem import reader

        def operation(root):
            from connectonion.project import selected_identity_dir
            from connectonion import address

            # The live view reads the default notebook through the co ai identity
            # (#1637); a custom --root is never assumed to belong to it.
            identity = (address.load(selected_identity_dir())
                        if ctx.obj["default_root"] and root.is_dir() else None)
            owner = identity and identity["address"]
            if ctx.obj["default_root"] and root.is_dir() and launch and not morning and not local:
                _reconcile_upgrade_scheduler()
            # A first render, with no saved page to show, says how it is going (stderr).
            if morning:
                result = reader.open_morning(root, owner, launch=launch)
            elif local:
                result = reader.open_snapshot(root, launch=launch, say=rem_look.step)
            elif live or pair:
                result = reader.live_or_snapshot(root, owner, live=True, launch=launch and not pair,
                                                 say=rem_look.step, pair=pair)
            else:
                result = reader.local_or_snapshot(root, owner, launch=launch, say=rem_look.step)
            return result, ["status"] if launch else ["open"], bool(result.get("live_startup_failed"))
        _handle(ctx, operation, ["doctor"])

    @rem.command("upgrade", cls=V("co rem upgrade"))
    def upgrade_cli(ctx: typer.Context,
                    action: str = typer.Argument("status"),
                    channel: str = typer.Option("", "--channel"),
                    pin: str = typer.Option("", "--pin"),
                    at: str = typer.Option("", "--time"),
                    morning_time: str = typer.Option("", "--morning-time"),
                    disable_morning: bool = typer.Option(False, "--disable-morning"),
                    dry_run: bool = typer.Option(False, "--dry-run"),
                    scheduled: bool = typer.Option(False, "--scheduled")):
        from ...rem import auto_upgrade
        from ...rem.files import RemError

        def operation(root):
            if action not in ("status", "run", "enable", "disable", "morning"):
                raise RemError("Action must be status, run, enable, disable or morning")
            if action == "status":
                install = auto_upgrade.detect_install_method()
                config = auto_upgrade.read_upgrade_config()
                job = auto_upgrade.DailyUpgradeScheduler().describe()
                return {
                    "install": install,
                    "config": config,
                    "last": auto_upgrade.read_upgrade_state(),
                    "upgrade_job": job,
                    "effective_state": _upgrade_schedule_state(config, install, job),
                    "morning_job": auto_upgrade.MorningReaderScheduler().describe(),
                }, ["upgrade", "run", "--dry-run"]
            if action == "run":
                result = auto_upgrade.run_atomic_upgrade(root=root, dry_run=dry_run, scheduled=scheduled)
                failed = result.get("outcome") == "failed"
                return result, ["status"], failed
            if action == "enable":
                cfg = auto_upgrade.read_upgrade_config()
                if channel:
                    cfg["channel"] = channel
                    if channel != "pinned":
                        cfg["pinned_version"] = None
                if pin:
                    cfg["channel"] = "pinned"
                    cfg["pinned_version"] = pin
                if at:
                    cfg["time"] = at
                cfg["enabled"] = True
                saved = auto_upgrade.write_upgrade_config(cfg)
                install = auto_upgrade.detect_install_method()
                scheduler = auto_upgrade.DailyUpgradeScheduler()
                state = _upgrade_schedule_state(saved, install, scheduler.describe())
                if state["reason"] in ("pinned", "unsupported install", "unsupported scheduler"):
                    return {"config": saved, "effective_state": state}, ["upgrade", "status"]
                hour, minute = map(int, saved["time"].split(":"))
                job = scheduler.install(hour=hour, minute=minute)
                return {"config": saved, "job": job}, ["upgrade", "status"]
            if action == "disable":
                cfg = auto_upgrade.read_upgrade_config()
                cfg["enabled"] = False
                saved = auto_upgrade.write_upgrade_config(cfg)
                removed = auto_upgrade.DailyUpgradeScheduler().uninstall()
                return {"config": saved, "removed": removed}, ["upgrade", "status"]
            # action == "morning"
            cfg = auto_upgrade.read_upgrade_config()
            if disable_morning:
                cfg["morning_open"] = {"enabled": False, "time": None, "source": "none"}
                saved = auto_upgrade.write_upgrade_config(cfg)
                removed = auto_upgrade.MorningReaderScheduler().uninstall()
                return {"config": saved, "removed": removed}, ["upgrade", "status"]
            chosen = morning_time or (cfg["morning_open"].get("time") or "")
            if not chosen:
                raise RemError("Pass --morning-time HH:MM to enable morning REM reader open, or --disable-morning to turn it off")
            cfg["morning_open"] = {"enabled": True, "time": chosen, "source": "explicit"}
            saved = auto_upgrade.write_upgrade_config(cfg)
            hour, minute = map(int, chosen.split(":"))
            job = auto_upgrade.MorningReaderScheduler().install(hour=hour, minute=minute)
            return {"config": saved, "job": job}, ["upgrade", "status"]

        _handle(ctx, operation, ["doctor"])

    @rem.command("headlines", cls=V("co rem headlines"))
    def headlines(ctx: typer.Context, write: bool = typer.Option(False, "--write", help="Generate and save missing headlines and Bot roles")):
        from ...rem.headlines import backfill
        def operation(root):
            report = backfill(root, write)
            next_step = ["headlines", "--write"] if report["pending"] and not write else ["open"]
            return report, next_step

        _handle(ctx, operation, ["headlines"])

    @night_stage("translate")
    def translate_page(ctx: typer.Context, page: str = typer.Argument(""),
                       to: str = typer.Option("", "--to", help="Language tag; defaults to the language you read REM in"),
                       all_pages: bool = typer.Option(False, "--all", help="Old spelling of translating every page"),
                       category: str = typer.Option("", "--category", help="Only this category's pages")):
        from ...rem.files import CATEGORIES, Notebook, RemError
        from ...rem.languages import native_name, owner_language
        from ...rem.translate import checked_language, claim, plan, release, translate

        def operation(root):
            if page and (all_pages or category):
                raise RemError("Name one PAGE, or leave it out to translate every page; --all and --category go without PAGE")
            if category and category not in CATEGORIES:
                raise RemError("--category must be one of " + ", ".join(CATEGORIES))
            # The one owner-language rule (#2989): the language the reader and drafts use.
            language = to or owner_language(root) or ""
            if not language or (not to and language.split("-")[0].lower() == "en"):
                raise RemError("REM reads your notebook in English, the language pages are written in; "
                               "name another with --to LANGUAGE")
            checked_language(language)
            if page:
                record = _resolve_page(Notebook(root), page)
                return translate(root, record, language), ["show", record]
            import sys
            total, pending = plan(root, language, category)
            # An agent reading help runs commands to see what they do; this one spends. Without a
            # terminal it starts only when asked for by name.
            if pending and not all_pages and not sys.stdin.isatty():
                raise RemError(f"Translating every page not yet in {native_name(language)} is {len(pending)} pages, "
                               "one model turn each; add --all to start it")
            claim(root)
            try:
                return _translate_every(ctx, root, language, total, pending)
            finally:
                release(root)
        _handle(ctx, operation, ["list"])

    def _translate_every(ctx, root, language, total, pending):
        """Every page not yet in `language`, one model turn each, stopping at the quota floor."""
        from ...rem.config import read_config
        from ...rem.languages import native_name
        from ...rem.translate import quota_floor, translate_pages
        config = read_config(root)
        say = None if ctx.obj["json"] else typer.echo
        if say:
            say(f"{total - len(pending)} of {total} pages already read in {native_name(language)}; "
                f"translating {len(pending)}…" if pending else
                f"All {total} pages already read in {native_name(language)}; nothing to translate.")
        step = iter(range(1, len(pending) + 1))
        result = translate_pages(root, language, pending, workers=config["limits"]["workers"],
                                 say=say and (lambda line: say(f"[{next(step)}/{len(pending)}] {line}")),
                                 floor=quota_floor(root, config))
        result.update(total=total, current=total - len(pending) + result["translated"] + result["cached"])
        summary = (", ".join(f"{result[outcome]} {outcome}" for outcome in ("translated", "cached", "failed"))
                   + f". {result['current']} of {total} pages now read in {native_name(language)}.")
        if result.get("halted"):
            summary += f"\nStopped at {result['current']} of {total}: {result['halted']}."
        return result if ctx.obj["json"] else summary, ["open"], bool(result["failed"])

    @rem.command("privacy-migrate", cls=V("co rem privacy-migrate"))
    def privacy_migrate(ctx: typer.Context, undo: bool = typer.Option(False, "--undo")):
        """Move existing privacy labels to page tags, or restore the original pages."""
        from ...rem.files import maintenance_lock
        from ...rem.tags import migrate_privacy, undo_privacy_migration

        def operation(root):
            with maintenance_lock(root):
                changed = undo_privacy_migration(root) if undo else migrate_privacy(root)
            return {"changed": changed}, ["status"]
        _handle(ctx, operation, ["status"])

    @night_stage("tag")
    def tag_pages(ctx: typer.Context, kind: str = typer.Argument("", metavar="KIND"),
                  name: str = typer.Argument("", metavar="NAME"),
                  pages: int = typer.Option(200, "--pages", min=1, help="Tag at most N pages that have no tag"),
                  dry_run: bool = typer.Option(False, "--dry-run", help="Count what would change; no model")):
        from ...rem import named_pages, tag_nodes
        from ...rem.files import RemError
        from ...rem.tag_stage import summary, tag_pages as run_tagging

        def operation(root):
            say = None if ctx.obj["json"] else typer.echo
            if dry_run:
                from ...rem.tag_stage import candidates as untagged
                plan = {**tag_nodes.dry_run(root), "untagged_waiting": len(untagged(root))}
                plan.pop("members")
                text = (f"{plan['untagged_waiting']} pages wait for tags · {plan['tags_linked_to_pages']} tags link to a "
                        f"person, organisation or project page · {plan['tag_pages_possible']} tags get a tag page "
                        f"({plan['waiting']} due) · {plan['single_page_tags']} tags on one page stay links")
                return (plan if ctx.obj["json"] else text), ["tag"]
            word = named_pages.canonical(kind)
            if word and word not in named_pages.KINDS:
                raise named_pages.unknown_kind(kind)
            if word == "tag":
                raise RemError("A tag's page is written by investigate: co rem investigate tag \"NAME\"")
            only = [named_pages.resolve(root, word, name)] if word else None
            report = run_tagging(root, limit=pages, say=say, only=only)
            # Tags that name a person, organisation or project are links to those pages (#3140); the rest that
            # two or more pages share get tag pages, written by investigate.
            report.update(linked=len(tag_nodes.pages_for_tags(root)), tag_pages_due=len(tag_nodes.due(root)))
            text = summary(report) + (f"\n{report['linked']} tags link to a person, organisation or project page; "
                                      f"{report['tag_pages_due']} tag pages are due: co rem investigate tags")
            return (report if ctx.obj["json"] else text), (["investigate", "tags"] if report["tag_pages_due"] else ["open"]), \
                bool(report["failed"])
        _handle(ctx, operation, ["status"])

    def scan_sources(ctx, what, *, days=150, min_mails=3, min_people=2, mine=()):
        """What the raw sources hold, before any page is made or any source approved. No model."""
        from ...rem.files import RemError
        from ...rem.scan import scan_orgs, scan_people, scan_projects
        from ...rem.service import mail_client, subscriptions

        def run(root):
            if what == 'topics':
                from ...rem.topic_map import scan_topics
                from ...rem.files import Notebook
                return scan_topics(Notebook(root), backfill=True), ['investigate', 'topics', '--list']
            if what == "projects":
                rows = scan_projects(subscriptions(root), days, root)
                return rows, (["stub", "project", rows[0]["name"], "--path", rows[0]["path"]]
                              if rows else ["sources"])
            if what not in ("people", "orgs"):
                raise RemError("--scan takes people, orgs, projects or topics")
            clients = {k: mail_client(k) for k in ("outlook", "gmail")}
            rows = [p for p in scan_people(clients, days, set(mine)) if p["mails"] >= min_mails]
            if what == "orgs":
                own = set(mine) | {a for c in clients.values() for a in c.my_addresses()}
                orgs = scan_orgs(rows, min_people=min_people, own_addresses=own)
                return orgs, (["stub", "org", orgs[0]["domain"], "--domain", orgs[0]["domain"]]
                              if orgs else ["sources"])
            return rows, (["stub", "person", rows[0]["name"] or rows[0]["address"],
                           "--email", rows[0]["address"], "--handle", rows[0]["address"]]
                          if rows else ["sources"])
        _handle(ctx, run, ["status"])

    def map_skill_pages(ctx, skills_dir):
        from ...rem.files import Notebook
        from ...rem.skill_map import map_skills
        _handle(ctx, lambda root: (map_skills(Notebook(root), skills_dir or None), ["list", "skills"]), ["status"])

    def map_topic_pages(ctx, *, dry_run, propose):
        from ...rem.files import Notebook
        from ...rem.topic_map import backfill_topics
        _handle(ctx, lambda root: (backfill_topics(Notebook(root), dry_run=dry_run, propose=propose),
                                  ["investigate", "topics", "--list"]), ["status"])

    @rem.command("map", cls=V("co rem map"))
    def map_source(ctx: typer.Context, kind: str = typer.Argument("", metavar="KIND"),
                   source: str = typer.Option("", "--source"),
                   dry_run: bool = typer.Option(False, "--dry-run"),
                   skills_dir: List[Path] = typer.Option([], "--skills-dir"),
                   propose: bool = typer.Option(False, "--propose"),
                   scan: bool = typer.Option(False, "--scan"),
                   days: Optional[int] = typer.Option(None, "--days", min=1),
                   min_mails: Optional[int] = typer.Option(None, "--min-mails"),
                   min_people: Optional[int] = typer.Option(None, "--min-people"),
                   mine: List[str] = typer.Option([], "--mine")):
        thresholds = {"--days": days, "--min-mails": min_mails, "--min-people": min_people, "--mine": mine or None}
        for flag, given, fits, where in (
                ("--skills-dir", skills_dir, kind == "skills", "co rem map skills --skills-dir DIR"),
                ("--propose", propose, kind == "topics", "co rem map topics --propose"),
                ("--source", source, kind not in ("skills", "topics") and not scan, "co rem map people --source NAME"),
                ("--dry-run", dry_run, kind != "skills" and not scan, "co rem map people --dry-run"),
                *((flag, value is not None, scan, f"co rem map people --scan {flag} …") for flag, value in thresholds.items())):
            if given and not fits:
                raise typer.BadParameter(f"{flag} does not fit here; use it as in: {where}")
        if scan:
            return scan_sources(ctx, kind or "people", days=days or 150, min_mails=3 if min_mails is None else min_mails,
                                min_people=2 if min_people is None else min_people, mine=mine)
        if kind == "skills":
            return map_skill_pages(ctx, skills_dir)
        if kind == "topics":
            return map_topic_pages(ctx, dry_run=dry_run, propose=propose)
        # One source's pages, by the kinds it yields (#3331). No model; adds pages and handles only.
        from ...rem import onboard
        from ...rem.files import MAP_DAYS, RemError
        from ...rem.service import subscriptions

        def operation(root):
            if kind == "devices":
                return _map_devices(ctx, root, source, dry_run)
            if kind and kind not in onboard.KIND_WORDS:
                raise RemError(f"KIND is one of {', '.join(onboard.KIND_WORDS)}, skills, topics, devices: co rem map people --source wechat")
            if not kind and not source:
                raise RemError("Name a source or a kind: co rem map people --source wechat, or co rem map people")
            subs = subscriptions(root)
            if source and source not in subs:
                raise RemError(f"No source named {source}; see `co rem sources`")
            names = [source] if source else [n for n, sub in subs.items()
                                             if sub.get("enabled") and sub.get("consented") and kind in onboard.yields(sub)]
            report = {}
            for name in names:
                sub = subs[name]
                if not (sub.get("enabled") and sub.get("consented")):
                    raise RemError(f"{name} is not enabled and approved; run `co rem sources add {name}`")
                kinds = onboard.check_kinds(name, sub, (kind,) if kind else ())
                # A real map leaves the same state the night does: activity, the queue, the mapped record (#3368).
                report[name] = (onboard.plan(root, onboard.rows(root, name, sub, MAP_DAYS), kinds, write=False) if dry_run
                                else onboard.onboard(root, name, sub, MAP_DAYS, kinds))
            follow = ["investigate", "people", "--source", source or (names[0] if names else ""), "--new"]
            if ctx.obj["json"]:
                return {"dry_run": dry_run, "sources": report}, follow
            return _map_summary(report, dry_run), follow

        _handle(ctx, operation, ["sources"])

    @rem.command("show", cls=V("co rem show"))
    def show_record(ctx: typer.Context, record: str = typer.Argument(...)):
        from ...rem.files import CATEGORIES, Notebook
        category = record.split("/")[0]
        recovery = ["list", category] if category in CATEGORIES else ["list"]
        def operation(root):
            nonlocal category
            page = record
            if record == "me":
                # The same owner `investigate me` uses; `show me` used to be
                # read as a page called "me" and refused.
                page = _owner_page(root)
                category = page.split("/")[0]
            elif not record.endswith(".md"):
                from ...rem.mail_store import cited, written_out
                if mail := cited(root, record):
                    return written_out(mail), ["list"]
                page = _resolve_page(Notebook(root), record)
                category = page.split("/")[0]
            from ...rem.merge import resolve
            text = Notebook(root).read(resolve(root, page))
            return text, (["investigate", "me" if record == "me" else page] if "Unknown" in text else ["list", category])
        _handle(ctx, operation, recovery)

    def list_pages(ctx, category="", *, aliases=False, review=False, table=False, company="", open_only=False, sort="activity"):
        """`co rem search` without words: a category's pages, or every category with its count."""
        from ...rem.files import CATEGORIES, Notebook, RemError
        from ...rem.map import needs_review

        def operation(root):
            if table:
                return _people_table(ctx, root, category, company=company, open_only=open_only, sort=sort)
            notebook = Notebook(root)
            if aliases:
                if category not in ("", "people"):
                    raise RemError("--aliases goes with people")
                people = notebook.people()
                return people, (["show", people[0]["path"]] if people else ["init"])
            held = needs_review(root)
            if review:
                if category not in ("", "people"):
                    raise RemError("--review goes with people")
                if not held and not ctx.obj["json"]:
                    return "No people are waiting for review.", ["list", "people"]
                return sorted(held), (["show", min(held)] if held else ["list", "people"])
            if not category:
                counts = {name: count for name in CATEGORIES if (count := len(set(notebook.list(name)) - held))}
                return (counts, ["list", next(iter(counts))]) if counts else ([], ["init"])
            from ...rem.queue import by_weight
            records = [record for record in by_weight(root, notebook.list(category)) if record not in held]
            if not records and category == "people" and not ctx.obj["json"]:
                from ...rem.files import state_path
                from ...rem.service import mail_available
                # Right after init this said "Run init to build the map", to
                # someone who just had. People come only from a mailbox.
                if state_path(root, "map.json").is_file() and not any(
                        mail_available(kind) for kind in ("gmail", "outlook")):
                    return ("No people yet: people pages come from a connected mailbox, and none is "
                            "connected. Connect one with co auth google or co auth microsoft; "
                            "background updates prepare people pages after sign-in."), ["sources"]
            return records, (["show", records[0]] if records else ["list"])
        from .rem_table import draw, names
        order = "most recent contact first" if sort in ("activity", "last_contact") else "by " + sort.replace("_", " ")

        def drawn(rows):
            if table:
                return draw(rows, order)
            # A category's pages by title, the path beside it; the counts, aliases and review keep their layout.
            if category and not (aliases or review) and isinstance(rows, list) and rows:
                return names(Notebook(ctx.obj["root"]), rows)
            return None
        _handle(ctx, operation, ["list"], draw=drawn)

    @rem.command("search", cls=V("co rem search"))
    def search_records(ctx: typer.Context, query: str = typer.Argument(""),
                       within: str = typer.Option("", "--in"),
                       old_type: str = typer.Option("", "--type"),
                       mail: bool = typer.Option(False, "--mail"),
                       aliases: bool = typer.Option(False, "--aliases"),
                       review: bool = typer.Option(False, "--review"),
                       table: bool = typer.Option(False, "--table", help="People as a table: company, role, email, "
                                                  "phone, last contact, mails, what is open"),
                       company: str = typer.Option("", "--company", help="With --table: only this company"),
                       open_only: bool = typer.Option(False, "--open", help="With --table: only people with "
                                                      "something open"),
                       sort: str = typer.Option("activity", "--sort", help="With --table: activity (default), name, company, role, "
                                                "last_contact, mails or open_threads")):
        from ...rem.files import Notebook, RemError
        if not query and not mail:
            return list_pages(ctx, within or old_type, aliases=aliases, review=review, table=table, company=company,
                              open_only=open_only, sort=sort)

        def operation(root):
            layout = next((flag for flag, on in (("--aliases", aliases), ("--review", review), ("--table", table)) if on), "")
            if layout:
                raise RemError(f"{layout} lists people and takes no words: co rem search --in people {layout}")
            if mail:
                from ...rem.mail_store import search
                found = search(root, query)
                return found, ["show", found[0]["source"]] if found else ["list"]
            found = Notebook(root).search(query, within or old_type)
            return found, ["show", found[0]["record"]] if found else ["list"]
        _handle(ctx, operation, ["list"])

    @rem.command("edit", cls=V("co rem edit"))
    def edit_page(ctx: typer.Context, page: str = typer.Argument(..., metavar="PAGE"),
                  body_file: Optional[Path] = typer.Option(None, "--body-file"),
                  undo: bool = typer.Option(False, "--undo")):
        from ...rem import page_edit, page_versions
        from ...rem.files import Notebook

        def operation(root):
            book = Notebook(root)
            record = _owner_page(root) if page == "me" else _resolve_page(book, page)
            if undo:
                result = page_versions.undo(root, record)
            elif body_file or not sys.stdin.isatty():
                text = body_file.read_text(encoding="utf-8") if body_file else sys.stdin.read()
                result = page_edit.edit(root, record, text)
            else:
                page_edit.check(book, record)
                before = book.read(record)
                result = _in_editor(record, before, lambda text: page_edit.edit(root, record, text, seen=before))
            if result.get("changed"):
                result["undo"] = _next(ctx, ["edit", record, "--undo"])
            return result, ["show", record]
        _handle(ctx, operation, ["list"])

    @rem.command("delete", cls=V("co rem delete"))
    def delete_page(ctx: typer.Context, page: str = typer.Argument(..., metavar="PAGE"),
                    undo: bool = typer.Option(False, "--undo")):
        from ...rem import page_edit
        from ...rem.files import Notebook

        def operation(root):
            if undo:
                result = page_edit.undelete(root, page)
                return result, ["show", result["record"]]
            record = _owner_page(root) if page == "me" else _resolve_page(Notebook(root), page)
            result = page_edit.delete(root, record)
            return {**result, "undo": _next(ctx, ["delete", record, "--undo"])}, ["list", record.split("/")[0]]
        _handle(ctx, operation, ["list"])

    @rem.command("merge", cls=V("co rem merge"))
    def merge_pages(ctx: typer.Context, kept: str = typer.Argument(""), old: str = typer.Argument(""),
                    reason: str = typer.Option("manual merge", "--reason", "-r"),
                    undo: str = typer.Option("", "--undo", metavar="OLD")):
        from ...rem.files import Notebook, RemError, archive_path, maintenance_lock
        from ...rem.merge import merge_into, resolve, undo_merge
        if undo and kept:
            raise typer.BadParameter("--undo takes only the merged page: co rem merge --undo OLD")
        if not undo and not old:
            raise typer.BadParameter("Give two pages: co rem merge KEPT OLD")

        def undo_operation(root):
            with maintenance_lock(root):
                return undo_merge(Notebook(root), undo), ["show", undo]

        def operation(root):
            with maintenance_lock(root):
                notebook = Notebook(root)
                target_kept, target_old = resolve(root, kept), resolve(root, old)
                if target_kept == target_old:
                    raise RemError("Choose two different pages to merge")
                for page in (target_kept, target_old):
                    if not notebook.exists(page):
                        raise RemError(f"Record not found: {page}; list the notebook for current record paths")
                result = merge_into(notebook, target_kept, target_old, reason)
                archived = archive_path(root, target_old).relative_to(root).as_posix()
                return {**result, "archived": archived}, ["show", target_kept]

        _handle(ctx, undo_operation if undo else operation, ["list"])

    @rem.command("person", cls=V("co rem person"))
    def person_mark(ctx: typer.Context, handle: str = typer.Argument(..., metavar="HANDLE"),
                    not_person: bool = typer.Option(False, "--not-person"),
                    person: bool = typer.Option(False, "--person"),
                    reset: bool = typer.Option(False, "--reset")):
        # The reader's 不是人 / 是人 from the command line (#3355): an agent can classify a contact too.
        from ...rem.files import RemError, person_handle
        from ...rem.threads import mark_person

        def operation(root):
            if sum((not_person, person, reset)) != 1:
                raise RemError("Choose one: --not-person, --person or --reset")
            value = handle.strip()
            if not person_handle(value):
                raise RemError("HANDLE is one mail address or chat handle (a WeChat or WhatsApp id), never a pattern")
            mark = False if not_person else True if person else None
            marks = mark_person(root, value, person=mark)
            return {"handle": value.casefold(), "person": mark, "mark": marks.get(value.casefold(), "rules")}, ["list", "people"]

        _handle(ctx, operation, ["list", "people"])

    # -------------------------------------------------------- Keep it current

    @rem.command("history", cls=V("co rem history"))
    def history(ctx: typer.Context, archive: bool = typer.Option(False, "--archive")):
        from ...rem.codex_history import archive_history, internal_threads

        def operation(root):
            if archive:
                value = archive_history(root, progress=_history_progress)
                return value, ["status"]
            return {"internal_conversations": len(internal_threads(root))}, ["history", "--archive"]

        _handle(ctx, operation, ["history"])

    @rem.command("start", cls=V("co rem start"))
    def start_rem(ctx: typer.Context, yes: bool = typer.Option(False, "--yes")):
        from ...rem import schedule as rem_schedule
        from ...rem.files import RemError
        from ...rem.service import start

        def confirm(summary):
            return _start_consent(ctx, summary, yes=yes)

        def operation(root):
            result = start(root, confirm=confirm, scheduler=rem_schedule.default_scheduler(root, for_start=True),
                           history_progress=_history_progress, report_unchanged=sys.stdin.isatty())
            if not result["started"]:
                raise RemError("Start was not confirmed; nothing was read or installed")
            first = result.get("first_batch") or {}
            if first.get("outcome") == "failed":
                # The schedule is installed, but the first update did not work; exit 0
                # here let `start && ...` walk past it (seen on a real notebook).
                result["attention"] = (f"The schedule is installed, but the first update failed: "
                                       f"{first.get('error')}")
                _emit(ctx, result, ["logs", first["id"]], failed=True)
            if result.get("first_batch") is None and not ctx.obj["json"]:
                # Global setup can record consent without a first batch.
                result["first_batch"] = "Queued for the next scheduled run."
            return result, ["status"]

        _handle(ctx, operation, ["start", "--yes"] if not yes else ["doctor"])

    @rem.command("stop", cls=V("co rem stop"))
    def stop_rem(ctx: typer.Context):
        from ...rem import live_host, schedule as rem_schedule
        from ...rem.service import stop

        def operation(root):
            result = stop(root, scheduler=rem_schedule.default_scheduler(root))
            if live_host.host_agent_installed():
                unloaded = live_host.uninstall_host_agent()
                if unloaded:
                    result = {**result, "host_agent_unloaded": True}
            return result, ["status"]

        _handle(ctx, operation, ["status"])

    @rem.command("status", cls=V("co rem status"))
    def inspect_status(ctx: typer.Context, verbose: bool = typer.Option(False, "--verbose"),
                       show_private: bool = typer.Option(False, "--show-private")):
        from ...rem import auto_upgrade, codex_schedule
        from ...rem.config import read_config
        from ...rem.service import status
        from .rem_status import status_next

        def operation(root):
            value = status(root, include_quota=True, cached=True)
            if value.get("configured"):
                value["schedule_window"] = codex_schedule.describe_schedule_window(read_config(root))
            last_upgrade = auto_upgrade.read_upgrade_state()
            if last_upgrade:
                value["auto_upgrade"] = last_upgrade
            # Keep the CLI's JSON contract; translation coverage, schedule window,
            # and auto-upgrade status are drawn on the status card (and exposed
            # directly via `co rem upgrade status --json`).
            if ctx.obj["json"]:
                value.pop("translation_coverage", None)
                value.pop("schedule_window", None)
                value.pop("auto_upgrade", None)
            next_step = status_next(value)
            if value.get("configured"):
                from ...rem.attention import attention
                found = attention(root, str(value.get("state", "")), next_step)
                next_step = found["attention"][0]["next"] if found["attention"] else next_step
                value.update(found, attention=[{**item, "next": _next(ctx, item["next"])} for item in found["attention"]])
            return value, next_step
        from ...rem.tags import held
        # The card asks for the run logs, the queues and the census again after
        # `status` returns; one hold across both reads the notebook once (#3514).
        with held(ctx.obj["root"]):
            _handle(ctx, operation, ["config"],
                    draw=_card(ctx, verbose, show_private))

    def _mark_record_kept(root, value):
        """The result with record_kept: False when the run its summary names was never written.

        The summary names `run.id`, else the batch's own id (rem_output.sync_summary).
        """
        from ...rem.files import state_path
        if not isinstance(value, dict):
            return value
        batch = value.get("maintenance") if isinstance(value.get("maintenance"), dict) else value
        named = (value.get("run") or {}).get("id") or batch.get("id")
        if named and not state_path(root, f"runs/{named}.json").is_file():
            return {**value, "record_kept": False}
        return value

    def _sync(ctx, source, with_person, dry_run, scheduled, all_pending, days, *, collect_only=False):
        from ...rem.files import RemError
        from ...rem.service import run_sync, scheduled_skip

        finished = []
        again = ["collect", *(["--source", source] if source else []),
                 *(["--with", with_person] if with_person else [])] if collect_only else ["sync"]

        def progress(number, record):
            # A backfill ran 37 minutes over five batches with no output at all
            # (#1957). One line per batch, on stderr so --json stays one document.
            finished.append(record)
            rem_look.line(f"Batch {number}: {record['items']} items, {len(record.get('changed') or [])} pages "
                       f"changed, {record.get('runner_attempts', 0)} model calls, {record.get('seconds')}s "
                       f"({record['outcome']})", err=True)

        def operation(root):
            if collect_only or dry_run or source or with_person or all_pending:
                try:
                    record = run_sync(root, source=source, with_person=with_person, dry_run=dry_run,
                                      scheduled=scheduled, all_pending=all_pending, on_batch=progress,
                                      say=lambda text: rem_look.step(text))
                except KeyboardInterrupt:
                    # Ctrl-C exited 130 with nothing said; the finished batches are
                    # kept, and the interrupted one reads again next time.
                    pages = len({page for record in finished for page in record.get("changed") or []})
                    rem_look.line(f"Stopped: {len(finished)} batch{'es' if len(finished) != 1 else ''} finished "
                               f"({sum(r['items'] for r in finished)} items, {pages} pages changed); the "
                               f"interrupted batch reads again next time. See {_next(ctx, ['logs'])}.", err=True)
                    raise typer.Exit(130)
                if scheduled and record is None:
                    return scheduled_skip(root, start_command=_next(ctx, ["start"])), ["status"]
                if record.get("outcome") == "busy":
                    return record, ["status"]
                if collect_only:
                    from ...rem.stages import collection_backlog
                    record = {**record, "collection": collection_backlog(root)}
                if all_pending:
                    if record["outcome"] not in ("caught_up",):
                        why = record.get("reason") or record["outcome"]
                        raise RemError(f"Backfill stopped after {record['batches']} batches "
                                       f"({record['items']} items): {why}")
                    return record, ["status"]
                if dry_run:
                    # With no attempts left today, the sync it would name is refused (#1989).
                    return record, (again if collect_only or record["daily_cap"]["remaining"] else ["status"])
                if record["outcome"] == "failed":
                    # A failed batch must not exit 0: an agent chaining `sync && ...` would walk past it.
                    raise RemError(f"Batch {record['id']} failed: {record.get('error')}")
                # Nothing new: no model ran and no run was kept (#1846), so
                # `logs <id>` would name a run that does not exist. collect
                # keeps its own next step; only the record it named is gone.
                record = _mark_record_kept(root, record)
                if collect_only:
                    return record, again
                return record, (["logs", record["id"]] if record.get("record_kept", True) else ["status"])
            # The whole update: new material first, then at most one unfinished page.
            from ...rem.daily import run_daily
            from ...rem.service import run_scheduled

            def daily_round():
                result = run_daily(root, days=days, say=lambda text: rem_look.step(text))
                if result is None or result["outcome"] in ("partial", "busy"):
                    return result
                if scheduled:
                    from ...rem.schedule import deepen_round
                    result["depth"] = deepen_round(root, stage=_depth_stage, say=lambda text: rem_look.step(text))
                return result

            result = run_scheduled(root, daily_round) if scheduled else daily_round()
            if result is None:
                return scheduled_skip(root, start_command=_next(ctx, ["start"])), ["status"]
            # The round's Next is the run list, which always opens; the summary's
            # "Full record" names one run, which a round with nothing new never kept.
            result = _mark_record_kept(root, result)
            if result["outcome"] == "partial":
                _emit(ctx, result, ["logs"], failed=True, draw=draw)
            return result, ["logs"]
        from .rem_output import sync_summary

        def draw(value):
            if value.get("due") is False:
                return "Not due: " + value["reason"]
            # The page lines above are stderr; a gap, then the summary.
            typer.echo(err=True)
            return sync_summary(value, lambda arguments: _next(ctx, arguments))
        _handle(ctx, operation, ["logs"], draw=draw)

    from rich.markup import escape

    def native_text(value):
        outputs = "\n".join(value.get("candidates") or [value.get("candidate") or ""])
        # 1200: an audit refusal carries up to three findings under its first line (#3083).
        repair = (f"Refused: {value['reason'][:1200]}\nFix: {value['fix']} — \"Required corrections\" first"
                  + f"\nEdit: {outputs}\nSubmit: {value['submit']}") if value.get("fix") else ""
        if value.get("outcome") == "refused":
            if value.get("stage") == "claim-audit":
                return (f"Stage: claim-audit\n{value['audit_progress']}\n{value['reason']}"
                        + f"\nSubmit: {value['submit']}")
            return repair
        if value.get("outcome") == "task":
            if repair:
                return f"Task: {value['id']}\nStage: {value['stage']}\n" + repair
            lines = len(value['instructions'].splitlines())
            notices = "\n" + "\n".join(value['notices']) if value.get('notices') else ""
            progress = "\n" + value['audit_progress'] if value.get('audit_progress') else ""
            reason = "\n" + value['reason'] if value.get('reason') else ""
            return (f"Task: {value['id']}\nStage: {value['stage']}\nWorkspace: {value['material']}"
                    + progress + reason
                    + f"\nWrite: {outputs}\nSubmit: {value['submit']}"
                    + f"\nInstructions: {Path(value['material']) / 'instructions.md'} ({lines} lines)" + notices)
        parked = [f"Parked {row['record'] or 'a task'}: {row['reason'].removeprefix('parked: ')}"
                  + (f" (candidate kept at {row['candidate']})"
                     if row.get('candidate') and Path(row['candidate']).is_file() else '')
                  for row in value.get("parked", [])]
        reason = value.get("reason") or value["outcome"]
        if value.get("partial_reason"):
            reason = f"Partial round. {value['partial_reason']}"
        return "\n".join([*value.get("notices", []), reason, *(value.get("changed") or []), *parked])

    @rem.command("exec", cls=V("co rem exec"))
    def native_exec(ctx: typer.Context, scheduled: bool = typer.Option(False, "--scheduled")):
        from ...rem.schedule import exec_round
        _handle(ctx, lambda root: (exec_round(root, scheduled=scheduled), []), [],
                draw=lambda value: escape(native_text(value)))

    @rem.command("catchup", cls=V("co rem catchup"))
    def catchup(ctx: typer.Context, nights: int = typer.Option(1, "--nights", min=1),
                only: str = typer.Option("", "--only", metavar="STAGE"),
                retry_wechat: str = typer.Option("", "--retry-wechat")):
        from ...rem.catchup import retry_wechat as retry_page, run
        if only:
            # A stage that can run alone never gets here: RemGroup hands it to its own command.
            raise typer.BadParameter(f"--only takes {', '.join(NIGHT_STAGES[:-1])} or {NIGHT_STAGES[-1]}. "
                                     "For the other two run co rem investigate or co rem investigate all --deepen.")
        if retry_wechat:
            if nights != 1:
                raise typer.BadParameter("Use --retry-wechat for one page without multiple nights.")
            return _handle(ctx, lambda root: (retry_page(root, retry_wechat), ["show", retry_wechat]),
                           ["catchup", "--retry-wechat", retry_wechat],
                           draw=lambda row: f"WeChat retry · {row['messages']} messages · {row['cited']} cited")
        show_wechat = False

        def deepen_text(value):
            count = value['deepened']
            text = f"{count} {'page' if count == 1 else 'pages'} deepened"
            text += f" ({value['deepen_reason']})" if value['deepen_reason'] else ''
            missed = value.get('not_deepened', 0)
            return text + (f" · {missed} not deepened ({value['not_deepened_reason']}; see co rem logs)" if missed else '')

        def wechat_text(value):
            count = value.get('wechat', 0)
            pages = value.get('wechat_summaries', [])
            if count or show_wechat or pages:
                return (f" · {count} new WeChat message{'s' if count != 1 else ''}"
                        f" · {len(pages)} {'page' if len(pages) == 1 else 'pages'} updated with WeChat citations")
            return ''

        def written_text(value):
            """Decision pages are among the pages written: "81 pages written · 66 decisions written" read as 147."""
            decisions = value['decisions']
            return f"{value['written']} pages written" + (f" ({decisions} of them decisions)" if decisions else '')

        def calendar_text(row):
            saved = row.get('calendar')
            if saved is None:
                return ''
            if saved.get('stopped'):
                return ' · calendar: ' + saved['stopped']
            count = saved['events']
            text = f" · {count} calendar {'event' if count == 1 else 'events'} saved"
            if saved['errors']:
                text += f" ({len(saved['errors'])} failed reads)"
            elif not saved['read']:
                return ' · no calendar is connected'
            return text

        def plan_text(row):
            plan = row.get('day_plan', {})
            return (' · day plan saved for ' + ' and '.join(plan['dates']) if plan.get('dates') else
                    ' · ' + plan['stopped'] if plan.get('stopped') else '')

        def held_text(value):
            """No night ran: say which steps did and which wait, never a row of zeroes."""
            held = value['held']
            parts = [f"{held['mail']} mail collected"]
            if held['sessions'] is not None:  # a round already open read its sessions when it began
                parts += [f"{held['sessions']} sessions read",
                          f"{held['written']} {'page' if held['written'] == 1 else 'pages'} updated"]
            collected = held['note'] or ' · '.join(parts) + '; reading them into pages waits for the model'
            *first, last = held['waiting']
            return '\n'.join([
                'No night ran: a limit holds the model, so only the steps that need no model were done.',
                'Collect: ' + collected,
                'Calendar: ' + (calendar_text(held) + plan_text(held)).removeprefix(' · '),
                f"Waiting: {', '.join(first)} and {last} call the model"])

        def parked_text(rows, kept=''):
            """Pages set aside after their retries: how many, each cause in a clause, where a candidate is.

            A cause is short, counted and without ids (`refusals.short_cause`); status has the whole reason.
            One page is named; several are counted by cause (`refusals.causes_in_words`)."""
            if not rows:
                return ''
            from ...rem.refusals import causes_in_words
            count = len(rows)
            candidate = next((row['candidate'] for row in rows if row['candidate']), None)
            where = kept or (f"{'candidate' if count == 1 else 'first candidate'} kept at {candidate}"
                             if candidate else 'no candidate is kept')
            named = f"{rows[0]['record'] or 'a task'}: " if count == 1 else ''
            actions = ''.join(f" · {row['record']} held, retry with {row['recovery']}"
                              for row in rows if row.get('recovery'))
            return (f" · {count} {'page' if count == 1 else 'pages'} parked "
                    f"({named}{causes_in_words([row['cause'] for row in rows])}; {where}; co rem status lists them)" + actions)

        def shares_text(row):
            from ...rem.native_round import shares_in_words
            return ''.join(' · ' + words for words in [*shares_in_words(row.get('shares', {})),
                                                       *filter(None, [row.get('investigation_hold')])])

        def left_text(row):
            left = row.get('translations_waiting')
            if left and row.get('translation_limit_reached') is False:
                return f" ({left} still waiting)"
            return f" ({left} wait for the next round: limits.translations_per_round)" if left else ''

        def tags_left(row):
            left = row.get('tags_waiting')
            return f" ({left} wait for the next round: limits.tags_per_round)" if left else ''

        def progress(number, row):
            from ...rem.fetch_stalls import NAMES, PHRASES
            _WRITTEN.extend(row['changed'])
            for page in row['parked']:
                if isinstance(page.get('recovery'), list):
                    page['recovery'] = _next(ctx, page['recovery'])
            planned = parked_text(row['parked']) + plan_text(row)
            if not ctx.obj['json']:
                if row.get('review_waiting'):
                    planned += " · draft awaiting citation review"
                if row.get('wechat_reviews'):
                    from .rem_status import wechat_review_text
                    planned += " · Pages with WeChat evidence " + wechat_review_text(row['wechat_reviews'])
                for provider, reason in row.get('mailboxes_deferred', {}).items():
                    planned += f" · {NAMES.get(provider, provider)} deferred ({PHRASES.get(reason, reason)})"
                typer.echo(f"Night {number}: {row['mail']} mail read · {row['sessions']} sessions read · "
                           f"{written_text(row)}{wechat_text(row)} · "
                           f"{row['translated']} pages translated{left_text(row)} · "
                           f"{row.get('tagged', 0)} pages tagged{tags_left(row)} · "
                           f"{row['drafts']} drafts prepared · {row.get('summarised', 0)} sessions summarised · "
                           + deepen_text(row) + shares_text(row) + calendar_text(row) + planned)

        def summary(value):
            count = len(value['nights'])
            if value['held']:
                return escape(held_text(value) + f"\nStopped: {value['reason']}")
            text = (f"Done: {count} {'night' if count == 1 else 'nights'} · {written_text(value)}{wechat_text(value)} · "
                    f"{value['translated']} pages translated · "
                    + deepen_text(value) + parked_text(value['parked'], f"candidates kept under {value['candidates']}"))
            return escape(text + (f"\nStopped: {value['reason']}" if value['reason'] else ''))

        def operation(root):
            nonlocal show_wechat
            from ...rem.service import subscriptions
            wechat = subscriptions(root).get('wechat', {})
            show_wechat = wechat.get('enabled') and wechat.get('consented')
            value = run(root, nights=nights, progress=progress, stage=_depth_stage, say=rem_look.step,
                        cut_short=lambda value: _emit(ctx, value, ['logs'], failed=True, draw=summary))
            _WRITTEN.extend((value['held'] or {}).get('changed', []))
            return value, ['open'], value['failed']

        _handle(ctx, operation, ['logs'], draw=summary, resume=['exec'])

    @rem.command("next", cls=V("co rem next"))
    def native_next(ctx: typer.Context,
                    scheduled: bool = typer.Option(False, "--scheduled"),
                    discard: bool = typer.Option(False, "--discard"),
                    json_out: bool = typer.Option(False, "--json")):
        from ...rem.native import next_task
        ctx.obj["json"] = ctx.obj["json"] or json_out
        def operation(root):
            value = next_task(root, scheduled=scheduled, discard=discard)
            return value, ["submit", value["id"]] if value.get("fix") else ["next"]
        _handle(ctx, operation, ["next"], draw=lambda value: escape(native_text(value)))

    @rem.command("submit", cls=V("co rem submit"))
    def native_submit(ctx: typer.Context, task_id: str = typer.Argument(...),
                      usage_json: Optional[str] = typer.Option(None, "--usage-json")):
        from ...rem.native import submit
        from ...rem.files import RemError
        def operation(root):
            try:
                usage = json.loads(usage_json) if usage_json is not None else None
            except json.JSONDecodeError as error:
                raise RemError("--usage-json must be a JSON object of measured token totals") from error
            value = submit(root, task_id, usage=usage)
            refused = value["outcome"] == "refused"
            return value, ["submit", task_id] if refused else ["next"], refused
        _handle(ctx, operation, ["next"], draw=lambda value: escape(native_text(value)))

    @night_stage("collect")
    def collect_rem(ctx: typer.Context,
                    source: str = typer.Option("", "--source"),
                    with_person: str = typer.Option("", "--with"),
                    dry_run: bool = typer.Option(False, "--dry-run")):
        _sync(ctx, source, with_person, dry_run, False, False, 30, collect_only=True)

    @rem.command("sync", cls=V("co rem sync"))
    def sync_rem(ctx: typer.Context,
                  source: str = typer.Option("", "--source"),
                  with_person: str = typer.Option("", "--with"),
                  dry_run: bool = typer.Option(False, "--dry-run"),
                  scheduled: bool = typer.Option(False, "--scheduled"),
                  all_pending: bool = typer.Option(False, "--all"),
                  days: int = typer.Option(30, "--days", min=1)):
        _sync(ctx, source, with_person, dry_run, scheduled, all_pending, days)

    task_app = factory(help="co rem task", no_args_is_help=True)
    task_app.info.cls = verbatim("co rem task", task_app.info.cls)
    rem.add_typer(task_app, name="task")

    @task_app.command("run", cls=V("co rem task run"))
    def task_run(ctx: typer.Context, task_id: str = typer.Argument(...),
                 agent: Optional[str] = typer.Option(None, "--agent", help="codex, claude or antigravity; default: the receipt's")):
        from ...rem.tasks import start
        _handle(ctx, lambda root: (start(root, task_id, agent), ["task", "status", task_id]), ["task", "status"])

    @task_app.command("status", cls=V("co rem task status"))
    def task_status(ctx: typer.Context, task_id: Optional[str] = typer.Argument(None)):
        from ...rem.tasks import status
        _handle(ctx, lambda root: (status(root, task_id), ["task", "status"]), ["task", "status"])

    @task_app.command("stop", cls=V("co rem task stop"))
    def task_stop(ctx: typer.Context, task_id: str = typer.Argument(...)):
        from ...rem.tasks import stop
        _handle(ctx, lambda root: (stop(root, task_id), ["task", "status", task_id]), ["task", "status"])

    @task_app.command("migrate", cls=V("co rem task migrate"))
    def task_migrate(ctx: typer.Context, write: bool = typer.Option(False, "--write"),
                     sqlite: bool = typer.Option(False, "--sqlite"),
                     dry_run: bool = typer.Option(False, "--dry-run")):
        from ...rem.task_records import migrate

        if write and dry_run:
            raise typer.BadParameter("Choose --write or --dry-run.")
        if sqlite:
            return rem_task_db.sqlite_migrate(ctx, _handle, write)

        def draw(data):
            verb = "Created" if data["write"] else "Would create"
            counts = ", ".join(f"{value} {key.replace('_', ' ')}" for key, value in data["from"].items())
            return (f"{verb} {data['created']} tasks, {data['existing']} already there; "
                    f"{data['lines_added']} history lines.\nFrom: {counts}.")
        _handle(ctx, lambda root: (migrate(root, write=write),
                                   ["task", "status"] if write else ["task", "migrate", "--write"]),
                ["task", "--help"], draw=draw)

    from . import rem_task_db
    rem_task_db.add_task_db_commands(task_app, _handle)

    # ----------------------------------------------------------------- Bots

    bots_app = factory(help="co rem bots", no_args_is_help=False)
    bots_app.info.cls = verbatim("co rem bots", bots_app.info.cls)
    rem.add_typer(bots_app, name="bots")

    def _bots_lines(value):
        return "\n".join(f"{row['record']}  {row['name']}  {row.get('role', '-')}  {row.get('status', 'active')}"
                         for row in value["bots"]) or "No Bots yet. Create the default ones: co rem bots provision"

    @bots_app.callback(invoke_without_command=True)
    def bots_overview(ctx: typer.Context):
        if ctx.invoked_subcommand is None:
            from ...rem.bots import listing
            _handle(ctx, lambda root: ({"bots": listing(root)}, ["bots", "packs"]), ["bots", "--help"], draw=_bots_lines)

    @bots_app.command("list", cls=V("co rem bots list"))
    def bots_list(ctx: typer.Context):
        from ...rem.bots import listing
        _handle(ctx, lambda root: ({"bots": listing(root)}, ["bots", "provision"]), ["bots", "--help"], draw=_bots_lines)

    @bots_app.command("packs", cls=V("co rem bots packs"))
    def bots_packs(ctx: typer.Context):
        from ...rem.bots import packs

        def draw(value):
            return "\n".join(f"{pack['role']}  {pack['name']} · {pack['title']}  {'default' if pack['default'] else 'optional'}\n"
                              f"    {pack['body'].splitlines()[0]}" for pack in value["packs"])
        _handle(ctx, lambda root: ({"packs": packs()}, ["bots", "provision"]), ["bots", "--help"], draw=draw)

    @bots_app.command("provision", cls=V("co rem bots provision"))
    def bots_provision(ctx: typer.Context, role: list[str] = typer.Option([], "--role"),
                       only: bool = typer.Option(False, "--only")):
        from ...rem.bots import provision_now as provision

        def draw(value):
            return (f"Created: {', '.join(value['created']) or 'none'}\n"
                    f"Kept: {', '.join(value['kept']) or 'none'}")
        _handle(ctx, lambda root: (provision(root, role, defaults=not only), ["bots", "list"]), ["bots", "packs"], draw=draw)

    def _memory_lines(value):
        return "\n".join(f"{i}. ({m['kind']}) {m['text']}" for i, m in enumerate(value["memory"], 1)) or "Nothing remembered yet."

    @bots_app.command("memory", cls=V("co rem bots memory"))
    def bots_memory(ctx: typer.Context, slug: str = typer.Argument(...)):
        from ...rem.bots import read_bot
        from ...rem.files import RemError

        def show(root):
            bot = read_bot(root, slug)
            if bot is None:
                raise RemError("Unknown Bot.")
            return {"memory": bot.get("memory", [])}, ["bots", "remember", slug, "TEXT"]
        _handle(ctx, show, ["bots", "--help"], draw=_memory_lines)

    @bots_app.command("remember", cls=V("co rem bots remember"))
    def bots_remember(ctx: typer.Context, slug: str = typer.Argument(...), text: str = typer.Argument(...),
                      kind: str = typer.Option("rule", "--kind")):
        from ...rem.bots import remember
        _handle(ctx, lambda root: ({"memory": remember(root, slug, text, kind)}, ["bots", "memory", slug]),
                ["bots", "--help"], draw=_memory_lines)

    @bots_app.command("forget", cls=V("co rem bots forget"))
    def bots_forget(ctx: typer.Context, slug: str = typer.Argument(...), number: int = typer.Argument(...)):
        from ...rem.bots import forget
        _handle(ctx, lambda root: ({"memory": forget(root, slug, number)}, ["bots", "memory", slug]),
                ["bots", "--help"], draw=_memory_lines)

    # ----------------------------------------------------------------- Policy

    policy_app = factory(help="co rem policy", no_args_is_help=False)
    policy_app.info.cls = verbatim("co rem policy", policy_app.info.cls)
    rem.add_typer(policy_app, name="policy")

    def _policy(ctx, verb, call, following):
        """One policy verb: the value for --json, its lines for a terminal, and the next command."""
        from . import rem_policy

        def operation(root):
            import yaml
            from ...rem.files import RemError
            try:
                value = call(rem_policy, root)
            except yaml.YAMLError as error:
                # A typo in a hand-edited policy file: PyYAML's own message names the file, the line and the text.
                raise RemError(f"A policy file cannot be read: {error}") from None
            return (value if ctx.obj["json"] else rem_policy.text(verb, value)), following
        _handle(ctx, operation, ["policy"])

    def _named(node):
        """The node as the Next line spells it: a pasted page path loses its suffix."""
        return node.strip().removesuffix(".policy.md").removesuffix(".md")

    @policy_app.callback(invoke_without_command=True)
    def policy_overview(ctx: typer.Context):
        if ctx.invoked_subcommand is None:
            _policy(ctx, "list", lambda policy, root: policy.listing(root), ["policy", "show", "--flows", "--owner"])

    # Three commands (#4165): show reads, write is what an agent may put down, set is the owner's own choice.
    # That line stays a line between two commands, so no flag turns an agent's note into the owner's word.
    @policy_app.command("show", cls=V("co rem policy show"))
    def policy_show(ctx: typer.Context, node: str = typer.Argument("", metavar="[NODE]"),
                    flows: bool = typer.Option(False, "--flows"),
                    owner: bool = typer.Option(False, "--owner"),
                    pending: bool = typer.Option(False, "--pending"),
                    last: int = typer.Option(50, "--last", min=1)):
        if flows or owner or pending:
            following = ["policy", "show", *([_named(node)] if node else [])]
            _policy(ctx, "flows", lambda policy, root: policy.flows(root, node, owner, last, pending), following)
        elif node:
            _policy(ctx, "show", lambda policy, root: policy.show(root, node), ["policy", "show", _named(node), "--flows"])
        else:
            _policy(ctx, "list", lambda policy, root: policy.listing(root), ["policy", "show", "--flows", "--owner"])

    @policy_app.command("write", cls=V("co rem policy write"))
    def policy_write(ctx: typer.Context, node: str = typer.Argument(..., metavar="NODE"),
                     body_file: Optional[Path] = typer.Option(None, "--body-file"),
                     identity: List[str] = typer.Option([], "--identity"),
                     edge: List[str] = typer.Option([], "--edge"),
                     seen: str = typer.Option("", "--seen"),
                     topic: str = typer.Option("", "--open"),
                     evidence: str = typer.Option("", "--evidence"),
                     level: str = typer.Option("personal", "--level"),
                     why: str = typer.Option("", "--why"),
                     ask: str = typer.Option("", "--ask"),
                     by: str = typer.Option("me", "--by"),
                     tag: List[str] = typer.Option([], "--tag")):
        if topic and ask:
            raise typer.BadParameter("a topic either opens or asks first: give --open or --ask, not both")

        def call(policy, root):
            if topic:
                return policy.settled(root, policy.open_topic(root, node, topic, tag, level, evidence, why))
            if ask:
                return policy.settled(root, policy.ask(root, node, ask, tag, by, seen))
            body = body_file.read_text(encoding="utf-8") if body_file else ("" if sys.stdin.isatty() else sys.stdin.read())
            return policy.settled(root, policy.write(root, node, body, identity, edge, seen))
        _policy(ctx, "open" if topic else "ask" if ask else "write", call, ["policy", "show", _named(node)])

    @policy_app.command("set", cls=V("co rem policy set"))
    def policy_set(ctx: typer.Context, node: str = typer.Argument(..., metavar="NODE"),
                   topic: str = typer.Argument("", metavar="[TOPIC]"),
                   mode: str = typer.Option("", "--mode"),
                   tag: List[str] = typer.Option([], "--tag"),
                   by: str = typer.Option("me", "--by"),
                   level: str = typer.Option("", "--level")):
        if bool(topic) != bool(mode) or bool(topic) == bool(level):
            raise typer.BadParameter("give a TOPIC with --mode auto, ask, never or lift, or --level LEVEL for the node")
        verb, call = (("level", lambda policy, root: policy.level(root, node, level)) if level else
                      ("never", lambda policy, root: policy.never(root, node, topic, True)) if mode == "lift" else
                      ("topic", lambda policy, root: policy.topic(root, node, topic, tag, mode, by)))
        _policy(ctx, verb, call, ["policy", "show", _named(node)])

    @policy_app.command("migrate", cls=V("co rem policy migrate"))
    def policy_migrate(ctx: typer.Context, dry_run: bool = typer.Option(False, "--dry-run")):
        from ...rem import policy_migration

        command = ["policy", "migrate", "--dry-run"]
        if not dry_run:
            from .rem_help import show
            show("co rem policy migrate")
            return

        def draw(report):
            return (f"Round-tripped {report['policy_files']} policy files and {report['flows']} flow rows.\n"
                    f"Exact owner choices: {report['explicit_open']}. Observed only: {report['observed_only']}. "
                    f"Unbound open: {report['unbound_open']}. Cache-only never: {report['cache_only_never']}.")
        _handle(ctx, lambda root: (policy_migration.dry_run(root), command), command, draw=draw)

    # The old names, each with the arguments it had. They do what the new spelling does.
    def _was(name, new):
        """An old `co rem policy NAME`: it still works, and it says what it is called now."""
        return policy_app.command(name, help=f"Old name for `co rem policy {new}`; retained as a compatibility alias.")

    def _flags(name, values):
        return [word for value in values for word in (name, value)]

    @_was("list", "show")
    def policy_list(ctx: typer.Context):
        _moved(ctx, "policy list", ["policy", "show"])
        policy_show(ctx, "", False, False, False, 50)

    @_was("flows", "show NODE --flows")
    def policy_flows(ctx: typer.Context, to: str = typer.Option("", "--to"),
                     owner: bool = typer.Option(False, "--owner"),
                     last: int = typer.Option(50, "--last", min=1),
                     pending: bool = typer.Option(False, "--pending")):
        _moved(ctx, "policy flows", ["policy", "show", *([_named(to)] if to else []), "--flows",
                                     *(["--owner"] if owner else []), *(["--pending"] if pending else [])])
        policy_show(ctx, to, True, owner, pending, last)

    @_was("open", "write NODE --open TOPIC")
    def policy_open(ctx: typer.Context, node: str = typer.Argument(..., metavar="NODE"),
                    topic: str = typer.Option(..., "--topic"),
                    evidence: str = typer.Option("", "--evidence"),
                    tag: List[str] = typer.Option([], "--tag"),
                    level: str = typer.Option("personal", "--level"),
                    why: str = typer.Option("", "--why")):
        _moved(ctx, "policy open", ["policy", "write", _named(node), "--open", topic, *_flags("--tag", tag),
                                    *(["--evidence", evidence] if evidence else [])])
        policy_write(ctx, node, None, [], [], "", topic, evidence, level, why, "", "me", tag)

    @_was("ask", "write NODE --ask TOPIC")
    def policy_ask(ctx: typer.Context, node: str = typer.Argument(..., metavar="NODE"),
                   topic: str = typer.Option(..., "--topic"),
                   tag: List[str] = typer.Option([], "--tag"),
                   by: str = typer.Option("me", "--by"),
                   seen: str = typer.Option("", "--seen")):
        _moved(ctx, "policy ask", ["policy", "write", _named(node), "--ask", topic, *_flags("--tag", tag),
                                   *(["--by", by] if by != "me" else [])])
        policy_write(ctx, node, None, [], [], seen, "", "", "personal", "", topic, by, tag)

    @_was("topic", "set NODE TOPIC --mode MODE")
    def policy_topic(ctx: typer.Context, node: str = typer.Argument(..., metavar="NODE"),
                     topic: str = typer.Argument(..., metavar="TOPIC"),
                     mode: str = typer.Option(..., "--mode"),
                     tag: List[str] = typer.Option([], "--tag"),
                     by: str = typer.Option("me", "--by")):
        _moved(ctx, "policy topic", ["policy", "set", _named(node), topic, "--mode", mode, *_flags("--tag", tag),
                                     *(["--by", by] if by != "me" else [])])
        policy_set(ctx, node, topic, mode, tag, by, "")

    @_was("never", "set NODE TOPIC --mode never")
    def policy_never(ctx: typer.Context, node: str = typer.Argument(..., metavar="NODE"),
                     words: str = typer.Argument(..., metavar="WORDS"),
                     lift: bool = typer.Option(False, "--lift")):
        _moved(ctx, "policy never", ["policy", "set", _named(node), words, "--mode", "lift" if lift else "never"])
        _policy(ctx, "never", lambda policy, root: policy.never(root, node, words, lift), ["policy", "show", _named(node)])

    @_was("level", "set NODE --level LEVEL")
    def policy_level(ctx: typer.Context, node: str = typer.Argument(..., metavar="NODE"),
                     level: str = typer.Argument(..., metavar="LEVEL")):
        _moved(ctx, "policy level", ["policy", "set", _named(node), "--level", level])
        policy_set(ctx, node, "", "", [], "me", level)

    @_was("compile", "show")
    def policy_compile(ctx: typer.Context):
        """Every write compiles; after an edit by hand this still reads the files again."""
        _moved(ctx, "policy compile", ["policy", "show"])
        _policy(ctx, "compile", lambda policy, root: policy.compile(root), ["policy", "show"])

    # --------------------------------------------------------------- Settings

    sources_app = factory(help="co rem sources", no_args_is_help=False)
    sources_app.info.cls = verbatim("co rem sources", sources_app.info.cls)
    rem.add_typer(sources_app, name="sources")

    @sources_app.callback(invoke_without_command=True)
    def inspect_sources(ctx: typer.Context):
        from ...rem.coverage import source_coverage
        from ...rem.onboard import summary, yields
        from ...rem.service import subscriptions
        if ctx.invoked_subcommand is None:
            # Each source also says which kinds of page it yields (#3331), and how much of it REM can read (#3353):
            # a gap (e.g. WeChat databases with no key) shows here with its fix instead of being skipped silently.
            def shown(root):
                rows = {}
                for name, sub in subscriptions(root).items():
                    coverage = source_coverage(name, sub)
                    rows[name] = {**sub, "yields": ", ".join(yields(sub)) or "nothing to map yet",
                                  **({"mapped": summary(root, name)} if yields(sub) else {}),
                                  **({"coverage": coverage["line"], "found": coverage["found"], "read": coverage["read"],
                                      "missing_keys": coverage["missing_keys"],
                                      "skipped": [f"{s['item']}: {s['reason']}" for s in coverage["skipped"]]}
                                     if coverage else {})}
                from ...rem.connections import live_services
                rows.update(live_services(rows))
                return rows, ["sync", "--dry-run"]
            _handle(ctx, shown, ["config"])

    def _add_source(ctx, name, chat, project, about, since, only, force):
        from ...rem.service import set_window, toggle_source

        def operation(root):
            subscription = toggle_source(root, name, True, project=project, about=about,
                                         since=since or "60d", chats=chat)
            result = {"subscription": subscription, "enabled": True}
            if since and not (project or about):
                result.update(set_window(root, subscription, since, narrow=only, force=force))
            if chat:
                # A new chat is not read until `start` has shown it and the user agreed.
                result["chats"] = chat
                return result, ["start"]
            # Adding a source onboards it (#3331): an approved source is mapped now, its pages queued first.
            from ...rem.onboard import run_due, summary
            from ...rem.service import subscriptions
            if run_due(root, subscriptions(root), night=False, only=(name,)) is not None:
                result["mapped"] = summary(root, name)
            return result, ["sync", "--dry-run"]
        _handle(ctx, operation, ["sources"])

    def _remove_source(ctx, name, chat):
        from ...rem.service import subscriptions, toggle_source

        def operation(root):
            toggle_source(root, name, False, chats=chat)
            source = subscriptions(root)[name]
            return {"subscription": name, "enabled": bool(source.get("enabled")),
                    **({"chats": source.get("chats") or []} if chat else {})}, ["sources"]
        _handle(ctx, operation, ["sources"])

    @sources_app.command("add", cls=V("co rem sources add"))
    def add_source(ctx: typer.Context, name: str = typer.Argument(...),
                   chat: List[str] = typer.Option([], "--chat"),
                   project: str = typer.Option("", "--project"),
                   about: str = typer.Option("", "--about"),
                   since: str = typer.Option("", "--since"),
                   only: bool = typer.Option(False, "--only"),
                   force: bool = typer.Option(False, "--force")):
        _add_source(ctx, name, chat, project, about, since, only, force)

    @sources_app.command("remove", cls=V("co rem sources remove"))
    def remove_source(ctx: typer.Context, name: str = typer.Argument(...),
                      chat: List[str] = typer.Option([], "--chat")):
        _remove_source(ctx, name, chat)

    config_app = factory(help="co rem config", no_args_is_help=False)
    config_app.info.cls = verbatim("co rem config", config_app.info.cls)
    rem.add_typer(config_app, name="config")

    @config_app.callback(invoke_without_command=True)
    def inspect_config(ctx: typer.Context):
        from ...rem.config import describe_levels, read_config
        from ...rem.inquiry import routing
        from ...rem.tier import describe

        def operation(root):
            config = read_config(root, validated=False)
            tier = describe(root, config)
            # Unchecked runs as the agent tier, said so, with the command that measures it (#1847).
            if not tier["checked"]:
                # In the note, not the Next line: "Next: co rem config set model
                # gpt-6-luna" read as "you have not set the model yet" (#1974).
                tier["note"] += (f"; to check it, set the same model again: "
                                 + _next(ctx, ["config", "set", "model", str(config.get("model"))])
                                 + " (one or two model calls)")
            from ...rem.languages import owner_languages
            return ({"path": str(root / "config.yaml"), "saved": (root / "config.yaml").exists(),
                     "models": describe_levels(config),
                     "config": config, "tier": tier, "routes": routing(root),
                     "your languages": owner_languages(root)}, ["status"])
        if ctx.invoked_subcommand is None:
            _handle(ctx, operation, ["doctor"])

    @config_app.command("set", cls=V("co rem config set"))
    def change_config(ctx: typer.Context, values: List[str] = typer.Argument(...),
                      no_check: bool = typer.Option(False, "--no-check")):
        from ...rem.config import read_config, set_config
        from ...rem.files import RemError
        from ...rem.inquiry import ROUTABLE, clear_route, routing, set_route
        from ...rem.tier import check_and_record

        def operation(root):
            if len(values) % 2:
                raise RemError("config set needs KEY VALUE pairs")
            pairs = list(zip(values[::2], values[1::2]))
            routes = [(key.split(".", 1)[1], value) for key, value in pairs if key.startswith("route.")]
            rest = [part for key, value in pairs if not key.startswith("route.") for part in (key, value)]
            for stage, _ in routes:
                if stage not in ROUTABLE:
                    raise RemError(f"route.{stage}: the stages are {', '.join(ROUTABLE)}")
            config = set_config(root, rest, check=not no_check) if rest else read_config(root)
            for stage, model in routes:
                if model == "default":
                    clear_route(root, stage)
                else:
                    set_route(root, stage, config["runner"], model)
            if routes and not no_check:
                # The same night-time refusal a level gets, one stage narrower (#3496 PR 2).
                from ...rem.models import check_models
                check_models(config, set(), routes={stage: model for stage, model in routes if model != "default"})
            value = {"config": config, "routes": routing(root)}
            # The tier is measured when the model changes, never read off its name (#1847).
            if {"model", "models.level3", "runner"} & set(values[::2]) and not no_check:
                if not ctx.obj["json"]:
                    rem_look.line(f"Checking {config['model']} on a fixture page (one or two model calls)...",
                               err=True)
                value["check"] = check_and_record(root, config)
            return value, ["config"]
        _handle(ctx, operation, ["config"])

    def survey_models(ctx, as_json):
        from ...rem.config import read_config
        from ...rem.models import survey
        from .rem_models import card

        if as_json:
            # The reader's Models sheet reads this, and people type the flag after the command (#3496).
            ctx.obj["json"] = True

        def operation(root):
            # One question per provider, asked once: what it holds, where it answered, and whose money it
            # spends (#3496). The runner's plan is read here rather than in the host: it can start Codex's
            # app-server, which belongs to a command a person ran, not to every page build.
            from ...rem import quota
            from ...rem.inquiry import routing
            config = read_config(root)
            return survey(config, routes=routing(root), reading=quota.read(config)), ["config"]
        _handle(ctx, operation, ["config"], draw=lambda value: card(value, lambda arguments: _next(ctx, arguments)))

    @config_app.command("models", cls=V("co rem config models"))
    def list_models(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")):
        survey_models(ctx, as_json)

    @rem.command("logs", cls=V("co rem logs"))
    def inspect_logs(ctx: typer.Context, run_id: str = typer.Argument(""),
                     usage: bool = typer.Option(False, "--usage"),
                     days: int = typer.Option(0, "--days", min=0),
                     old_run: str = typer.Option("", "--run")):
        from ...rem.service import run_logs, seen_outcome, usage_report

        def operation(root):
            if usage:
                report = usage_report(root, days or None)
                if not report["runs"]:
                    window = f" in the last {days} days" if days else ""
                    return f"No runs with recorded usage{window}.", ["logs"]
                return report, ["logs"]
            chosen = run_id or old_run
            records = [{**log, "outcome": seen_outcome(log)} for log in run_logs(root, chosen)[:20]]
            return records, (["logs", records[0]["id"]] if records and not chosen else ["status"])
        _handle(ctx, operation, ["logs"])

    @rem.command("morning", cls=V("co rem morning"))
    def morning(ctx: typer.Context, dry_run: bool = typer.Option(False, "--dry-run")):
        from ...rem.morning import run
        from ...rem.files import RemError
        try:
            value = run(ctx.obj["root"], dry_run=dry_run)
        except (RemError, OSError) as error:
            _emit(ctx, str(error), ["doctor"], failed=True)
            return
        if dry_run and not ctx.obj.get("json"):
            typer.echo(value["plan"])
            if value["message"]:
                typer.echo(value["message"])
            if value["file"]:
                typer.echo("Mail preview: " + value["file"])
        else:
            _emit(ctx, value, ["open"])

    @rem.command("doctor", cls=V("co rem doctor"))
    def doctor(ctx: typer.Context):
        import shutil

        from ..._version import __version__
        from ...rem.attachments import spreadsheet_install_command
        from ...rem.config import read_config, validate
        from ...rem.files import RemError
        from ...rem.runner import co_command
        from ...rem.service import status, subscriptions

        def operation(root):
            checks, rem_fixes = [], []
            from ...rem.tidy import notebook_checks
            checks.extend(notebook_checks(root))
            from ...rem.morning import doctor as morning_checks
            checks.extend(morning_checks(root))

            def check(name, ok, detail, fix="", rem_fix=None):
                """`rem_fix` is a co rem command, spelled for this root; `fix` is anything else."""
                if not ok and rem_fix:
                    fix = _next(ctx, rem_fix)
                    rem_fixes.append(rem_fix)
                checks.append({"check": name, "ok": ok, "detail": detail, **({"fix": fix} if not ok else {})})

            check("co CLI", True, " ".join(co_command()),
                  # This exact version, never `--pre`, which also takes pre-release
                  # dependencies (httpx 1.0.dev6 crashed 1.8.8b7).
                  f"python -m pip install --upgrade 'connectonion=={__version__}'")
            from ...codex_cli import INSTALL_COMMAND
            from ...useful_tools.codex import _base_command
            codex = _base_command()
            check("Codex CLI", bool(codex),
                  f"Codex CLI: found at {codex[0]}" if codex else "Codex CLI: not installed",
                  INSTALL_COMMAND)
            config = None
            try:
                config = read_config(root)
                validate(config)
                check("configuration", True, str(root / "config.yaml"))
            except RemError as error:
                check("configuration", False, str(error), rem_fix=["config"])
            runner = (config or {}).get("runner", "codex")
            binary = {"codex": "codex", "claude-code": "claude", "antigravity": "agy"}.get(runner)
            if binary:
                # The same check init makes before its first run (#1943): on PATH, and Codex signed in.
                from ...rem.runner import ready
                problem, fix = ready({"runner": runner})
                check(f"model runner ({runner})", not problem, problem or shutil.which(binary) or binary, fix)
            import importlib.util
            # Optional (the `co rem` extra): without it an XLSX attachment is named,
            # not read, and nothing said so until a page came back without it.
            sheets = importlib.util.find_spec("openpyxl") is not None
            check("spreadsheet support (co rem extra)", sheets,
                  "openpyxl installed; XLSX attachments are read" if sheets
                  else "not installed; XLSX attachments are named, not read",
                  spreadsheet_install_command())
            from ...rem.service import mailbox_state
            sources = subscriptions(root)
            for kind in ("gmail", "outlook"):
                # "connected" while the daily round read nothing from it (#1974):
                # connected, subscribed and approved are three different facts.
                state, fix = mailbox_state(kind, sources.get(kind, {}))
                if fix.startswith("co rem "):
                    check(f"mailbox {kind}", False, state, rem_fix=fix.split()[2:])
                else:
                    check(f"mailbox {kind}", not fix, state, fix)
            from ...rem.mail_archive import archive_state
            from ...rem.service import now as service_now
            archive = archive_state(root, now=service_now())
            if archive:
                # A stalled archive sent every investigation to the mail servers for a day (#2035).
                check("init mail archive", not archive["stalled"], archive["summary"], rem_fix=["sync"])
            for name, sub in subscriptions(root).items():
                if sub.get("kind") in ("codex", "claude-code") and sub.get("enabled", True):
                    check(f"sessions {name}", Path(sub.get("root", "")).is_dir(), sub.get("root", ""),
                          rem_fix=["sources", "remove", name])
            if (root / "config.yaml").exists():
                schedule = status(root)
                slot = schedule.get("next_run")
                attention = str(schedule["state"]).startswith("Background needs attention")
                check("schedule", slot is not None and not attention,
                      schedule["state"] if attention else f"next run {slot}" if slot else "not installed",
                      rem_fix=["logs"] if attention and slot else ["start"])
            from ...rem import auto_upgrade
            last_upgrade = auto_upgrade.read_upgrade_state()
            if last_upgrade.get("outcome") == "failed":
                check("auto-upgrade", False,
                      f"last upgrade failed ({last_upgrade.get('target') or 'unknown'}): {last_upgrade.get('error', '')}",
                      rem_fix=["upgrade", "run"])
            from ...rem import live_host
            host_session = live_host.host_session_info()
            if host_session["platform"] == "darwin":
                if host_session["running"]:
                    via = " via LaunchAgent" if host_session["launch_agent_loaded"] else ""
                    if host_session["stuck_in_background"]:
                        check(
                            "REM live host session",
                            False,
                            f"pid {host_session['pid']} running in {host_session['session']} session "
                            "(Keychain / Touch ID prompts require Aqua GUI session)",
                            fix=host_session["recovery_command"],
                        )
                    else:
                        check(
                            "REM live host session",
                            True,
                            f"pid {host_session['pid']} running in {host_session['session']} GUI session{via}",
                        )
                else:
                    agent_note = "LaunchAgent installed" if host_session["launch_agent_installed"] else "LaunchAgent not installed"
                    check("REM live host session", True, f"not running ({agent_note})")
            else:
                state_desc = f"pid {host_session['pid']} running (non-macOS)" if host_session["running"] else "not running (non-macOS)"
                check("REM live host session", True, state_desc)
            return checks, (rem_fixes[0] if rem_fixes else ["status"])
        from .rem_output import doctor_board
        _handle(ctx, operation, ["config"], draw=doctor_board)

    # --------------------------------------------------------------- Advanced

    def reflection_records(ctx, subject, compact):
        from ...rem.reflections import compress, records
        _handle(ctx, lambda root: (compress(root, subject) if compact else records(root, subject),
                                  ["list"]), ["list"])

    @rem.command("reflect", cls=V("co rem reflect"))
    def reflect(ctx: typer.Context, subject: str = typer.Argument("", metavar="PAGE"),
                statement: str = typer.Argument("", metavar="STATEMENT"),
                author: str = typer.Option("", "--author"),
                basis: str = typer.Option("", "--basis"),
                compact: bool = typer.Option(False, "--compact"),
                previous: str = typer.Option("", "--previous"),
                applies: str = typer.Option("", "--applies"),
                kind: str = typer.Option("reflection", "--kind"),
                source: List[str] = typer.Option([], "--source"),
                supersedes: List[str] = typer.Option([], "--supersedes")):
        if not statement:
            if author or basis:
                raise typer.BadParameter("--author and --basis go with a STATEMENT")
            return reflection_records(ctx, subject, compact)
        missing = [flag for flag, given in (("--author", author), ("--basis", basis)) if not given]
        if missing or compact:
            raise typer.BadParameter(f"A statement needs {' and '.join(missing)}" if missing else
                                     "--compact reads the records and takes no STATEMENT")
        from ...rem.reflections import add
        _handle(ctx, lambda root: (add(root, subject, statement, author=author, basis=basis,
                 previous=previous, applies=applies, kind=kind, sources=source, supersedes=supersedes),
                 ["investigate", subject]), ["list"])

    @rem.command("propose", help="Old command: REM decides links and questions about its own pages itself; "
                                              "retained as a compatibility alias of a question kept by hand.")
    def propose_review(ctx: typer.Context, kind: str, subject: str, question: str,
                       basis: str = typer.Option(..., "--basis"),
                       related: str = typer.Option("", "--related")):
        from ...rem.reviews import propose
        rem_look.line(f"REM settles its own pages now: `{_next(ctx, ['investigate', subject])}` looks for the answer in the "
                      "sources. This question is kept for `co rem review`.", err=True)
        _handle(ctx, lambda root: (propose(root, kind, [subject, related] if related else [subject],
                                         question, basis), ["review"]), ["list"])

    @rem.command("review", cls=V("co rem review"))
    def review_candidates(ctx: typer.Context, review_id: str = typer.Argument(""),
                          verdict: str = typer.Option("", "--verdict"),
                          author: str = typer.Option("", "--author"),
                          response: str = typer.Option("", "--response"),
                          audio: Optional[Path] = typer.Option(None, "--audio"),
                          local_model: Optional[Path] = typer.Option(None, "--local-model")):
        from ...rem.reviews import decide, listing

        def operation(root):
            from ...rem.files import RemError
            text = response
            if audio:
                if not review_id or not local_model or response:
                    raise RemError("Audio response needs a review ID and --local-model; do not also pass --response")
                from ...rem.voice import transcribe
                text = transcribe(audio, local_model)
            return (decide(root, review_id, verdict, author=author, response=text)
                    if review_id else listing(root)), ["review"]
        _handle(ctx, operation, ["review"])

    @night_stage("abstract")
    def abstract_pages(ctx: typer.Context, rounds: Optional[int] = typer.Option(None, "--rounds", min=1)):
        from .rem_decisions import write_decisions
        write_decisions(ctx, rounds, _handle, _WRITTEN)

    @rem.command("capture", cls=V("co rem capture"))
    def capture_session(ctx: typer.Context, transcript: Optional[Path] = typer.Argument(None),
                        source: str = typer.Option(..., "--source")):
        from ...rem.capture import capture, read_hook

        def operation(root):
            # No FILE: run as a PreCompact / PostCompact / SessionEnd hook, which names it on stdin.
            path, trigger = (transcript.expanduser().resolve(), None) if transcript else read_hook(sys.stdin.read())
            return capture(root, path, source, trigger=trigger), ["sync", "--dry-run"]
        _handle(ctx, operation, ["status"])

    # ------------------- Project pages from the user's own messages (#1943)
    from .rem_projects import add_projects_app
    add_projects_app(rem, factory, _handle, _logged)
    from .rem_decisions import add_decisions_app
    add_decisions_app(rem, _handle, _moved)
    from .rem_import import add_import_app
    add_import_app(rem, factory, _handle)
    from .rem_fleet import add_fleet_app
    add_fleet_app(rem, factory, _handle)
    from .rem_devices import add_devices_app
    add_devices_app(rem, factory, _handle)

    # ------------------------------------------------ Compatibility aliases

    @rem.command("unfinished", help="Old name for `co rem investigate`; retained as a compatibility alias.")
    def list_unfinished(ctx: typer.Context, category: str = typer.Argument("")):
        _moved(ctx, "unfinished", ["investigate", *([category] if category and category != "all" else [])])
        from ...rem.files import Notebook
        def operation(root):
            pages = Notebook(root).unfinished("" if category == "all" else category)
            return pages, ["investigate", pages[0]["path"]] if pages else ["list"]
        _handle(ctx, operation, ["status"])

    @rem.command("models", help="Old name for `co rem config models`; retained as a compatibility alias.")
    def old_models(ctx: typer.Context, as_json: bool = typer.Option(False, "--json")):
        _moved(ctx, "models", ["models"])
        survey_models(ctx, as_json)

    @rem.command("advanced", help="Old name for `co rem --help`, which lists every command; retained as a compatibility alias.")
    def advanced(ctx: typer.Context):
        show("co rem")

    @rem.command("scan", help="Old name for `co rem map people --scan`; retained as a compatibility alias.")
    def old_scan(ctx: typer.Context, what: str = typer.Argument("people"),
                 days: int = typer.Option(150, "--days", min=1),
                 min_mails: int = typer.Option(3, "--min-mails"),
                 min_people: int = typer.Option(2, "--min-people"),
                 mine: List[str] = typer.Option([], "--mine")):
        _moved(ctx, "scan", ["scan", what])
        scan_sources(ctx, what, days=days, min_mails=min_mails, min_people=min_people, mine=mine)

    @rem.command("map-skills", help="Old name for `co rem map skills`; retained as a compatibility alias.")
    def old_map_skills(ctx: typer.Context, skills_dir: List[Path] = typer.Option([], "--skills-dir")):
        _moved(ctx, "map-skills", ["map-skills"])
        map_skill_pages(ctx, skills_dir)

    @rem.command("backfill", help="Old name for `co rem map topics`; retained as a compatibility alias.")
    def old_backfill(ctx: typer.Context, what: str = typer.Argument("topics"),
                     dry_run: bool = typer.Option(False, "--dry-run"),
                     propose: bool = typer.Option(False, "--propose")):
        if what != "topics":
            raise typer.BadParameter("backfill takes topics")
        _moved(ctx, "backfill", ["backfill", "topics"])
        map_topic_pages(ctx, dry_run=dry_run, propose=propose)

    @rem.command("stub", help="Old name for `co rem investigate KIND NAME --email ADDRESS`; retained as a compatibility alias.")
    def old_stub(ctx: typer.Context, kind: str = typer.Argument(...), name: str = typer.Argument(...),
                 handle: List[str] = typer.Option([], "--handle"),
                 path: List[str] = typer.Option([], "--path"),
                 domain: List[str] = typer.Option([], "--domain"),
                 person: List[str] = typer.Option([], "--person"),
                 email: str = typer.Option("", "--email")):
        def run(root):
            known = [("--email", email), *(("--domain", each) for each in domain), *(("--path", each) for each in path)]
            _moved(ctx, "stub", ["stub", kind, name, *(word for flag, given in known if given for word in (flag, given))])
            record, made = _new_page(root, kind, name, handle=handle, path=path, domain=domain, person=person, email=email)
            return {"record": record, "created": made}, ["investigate", record, *sum((["--handle", h] for h in handle), [])]
        _handle(ctx, run, ["investigate"])

    @rem.command("list", help="Old name for `co rem search --in CATEGORY`; retained as a compatibility alias.")
    def list_records(ctx: typer.Context, category: str = typer.Argument(""),
                     aliases: bool = typer.Option(False, "--aliases"),
                     review: bool = typer.Option(False, "--review"),
                     table: bool = typer.Option(False, "--table"),
                     company: str = typer.Option("", "--company"),
                     open_only: bool = typer.Option(False, "--open"),
                     sort: str = typer.Option("activity", "--sort")):
        flags = [flag for flag, on in (("--aliases", aliases), ("--review", review), ("--table", table)) if on]
        _moved(ctx, "list", ["list", *([category] if category else []), *flags])
        list_pages(ctx, category, aliases=aliases, review=review, table=table, company=company,
                   open_only=open_only, sort=sort)

    @rem.command("reflections", help="Old name for `co rem reflect PAGE`; retained as a compatibility alias.")
    def list_reflections(ctx: typer.Context, subject: str = typer.Argument(""),
                         compact: bool = typer.Option(False, "--compact")):
        _moved(ctx, "reflections", ["reflections", *([subject] if subject else []), *(["--compact"] if compact else [])])
        reflection_records(ctx, subject, compact)

    @rem.command("people", help="Old name for `co rem search --in people --aliases`; retained as a compatibility alias.")
    def list_people(ctx: typer.Context):
        _moved(ctx, "people", ["list", "people", "--aliases"])
        from ...rem.files import Notebook
        _handle(ctx, lambda root: (Notebook(root).people(), ["list", "people"]), ["list", "people"])

    @rem.command("daily", help="Old name for `co rem sync`; retained as a compatibility alias.")
    def daily_round(ctx: typer.Context, days: int = typer.Option(30, "--days", min=1),
                    scheduled: bool = typer.Option(False, "--scheduled")):
        # Installed launchd jobs still call `daily --scheduled`; the notice goes
        # to their log, not to a person, so it is kept to one line.
        _moved(ctx, "daily", ["sync"])
        _sync(ctx, "", "", False, scheduled, False, days)

    @rem.command("subscriptions", help="Old name for `co rem sources`; retained as a compatibility alias.")
    def inspect_subscriptions(ctx: typer.Context):
        _moved(ctx, "subscriptions", ["sources"])
        from ...rem.service import subscriptions
        _handle(ctx, lambda root: (subscriptions(root), ["sources"]), ["config"])

    @rem.command("subscribe", help="Old name for `co rem sources add`; retained as a compatibility alias.")
    def subscribe(ctx: typer.Context, name: str = typer.Argument(...),
                  chat: List[str] = typer.Option([], "--chat"),
                  project: str = typer.Option("", "--project"),
                  about: str = typer.Option("", "--about"),
                  since: str = typer.Option("", "--since"),
                  only: bool = typer.Option(False, "--only"),
                  force: bool = typer.Option(False, "--force")):
        _moved(ctx, "subscribe", ["sources", "add", name])
        _add_source(ctx, name, chat, project, about, since, only, force)

    @rem.command("unsubscribe", help="Old name for `co rem sources remove`; retained as a compatibility alias.")
    def unsubscribe(ctx: typer.Context, name: str = typer.Argument(...),
                    chat: List[str] = typer.Option([], "--chat")):
        _moved(ctx, "unsubscribe", ["sources", "remove", name])
        _remove_source(ctx, name, chat)

    @rem.command("route", help="Old name for `co rem config set route.<stage>`; retained as a compatibility alias.")
    def route_stage(ctx: typer.Context, stage: str = typer.Argument(""),
                    runner: str = typer.Option("", "--runner"),
                    model: str = typer.Option("", "--model"),
                    clear: bool = typer.Option(False, "--clear")):
        _moved(ctx, "route", ["config", "set", f"route.{stage or '<stage>'}", model or "<model>"])
        from ...rem.inquiry import clear_route, routing, set_route
        def operation(root):
            from ...rem.files import RemError
            if clear and (runner or model):
                raise RemError("Do not combine --clear with --runner or --model")
            value = clear_route(root, stage) if clear else set_route(root, stage, runner, model) if stage else routing(root)
            return value, ["config"]
        _handle(ctx, operation, ["config"])

    @rem.command("usage", help="Old name for `co rem logs --usage`; retained as a compatibility alias.")
    def usage(ctx: typer.Context, days: int = typer.Option(0, "--days")):
        _moved(ctx, "usage", ["logs", "--usage"])
        from ...rem.service import usage_report
        _handle(ctx, lambda root: (usage_report(root, days or None), ["logs"]), ["logs"])

    order = ("init map investigate catchup open show search edit delete merge person reflect start stop status exec next submit "
             "sources config upgrade logs morning doctor headlines privacy-migrate history propose review capture sync "
             "collect abstract translate tag deepen enrich muse list decisions reflections scan map-skills "
             "backfill stub models advanced unfinished people daily subscriptions subscribe unsubscribe route "
             "usage").split()
    rem.registered_commands.sort(key=lambda command: order.index(command.name))
    return rem
