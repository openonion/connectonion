"""`co rem status` as a small status card (#1996).

Status printed every field it had: the schedule times twice, the launchd
plist, "Known attempts / Total attempts" three times, a whole run record --
and never the notebook itself. The owner has 154 skill pages; status did not
say so. Now it answers what someone opening it wants to know, one line each:
is it running, what is in the notebook and how much is written, what ran
today, which mailboxes are read (and the command that fixes one that is not),
what ran last. Everything else is behind --verbose. `--json` is untouched:
this module only draws the same result.
"""

from datetime import datetime
from pathlib import Path

from .. import style
from . import rem_look
from .rem_look import highlight

CATEGORIES = (("people", "People"), ("projects", "Projects"), ("orgs", "Organisations"), ("skills", "Skills"),
              ("sessions", "Agent sessions"))


def _turn_label(turn: dict) -> str:
    result = turn['result']
    if turn.get('exit_code') is not None:
        result += f" · exit {turn['exit_code']}"
    if not turn.get('route_retry'):
        return result
    if turn['result'] == 'running':
        return 'Codex retry in progress'
    if turn.get('failure_code') == 'workspace_routing':
        return 'Codex workspace still unreachable after one retry'
    return result + ' · retried Codex once'


def card(root, value: dict, spell, *, verbose: bool = False, show_private: bool = False) -> str:
    """The status result as markup (the plain text is the same markup read without its styles).

    `spell` turns arguments into the command as this user types it (`_next`).
    The notebook's own words (the calendar, the day plan, a turn's reason) are a glance: sensitive passages
    hidden and links shortened to their host, unless `show_private` (rem_look.glance).
    A notebook consolidates overnight, so after the title it says what happened
    today before what it holds (1.9.0a9); every value starts at one column.
    """
    from ...rem.census import pages
    from ...rem.migrate import program
    found = pages(Path(root))
    counts = notebook(root, found)
    seen = (lambda text: text) if show_private else rem_look.glance
    lines = [*_header(value, program()), "", *_attention(value, seen), *_paused(root, value, spell), *_waiting(root, found, value), *_today(root, value), "",
             *(highlight(part) for row in value.get('stages', []) for part in _clause_rows(row['text'])), "",
             *([highlight(seen(value['calendar']['text'])), ""] if value.get('calendar') else []),
             *([highlight(seen(value['day_plan']['text'])), ""] if value.get('day_plan') else []),
             *_notebook(root, value, counts, spell), "",
             *_mailboxes(root, spell), *_stale_sources(value, spell), *_archive(value, spell), ""]
    if value.get('models'):
        lines += [rem_look.section('Models'), *(row for line in value['models'] for row in _level_rows(line))]
    if value.get('schedule_runner'):
        lines += [rem_look.section('Schedule runner', value['schedule_runner'])]
    if (window := value.get('schedule_window')) and (window.get('window_end') or verbose):
        lines += [rem_look.section('Schedule window', window['summary'])]
    if (up := value.get('auto_upgrade')) and up.get('outcome') in ('failed', 'upgraded'):
        label = (style.warn(f"failed ({up.get('target') or 'unknown'}): {up.get('error', '')}")
                 if up['outcome'] == 'failed'
                 else f"upgraded {up.get('from', '')} -> {up.get('to', '')}" + (" · reader prewarmed" if up.get('prewarmed') else ""))
        lines += [rem_look.section('Auto-upgrade', label)]
    if value.get("wechat_reviews"):
        lines.append(rem_look.section("Pages with WeChat evidence today", wechat_review_text(value["wechat_reviews"])))
    if value.get('last_turn'):
        turn = value['last_turn']
        lines += [rem_look.section('Last turn', f"{_turn_label(turn)} · {_local(root, turn.get('finished_at') or turn['started_at'])}")]
        if turn.get('started_codex_after_s') is not None:
            lines += [rem_look.follow(style.muted(f"Codex startup: {turn['started_codex_after_s']:g}s"), glyph='')]
        handled = ((value.get('schedule_failure') or {}).get('stuck') or {}).get('handled')
        if turn.get('reason') and handled:
            # The installed build already sets this failure aside (#3413): its old advice (map-skills, start)
            # cannot fix it and nothing needs restarting.
            lines += [rem_look.follow(style.muted(_handled_said(value)), glyph='')]
        elif turn.get('reason'):
            lines += [rem_look.follow(highlight(seen(turn['reason'])), glyph='')]
            if turn['result'] == 'failed' and not turn.get('produced_nothing'):
                lines += [rem_look.follow(style.command(spell(['start'])) + style.muted(' after fixing the cause'), glyph='')]
        if turn['result'] in ('failed', 'timed-out') and turn.get('log'):
            # `tidy` removes the log after a grace period; the receipt beside it stays.
            log = Path(turn['log'])
            lines += [rem_look.follow(highlight(f"Read turn log: {log}" if log.is_file()
                                                else f"Turn receipt: {log.with_suffix('.json')}"), glyph='')]
    lines += [*_round(value), *_tonight(value), *_nights(value), *_budget(root, value, verbose), *_last_runs(root), *_parked(root)]
    if verbose:
        from .rem_output import _lines
        lines += ["", style.label("Details"), *(highlight(seen(line)) for line in _lines(value, indent=2))]
    return "\n".join([*lines, ""])


def _paused(root, value, spell):
    """The Codex week's floor holding REM, said first, with when it began and what to do (#2938).

    Two nights of turns stopped at the floor while status, the night stats and
    the morning note all read as quiet. Whether to raise the floor or to wait is
    the owner's: both are named, neither is chosen.
    """
    from ...rem.config import read_config
    from ...rem.service import notebook_zone
    found = value.get('paused')
    if not found:
        return []
    zone = notebook_zone(read_config(Path(root)))
    since = datetime.fromisoformat(found['since']).astimezone(zone)
    resets = (f"until the week resets {datetime.fromtimestamp(found['resets_at'], zone):%a %d %b %H:%M}"
              if found.get('resets_at') else "until the Codex week resets")
    # Past the floor translation and tagging go on to the ceiling (#3195): the head says which stopped.
    from ...rem.quota import cheap_go_on
    day = f" until {datetime.fromtimestamp(found['resets_at'], zone):%a}" if found.get('resets_at') else " until the week resets"
    held = ("investigation paused" + day + "; translation and tagging continue" if cheap_go_on(found)
            else "investigation, translation and tagging paused" + day)
    return [rem_look.section('Codex week', style.warn(f"Codex week at {found['used_percent']}%: {held}.")),
            rem_look.follow(highlight(f"Paused since {since:%a %d %b %H:%M}, at the {found['floor']}% floor kept for your "
                                      "own work" + (f"; translation and tagging stop at {found['ceiling']}%"
                                                    if "ceiling" in found else "") + "."), glyph=''),
            rem_look.follow(highlight(f"No investigation runs {resets}; mail is still read."), glyph=''),
            rem_look.follow(style.muted("To let REM work before then, raise the floor: ")
                            + style.command(spell(['config', 'set', 'limits.quota_floor_percent', 'PERCENT']))), '']


def _round(value):
    """A round no later slot has moved says so, with why (D-104: status tells the truth)."""
    found = value.get('round')
    if not found or found['state'] != 'stuck':
        return []
    if value.get('paused') and 'floor kept for your own work' in found['reason']:
        return []  # the Codex week line above already says it, as a pause and not as stuck
    return [rem_look.section('Round', style.warn(f"stuck since {found['since'][:16].replace('T', ' ')}")),
            rem_look.follow(highlight(found['reason']), glyph=''), '']


def _nights(value):
    """Per night, measured: what the schedule bought (D-104); schedules are compared on these."""
    lines = []
    for row in value.get('nights') or []:
        # Three short lines: status stays within 80 columns.
        lines += [rem_look.section('Night ' + row['night'][5:], (
                      f"{row['turns']} turns · {row['tasks_accepted']} accepted · {row['tasks_parked']} parked · "
                      f"{row['tasks_failed']} failed")),
                  rem_look.follow(highlight(f"{row['drafts']} drafts · {row['mail_read']} mail"), glyph=''),
                  rem_look.follow(highlight(f"{row['minutes_busy']} min busy · {row['minutes_idle']} min idle 22–07 · "
                                            f"{row['profile']}"), glyph='')]
    return [*lines, ''] if lines else []


def _tonight(value):
    night = value.get('tonight')
    if night is None:
        return []
    counts = f"{night['items']} items · {night['drafts']} drafts · {night['already_handled']} already handled · {night['tasks']} tasks"
    rest = f"{night['could_not_prepare']} could not be prepared"
    if night['no_reply']:
        rest += f" · {night['no_reply']} no reply needed"
    mode = 'automatic after drafts' if value.get('tasks', {}).get('auto') else 'await morning approval (tasks.auto false)'
    return [rem_look.section('Tonight', counts), rem_look.follow(highlight(rest), glyph=''),
            rem_look.follow(highlight('tasks ' + mode), glyph=''),
            *(rem_look.follow(highlight(f"{row['title']}: {row['text']} — {row['reason']}"), glyph='') for row in night['unprepared']), '']


def _attention(value: dict, seen) -> list[str]:
    """What to look at first, each with what to do and the command to start with (#4165). Nothing when there is nothing."""
    found = value.get("attention") or []
    lines = [rem_look.section("Look at first", f"{len(found)} thing{'' if len(found) == 1 else 's'}")] if found else []
    for item in found:
        lines += [rem_look.follow(highlight(seen(item["what"])), glyph=""), rem_look.follow(style.muted(item["do"]), glyph=""),
                  rem_look.follow(highlight(item["next"]))]
    return [*lines, ""] if lines else []


def _waiting(root, found: dict, value: dict | None = None) -> list[str]:
    """What needs the owner, first: the open threads waiting on them, counted as the reader's home counts them."""
    from ...rem.census import open_threads, waiting_counts
    from ...rem.connections import connections
    found = waiting_counts(open_threads(Path(root), found), connections(Path(root), stale=(value or {}).get("stale_sources")))
    unmatched = (value or {}).get('closed_unmatched', 0)
    # A mark kept although its line is gone (#3174): said, so nothing the owner closed is lost quietly.
    gone = [rem_look.follow(f"{_plural(unmatched, 'closed item')} no longer match a line on their page", glyph='')] if unmatched else []
    return [rem_look.section("Waiting on you", f"{_number(found['mine'])} of {_plural(found['open'], 'open item')}"),
            *gone, ""]


def _budget(root, value: dict, verbose: bool) -> list[str]:
    """The week's investigation points and the Codex week, two lines; what a point is only with --verbose.

    "0 of 10 points" beside 3.0M tokens today read as a contradiction (#2008):
    points are percent of the Codex week, moved only by investigations. Codex
    reports whole percents, so a run under one is counted from its tokens
    (#1990). Five lines of it buried the last run (UI audit, 2026-10-15).
    """
    budget = value.get("investigation_quota")
    if not budget:
        return []
    from ...rem.quota import FAST_COST, TOKENS_PER_POINT
    # "0% used on pro; resets Thu 22 Oct 17:24" is one line; a longer note goes under --verbose.
    parts = f"Codex week {value.get('codex_week') or 'unknown'}".split("; ")
    week = [" · ".join(parts)] if len(" · ".join(parts)) <= 80 - rem_look.COLUMN else parts
    lines = [rem_look.section("Budget", f"{_number(budget['spent_points'])} of {_number(budget['budget_points'])} "
                              "investigation points this week  "
                              + rem_look.meter(budget["spent_points"], budget["budget_points"])),
             rem_look.follow(highlight(week[0]), glyph="")]
    if verbose:
        from ...rem.config import read_config
        config = read_config(root)
        tokens = TOKENS_PER_POINT[config["efforts"]["investigate"]] // (FAST_COST if config["speed"] == "fast" else 1)
        lines += [*(rem_look.follow(highlight(part), glyph="") for part in week[1:]),
                  rem_look.follow(style.muted("a point is 1% of your Codex week, spent by investigations only"),
                                  glyph=""),
                  rem_look.follow(style.muted(f"a run under 1% counts fresh tokens, {tokens:,} "
                                              "tokens a point"), glyph="")]
    return [*lines, ""]


def _last_runs(root) -> list[str]:
    """The last run that finished and how it ended; a run going now on one line under it.

    "Last run sync · running · 0 pages changed" read as a sync that changed
    nothing, while the one before it had finished and changed a page.
    """
    from ...rem.service import run_logs, seen_outcome
    zone, logs = _zone(root), run_logs(root)
    done = next((run for run in logs if seen_outcome(run) != "running"), None)
    lines = [rem_look.section("Last run", _last_run(done and {**done, "outcome": seen_outcome(done)}, zone))]
    running = [run for run in logs if seen_outcome(run) == "running"]
    if running:
        lines.append(rem_look.follow(style.muted(_running(running[0], zone)), glyph=""))
    return lines


def _parked(root) -> list[str]:
    """Pages a round set aside (refused again and again, or a hung preparation); retried on a later day."""
    from ...rem.refusals import refused_pages
    parked = [(record, entry["parked"]) for record, entry in refused_pages(root).items() if entry.get("parked")]
    if not parked:
        return []
    lines = [rem_look.section("Parked", style.muted("retried on a later day"))]
    return lines + [rem_look.follow(highlight(f"{record} · {why[:200]}"), glyph="") for record, why in parked]


def _running(run: dict, zone) -> str:
    from datetime import datetime
    what = " ".join(filter(None, [run.get("phase") or "sync", run.get("record")]))
    started = datetime.fromisoformat(run["started_at"]).astimezone(zone).strftime("%H:%M")
    return f"{what} running since {started}"


def wechat_review_text(checks):
    parts = [f"{checks['passed']} of {checks['reviewed']} passed"]
    for key, label in (("retention", "would remove prior claims"), ("missing_guidance", "missing WeChat instructions"),
                       ("insufficient", "inconclusive"), ("unavailable", "missing original"),
                       ("unsupported", "unsupported claim"), ("parked", "parked")):
        if count := checks.get(key):
            suffix = "s" if count != 1 and key in ("unavailable", "unsupported") else ""
            parts.append(f"{count} {label}{suffix}")
    if len(parts) > 1:
        parts.append("see co rem logs")
    return " · ".join(parts)


def status_next(value: dict) -> list:
    """What status ends on: the step its first line names, or the log once it runs by itself.

    It ended on `co rem logs` whatever it said, so a notebook that was never
    started read "run co rem start" and then "Next: co rem logs".
    """
    if not value.get("configured"):
        return ["init"]
    if str(value.get("state", "")).startswith("Background needs attention"):
        if "run `co rem stop`" in value["state"]:
            return ["stop"]
        if "Codex missed the " in value["state"]:
            return ["start"]
        return ["logs"] if value.get("next_run") else ["start"]
    if str(value.get("state", "")).startswith(("Running", "Scheduled")):
        return ["logs"]
    if value.get("root"):
        _, arguments = next_to_write(Path(value["root"]), notebook(value["root"]))
        if arguments:
            return arguments
    return ["logs"] if str(value.get("state", "")).startswith(("Running", "Scheduled")) else ["start"]


def notebook(root, found: dict | None = None) -> dict:
    """Pages per category, mapped and written, counted the way the reader counts them (`rem.census`)."""
    from ...rem.census import counts
    return counts(Path(root), found)


def _zone(root):
    from ...rem.config import read_config
    from ...rem.service import notebook_zone
    return notebook_zone(read_config(root))


def _sources_mapped(root) -> list[str]:
    """One row per source that yields pages: when it was mapped, what it made, what still waits (#3331)."""
    from ...rem.coverage import source_coverage
    from ...rem.onboard import summary, yields
    from ...rem.service import subscriptions
    rows = []
    for name, sub in subscriptions(root).items():
        if not (sub.get("enabled") and sub.get("consented") and yields(sub)):
            continue
        done = summary(root, name)
        made = ", ".join(f"{n} {kind}" for kind, n in done["created"].items() if n) or "no new pages"
        # Session sources are read by the daily round; "never mapped" beside
        # "Agent sessions 542 of 542" read as a contradiction (#3864).
        never = "never mapped" if "people" in yields(sub) else "read daily, not mapped for pages"
        when = {"never": never, "earlier": f"mapped earlier · {done.get('pages', 0)} pages"}.get(
            done["mapped_at"], done["mapped_at"][:10])
        text = f"{when} · {made} · {done['to_investigate']} to investigate" + (
            f" · {done['coverage']}" if done.get("coverage") else "")
        rows.append(rem_look.row(f"Source {name}", text + (f" · {done['error']}" if done.get("error") else "")))
        # How much of the source REM can read (#3353): a gap and its fix, never a silent shortfall.
        coverage = source_coverage(name, sub)
        if coverage and coverage["skipped"]:
            rows.append(rem_look.follow(coverage["line"], glyph=""))
    return rows


def _private_unwritten(root) -> int:
    """Mapped private projects require a named-page request, not a category write (#2079)."""
    from ...rem.files import Notebook
    from ...rem.merge import mapped_only
    from ...rem.project_pages import private
    book = Notebook(root)
    return sum(mapped_only(text := book.read(record)) and private(record, text)
               for record in book.list("projects"))


def next_to_write(root, counts: dict, *, scheduled: bool = False) -> tuple:
    """(what to write next, the arguments of the command that writes it), or ('', [])."""
    from ...rem.files import Notebook, read_json, state_path
    from ...rem.merge import mapped_only
    owner = (read_json(state_path(root, "map.json"), {}).get("owner") or {}).get("record")
    book = Notebook(root)
    if owner and book.exists(owner) and mapped_only(book.read(owner)):
        if scheduled:
            return "your own page queued for tonight", []
        return "your own page", ["investigate", "me"]
    if not any(row["mapped"] for row in counts.values()):
        return "nothing mapped yet", ["init"]
    for category, label in CATEGORIES:
        left = counts[category]["mapped"] > counts[category]["written"] and queued_unwritten(root, category)
        if left:
            if scheduled:
                return f"{left:,} {label.lower()} page{'s' if left != 1 else ''} queued{_pace(root, left)}", []
            return f"{left:,} {label.lower()} page{'s' if left != 1 else ''} not written", ["investigate", category]
    return "", []


def _pace(root, left: int) -> str:
    """" for tonight" only when the night gets through the queue (#3420), else the pace it really keeps."""
    from ...rem.queue import night_pace
    from ...rem.service import run_logs
    pace = night_pace(root, run_logs(root))
    if pace and left <= pace:
        return " for tonight"
    return f" · the night investigates about {pace}" if pace else ""


def queued_unwritten(root, category: str) -> int:
    """Unwritten pages `co rem investigate CATEGORY` would write: its own queue's, so never one it leaves out.

    The census's mapped minus written said "1 organisations page not written
    → co rem investigate orgs" for the owner's own company, which that command
    never investigates and so did nothing; a private project is the same (#2079).
    """
    from ...rem.census import written
    from ...rem.files import Notebook
    from ...rem.queue import order
    book = Notebook(root)
    return sum(not written(book.read(row["path"])) for row in order(Path(root), category))


def _number(value) -> str:
    return style.count(f"{value:,}")


def _plural(number: int, word: str) -> str:
    return f"{_number(number)} {word}{'s' if number != 1 else ''}"


def _header(value: dict, program: str) -> list[str]:
    """The title and the state's short name on one line; what the state asks for under it, muted.

    "not scheduled here — the saved schedule belongs to another notebook or
    was removed; co rem start schedules this one · no run scheduled" was one
    line of 130 characters, wrapped in two by an 80-column terminal.
    """
    state = value["state"].replace("`", "")
    head, _, rest = state.partition(" — ")
    if not rest:
        head, _, rest = state.partition("; ")
    head = head[:1].lower() + head[1:]
    # A state that is not running already says nothing is scheduled.
    tail = " · no run scheduled" if not value.get("next_run") and head.startswith("running") else ""
    worker = value.get("worker") or {}
    if (worker.get("last_scheduled_outcome") == "budget_exhausted"
            and str(worker.get("last_scheduled_slot", ""))[:10] == value.get("date")):
        head += " · daily cap reached"
    lines = [style.heading(f"{program} status") + " · " + highlight(head + tail)]
    return lines + ["  " + highlight(part.strip()) for part in rest.split("; ") if part.strip()]


def _notebook(root, value: dict, counts: dict, spell) -> list[str]:
    """Each category's pages, written of mapped, as a meter and two right-aligned counts."""
    where = str(value["root"]).replace(str(Path.home()), "~", 1)
    built = "  (not built yet)" if not value.get("configured") else ""
    lines = [rem_look.section("Notebook", style.path(where) + built)]
    coverage = value.get("people_coverage", {})
    rows = [(label, {"written": coverage.get("covered", 0), "mapped": coverage.get("total", 0)}
             if category == "people" else counts[category]) for category, label in CATEGORIES]
    wide = max(len(f"{row['mapped']:,}") for _, row in rows)
    for label, row in rows:
        done, total = row["written"], row["mapped"]
        share = f"{round(100 * done / total)}%" if total else "—"
        lines.append(rem_look.row(label, rem_look.meter(done, total) + "  "
                                  + _number(done).rjust(len(_number(done)) + wide - len(f"{done:,}"))
                                  + style.muted(" of ") + _number(total)
                                  + " " * (wide - len(f"{total:,}")) + "  " + style.muted(share.rjust(4))))
    lines.append(rem_look.follow(style.muted(f"Other rows: {rem_look.WRITTEN} written  {rem_look.MAPPED} mapped, not written yet"),
                                 glyph=""))
    lines.append(rem_look.row("People coverage", "pages for correspondents meeting the page rule in the archive"))
    if coverage.get("missing"):
        lines.append(rem_look.follow(style.muted(
            "1 person you write to has no page yet" if coverage["missing"] == 1
            else f"{coverage['missing']} people you write to have no page yet"), glyph=""))
    for line in _sources_mapped(root):
        lines.append(line)
    if private := _private_unwritten(root):
        lines.append(rem_look.row("Private projects", f"{private:,} unwritten; write only when you name the page"))
    scheduled = bool(value.get("next_run") and value.get("worker", {}).get("enabled"))
    what, arguments = next_to_write(root, counts, scheduled=scheduled)
    if what:
        lines.append(rem_look.row("To write next", what))
        if arguments:
            lines.append(rem_look.follow(style.command(spell(arguments))))
        if scheduled and not arguments:
            lines.append(rem_look.follow(style.muted("Work queued for the next scheduled run."), glyph=""))
    for language, coverage in value.get("translation_coverage", {}).items():
        done, total = coverage["translated"], coverage["total"]
        if not coverage.get("requested"):
            outcome = "not requested"
            from ...rem.config import read_config
            requested = list(dict.fromkeys([*read_config(root)["languages"], language]))
            command = ["config", "set", "languages", ",".join(requested)]
        elif scheduled:
            outcome, command = f"{coverage['queued']} queued for tonight", []
        else:
            outcome, command = "schedule off", ["start"]
        lines.append(rem_look.row(language, f"{done} of {total} pages translated · {outcome}"))
        if command:
            lines.append(rem_look.follow(style.command(spell(command))))
    return lines


def _turns_said(count: int, empty: int) -> str:
    """"turns failed", and how many of them ran to the end with nothing to show for it."""
    if empty == count:
        return 'turn ran but produced nothing' if count == 1 else 'turns ran but produced nothing'
    failed = 'turn failed' if count == 1 else 'turns failed'
    return f"{failed} ({empty} ran but produced nothing)" if empty else failed


def _today(root, value: dict) -> list[str]:
    """What the notebook did today, first: pages changed and material read, then what it cost."""
    from ...rem.config import read_config
    from ...rem.service import notebook_zone, run_logs, runs_today
    _, recent = runs_today(run_logs(root), notebook_zone(read_config(root)))
    changed = len({page for record in recent for page in record.get("changed") or []})
    items = sum(record.get("items") or 0 for record in recent if isinstance(record.get("items"), int))
    runs = value.get("batches_today", 0)
    warning = value.get('schedule_failure')
    action = ('Resolve the blocker, then run co rem start.' if warning and warning['code'] == 'blocked'
              else 'Retried automatically.')
    failure = [highlight(f"Last scheduled turn did not finish: {warning['evidence']} · {action}")] if warning else []
    if warning and warning.get('failures'):
        count = warning['failures']
        since = _local(root, warning['since'])
        if (warning.get('stuck') or {}).get('handled'):
            failure = [highlight(f"Background: the last {count} {_turns_said(count, warning.get('empty', 0))}, "
                                 f"since {since}, on one page. {_handled_said(value)}")]
        else:
            from ...rem.turn_failure import FAILURES
            next_step = FAILURES.get(warning.get("failure_code"), ("", "co rem logs"))[1]
            failure = [highlight(f"Background: the last {count} {_turns_said(count, warning.get('empty', 0))}, "
                                 f"since {since}. Last error: {warning['evidence']}. Next: {next_step}")]
    if not runs:
        if warning and warning.get("failure_code"):
            return [*failure, rem_look.section("Today", style.muted("No completed batches yet."))]
        return [*failure, rem_look.section("Today", style.muted(f"nothing ran yet ({value.get('date', '')})"))]
    usage = value.get("usage_today") or {}
    spent = ("tokens unknown" if usage.get("input_tokens") is None else
             f"{_compact(usage['input_tokens'])} tokens in · {_compact(usage.get('output_tokens') or 0)} out")
    missing = usage.get("runs_without_usage") or 0
    if missing and usage.get("input_tokens") is not None:
        spent += f" ({_plural(missing, 'run')} without usage)"
    return [*failure, rem_look.section("Today", f"{_plural(changed, 'page')} changed · {_plural(items, 'item')} read · "
                             f"{_plural(runs, 'run')}"),
            rem_look.follow(spent, glyph="")]


def _local(root, stamp: str) -> str:
    """An ISO instant in the notebook's own zone, with the zone's name (#3413: status said UTC to an owner in Sydney)."""
    try:
        moment = datetime.fromisoformat(str(stamp).replace('Z', '+00:00'))
    except ValueError:
        return str(stamp)
    if moment.tzinfo is None:
        return str(stamp)
    local = moment.astimezone(_zone(root))
    return f"{local:%Y-%m-%d %H:%M} {local.tzname() or ''}".rstrip()


def _handled_said(value: dict) -> str:
    """The installed build already sets the repeated failure aside: say so, with the next round (#3413)."""
    upcoming = value.get('next_run')
    when = f" ({str(upcoming)[11:16]})" if upcoming and len(str(upcoming)) >= 16 else ''
    return f"This release already handles it; the next round{when} skips it. Nothing to do."


def _mailboxes(root, spell=lambda arguments: "co rem " + " ".join(arguments)) -> list[str]:
    """One line a mailbox: ✓ read, ✗ not, and the command that fixes it on the line under."""
    from ...rem.service import MAIL_KINDS, mailbox_state, subscriptions
    sources, lines = subscriptions(root), [style.label("Mailboxes")]
    for kind in MAIL_KINDS:
        source = sources.get(kind, {})
        state, fix = mailbox_state(kind, source, root=root)
        mark = style.ok(rem_look.FINE) if not fix and not source.get("unsubscribed") else style.warn(rem_look.BROKEN)
        lines.append(rem_look.row(kind.title(), highlight(state), mark))
        if fix:
            command = spell(["logs"]) if fix == "co rem logs" else fix
            lines.append(rem_look.follow(style.command(command)))
    return lines



def _stale_sources(value: dict, spell=lambda arguments: "co rem " + " ".join(arguments)) -> list[str]:
    """A read source that brought nothing new for days (#3524): ✗, since when, and what holds it."""
    rows = []
    for row in value.get("stale_sources") or []:
        if row.get("fix") == "session_import":
            detail = row.get("error") or f"Session files waiting for import for {row['days']} days"
            rows.append(rem_look.row(row["source"], highlight(detail), style.warn(rem_look.BROKEN)))
            continue
        last = f"; last {row['last'][:10]}" if row.get("last") else ""
        why = (f"; held: {row['held']}" if row.get("held")
               else "; the last read failed" if row.get("error") else "")
        rows.append(rem_look.row(f"No news {row['source']}",
                                 highlight(f"nothing new for {row['days']} days{last}{why}"),
                                 style.warn(rem_look.BROKEN)))
        rows.append(rem_look.follow(style.command(spell(["logs"]))))
    return rows

def _archive(value: dict, spell=lambda arguments: "co rem " + " ".join(arguments)) -> list[str]:
    """An unfinished init mail archive (#2035): ↻ and how far it got; nothing once it is complete."""
    archive = value.get("mail_archive")
    if not archive:
        return []
    if "on_disk" not in archive:   # a result from before the archive said its counts
        return [rem_look.row("Archive", highlight(archive["summary"]), style.muted(rem_look.RESUMES))]
    saved = f"{_number(archive['on_disk'])} of {_number(archive['target'])} mail bodies saved"
    if not archive.get("stalled"):
        return [rem_look.row("Archive", saved + style.muted(" · saving"), style.muted(rem_look.RESUMES))]
    since = str(archive.get("updated", ""))[:16].replace("T", " ")
    resume = ("queued to resume from saved bodies on the next scheduled run"
              if value.get("next_run") and value.get("worker", {}).get("enabled")
              else "background updates resume it from saved bodies when enabled")
    return [rem_look.row("Archive", saved + " · " + style.warn(f"stalled since {since}"), style.warn(rem_look.RESUMES)),
            rem_look.follow(style.muted("investigations ask the mail servers until it is done"), glyph=""),
            rem_look.follow(style.muted(resume), glyph="")]


def _last_run(run, zone) -> str:
    """What ran and how it ended, then when and what it changed on the line under (#2008: the notebook's zone)."""
    from datetime import datetime
    if not run:
        return style.muted("none yet")
    what = " ".join(filter(None, [run.get("phase") or "sync", run.get("record")]))
    outcome = str(run.get("outcome", "unknown")).replace("_", " ")
    if run.get("outcome") == "budget_exhausted":
        outcome = "daily cap reached"
    started = datetime.fromisoformat(run["started_at"]).astimezone(zone).strftime("%Y-%m-%d %H:%M")
    detail = [highlight(started), _plural(len(run.get("changed") or []), "page") + " changed"]
    tokens = (run.get("usage") or {}).get("input_tokens")
    if tokens is not None:
        detail.append(f"{_compact(tokens)} tokens in")
    if run.get("model") and run.get("effort"):
        # What the worker was started at: REM passes both, so an owner's own Codex setting is not it.
        detail.append(f"{run['model']} at {run['effort']} effort, {run.get('speed') or 'standard'}")
    return highlight(what) + " · " + highlight(outcome) + "\n" + rem_look.follow(" · ".join(detail), glyph="")


def _compact(tokens) -> str:
    return style.count(rem_look.compact(tokens))


def _clause_rows(text: str) -> list[str]:
    """A stage's sentence broken after a `;` wherever the next clause would pass
    80 columns, the rest two spaces in. The Abstract line gained its three page
    counts and the Investigate line its shares and budget hold, and each ran past
    the width every other row of status keeps. `--json` keeps the one sentence."""
    import textwrap
    rows = []
    for clause in text.split('; '):
        first, *rest = textwrap.wrap(clause, 78, break_on_hyphens=False, break_long_words=False)
        if rows and len(rows[-1]) + 2 + len(first) <= 80:
            rows[-1] += '; ' + first
        else:
            if rows:
                rows[-1] += ';'
            rows.append(('  ' if rows else '') + first)
        rows += ['  ' + part for part in rest]
    return rows


def _level_rows(line: str) -> list[str]:
    """"level 1 gpt-6-luna at medium · tag": the level in the margin, its stages
    wrapped under the model so status stays 80 columns wide. "investigate ..." is
    the level investigation has to itself."""
    import textwrap
    label, value = (line[:7], line[8:]) if line.startswith("level ") else line.split(" ", 1)
    first, *rest = textwrap.wrap(value, 80 - rem_look.COLUMN, break_on_hyphens=False)
    return [rem_look.row(label, first), *(" " * rem_look.COLUMN + part for part in rest)]
