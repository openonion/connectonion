"""Run the existing night now; only its limit identity advances, never time."""

import re
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from .schedule import publish_after_round
from .files import RemError, maintenance_lock, read_json, state_path, write_json

_NIGHT = ContextVar('rem_catchup_night', default=None)


def number(root):
    saved = _NIGHT.get()
    return saved[1] if saved and saved[0] == Path(root).resolve() else None


def identity(root):
    night = number(root)
    return {'catchup_night': night} if night is not None else {}


def key(root, day):
    night = number(root)
    return f'catchup:{night}' if night is not None else str(day)


def marker(root, name, *, night=None):
    night = number(root) if night is None else night
    return state_path(root, f'catchup/{night}/{name}' if night is not None else name)


@contextmanager
def scope(root, night):
    token = _NIGHT.set((Path(root).resolve(), night)) if night is not None else None
    try:
        yield
    finally:
        if token is not None:
            _NIGHT.reset(token)


@contextmanager
def resume(root, *, scheduled=False):
    cursor = read_json(state_path(root, 'round.json'), {})
    night = number(root)
    if night is None and not cursor.get('done') and (not scheduled or cursor.get('pending')):
        night = cursor.get('catchup_night')
    with scope(root, night):
        yield


def limit_runs(root, logs, zone):
    """Limit accounting is separate from real-date usage reports and weekly quotas."""
    from . import service
    night = number(root)
    if night is not None:
        return [row for row in logs if row.get('catchup_night') == night]
    return [row for row in service.runs_today(logs, zone)[1] if 'catchup_night' not in row]


def _begin(root):
    with maintenance_lock(root):
        # A task an earlier stopped run left pending is resumed by this night's exec
        # round (retried with its refusal, then parked), not refused here: on
        # 2026-11-16 it made every later catchup exit until a command was run by hand.
        path = state_path(root, 'catchup.json')
        night = read_json(path, {}).get('nights', 0) + 1
        write_json(path, {'nights': night})
        return night


def _mail(root, batch):
    from . import service
    sources = service.subscriptions(root)
    return sum(count for name, count in batch.get('items_by_source', {}).items()
               if sources.get(name, {}).get('kind', name) in service.MAIL_KINDS)


def _counts(root, night):
    from . import service
    from .native_round import hold_in_words, translations_waiting, waiting_shares
    cursor = read_json(state_path(root, 'round.json'), {})
    if cursor.get('catchup_night') != night:
        cursor = {}
    logs = service.run_logs(root)
    runs = [row for row in logs if row.get('catchup_night') == night]
    # An interrupted audit can finish in a later night. Keep its charge on the original run.
    summaries = {r['wechat_summary'] for r in logs if r.get('wechat_summary')
                 and r.get('wechat_summary_night', r.get('catchup_night')) == night}
    changed = set(cursor.get('changed', [])) | summaries
    changed.update(record for row in runs for record in row.get('changed', [])
                   if record != row.get('wechat_summary') or record in summaries)
    sessions = cursor.get('sessions', {})
    imported = sessions.get('imported', 0) + sessions.get('updated', 0)
    changed.update(sessions.get('changed', []))
    return {'mail': _mail(root, cursor.get('batch', {}).get('record', {})),
            **({'wechat_reviews': reviews} if (reviews := service.wechat_reviews(runs)) else {}),
            'wechat_summaries': sorted(summaries),
            'review_waiting': any(row.get('pending_review') and row.get('outcome') == 'pending' for row in runs),
            'sessions': imported, 'written': len(changed),
            'decisions': sum(record.startswith('decisions/') for record in changed),
            'translated': cursor.get('translated', 0),
            # Cheap stages are finished in a night: what the round's bound left is said, not hidden.
            'translation_limit_reached': 'translations_waiting' in cursor,
            'translations_waiting': (cursor['translations_waiting'] if 'translations_waiting' in cursor
                                     else translations_waiting(root)),
            'tagged': cursor.get('tagged', 0), 'tags_waiting': cursor.get('tags_waiting', 0),
            'summarised': sum(row.get('phase') == 'sessions-summary' and row.get('outcome') == 'completed'
                              for row in runs),
            'drafts': len({row['draft'] for row in runs if row.get('phase') == 'reply-draft'
                           and row.get('draft') and row.get('outcome') == 'completed'}),
            'changed': sorted(changed), 'parked': _parked(root, night, runs=logs),
            # A used share is work that waits, said in the night's line; it is not a stop reason.
            'shares': waiting_shares(root, night=f'catchup:{night}'),
            # So is a spent weekly investigation budget: the night's other stages ran.
            'investigation_hold': hold_in_words(root, night=f'catchup:{night}')}


def _parked(root, night, *, runs):
    """What this night set aside: tasks parked after their retries, then pages whose preparation hung.

    `cause` is what the night's line prints (`refusals.short_cause`); `why` stays whole for
    `--json`. A candidate is named only while its file is there: a parked task keeps
    candidate.md and its reviews, and any other file it wrote goes with the material."""
    from .refusals import refused_pages, short_cause
    found = [(row.get('record'), row.get('reason', ''), row.get('cause'), row.get('candidate'))
             for row in sorted(runs, key=lambda row: row.get('finished_at') or '')
             if row.get('outcome') == 'parked' and row.get('parked_night') == night]
    held = refused_pages(root)
    listed = {record for record, *_ in found}
    found += [(record, entry['parked'], None, entry.get('candidate')) for record, entry in held.items()
              if entry.get('parked_night') == night and record not in listed]
    return [{'record': record, 'why': why.removeprefix('parked: '),
             'cause': cause or short_cause(why.removeprefix('parked: ')),
             'candidate': candidate if candidate and Path(candidate).is_file() else None,
             **_wechat_recovery(root, record, held.get(record, {}))}
            for record, why, cause, candidate in found]


def _wechat_recovery(root, record, held):
    from .files import Notebook
    from .runner import _wechat_supplement
    items = held.get("material") or []
    if not items or not record or not record.startswith("people/"):
        return {}
    book = Notebook(root)
    if book.exists(record) and _wechat_supplement("maintain", record, book.read(record), items):
        return {"recovery": ["catchup", "--retry-wechat", record]}
    return {}


def _stop(result, row, index):
    reason = result.get('reason', '')
    failed = result.get('outcome') != 'done'
    if not failed and reason in ('round done', 'daily cap reached'):
        reason = ''
    else:
        reason = reason or result.get('outcome', 'round stopped')
    if not (row['written'] or row['translated'] or row['drafts'] or row.get('tagged') or row.get('wechat')
            or row.get('review_waiting')):
        reason = f'night {index} produced nothing' + (f'; {reason}' if reason else '')
    return reason, failed


def _depth_counts(root, result, before):
    rounds = result.get('rounds')
    if rounds is None:  # A stopped slot may already have saved complete page rounds.
        history = read_json(state_path(root, 'depth.json'), {})
        rounds = [{'record': record, **row} for record, saved in history.items()
                  for row in saved[len(before.get(record, [])):]]
    # A page whose enrich was refused or failed was not deepened: it is counted apart, with a
    # short cause. 2026-11-16: it counted as deepened and the line carried the raw refusal.
    missed = [row for row in rounds if _stage_failed(row['enrich'])]
    kept = [row for row in rounds if row not in missed]
    problems = [f"{row['record']}: enrich {row['enrich']}, muse {_in_brief(row, 'muse')}" for row in kept
                if any(row[name] != 'completed' for name in ('enrich', 'muse'))]
    reason = '; '.join(part for part in [result['stopped'], *problems] if part)
    return {'deepened': len(kept), 'deepen_reason': reason or ('no qualifying pages' if not rounds else ''),
            'not_deepened': len(missed),
            'not_deepened_reason': '; '.join(dict.fromkeys('enrich ' + _in_brief(row, 'enrich') for row in missed))}


def _stage_failed(outcome):
    return outcome == 'refused' or outcome.startswith('failed')


def _in_brief(row, name):
    """`refused: <cause>` or `failed: <cause>`; a round saved before causes were kept gives its first clause."""
    outcome = row[name]
    if not _stage_failed(outcome):
        return outcome
    cause = row.get(f'{name}_cause') or re.split(r':\s|;\s', outcome.removeprefix('failed: '), maxsplit=1)[0][:100]
    return outcome.partition(':')[0] + (f': {cause}' if cause and cause != outcome else '')


def _round(root, schedule, stage, say):
    """One exec round. An error that stops the round is the night's stop reason, not a bare error.

    2026-11-16: "Task does not exist or is not pending" ended catchup after the
    night's line with `Error:` and no totals, and the line said "exec interrupted".
    Ctrl-C still leaves through `_night`'s finally, with its own report."""
    try:
        return schedule.exec_round(root, scheduled=False, stage=stage, say=say)
    except RemError as error:
        return {'outcome': 'failed', 'reason': str(error)}


def _wechat_ids(root):
    """Saved IDs survive source rotation and exclude failed or replayed batches."""
    saved = read_json(state_path(root, 'progress.json'), {})
    return {source for source in saved.get('rem_seen_source_ids', []) if source.startswith('wechat:')}


def _night(root, night, rows, progress, stage, say, seen):
    from . import schedule
    before = read_json(state_path(root, 'depth.json'), {})
    deepening = {'rounds': [], 'stopped': 'exec interrupted'}
    calendar = None
    with scope(root, night):
        try:
            result = _round(root, schedule, stage, say)
            calendar = result.get('calendar')
            deepening = result.get('depth', {'rounds': [], 'stopped': f'exec stopped: {result.get("reason") or result["outcome"]}'})
        finally:  # Include saved slot work even if exec's deepen slot was interrupted.
            rows.append(_row(root, night, deepening, calendar, before, seen))
            progress(len(rows), rows[-1])
    return _stop(result, rows[-1], len(rows))


def _row(root, night, deepening, calendar, before, seen):
    """The night's line from what is saved, so a night cut short still reports the work it did."""
    cursor = read_json(state_path(root, 'round.json'), {})
    if cursor.get('catchup_night') == night:
        deepening = cursor.get('depth', deepening)
        calendar = cursor.get('calendar', calendar)
    from . import fetch_stalls
    row = {**_counts(root, night), **_depth_counts(root, deepening, before)}
    row['wechat'] = len(_wechat_ids(root) - seen)
    # The deadline watcher reports from another thread, outside the caller's scope.
    with scope(root, night):
        row['mailboxes_deferred'] = fetch_stalls.stopped(root)
    if calendar is not None:
        row['calendar'] = calendar
        if 'day_plan' in calendar:
            row['day_plan'] = calendar['day_plan']
    return row


def _ended(root, night, rows, progress, why, seen):
    """The run's result when a deadline has to end the process under this night.

    2026-11-16: a preparation past its deadline ended catchup with exit 75 and
    neither the night's line nor the totals. Nothing after the exit runs (no
    `finally`), so the line and the result are made here, from the watcher's
    thread, before it."""
    row = _row(root, night, {'rounds': [], 'stopped': f'exec stopped: {why}'}, None, {}, seen)
    rows.append(row)
    progress(len(rows), row)
    reason, _ = _stop({'outcome': 'stopped', 'reason': why}, row, len(rows))
    return _result(root, rows, reason, True, None)


MODEL_STAGES = ['Investigate', 'Deepen', 'Abstract', 'Translate', 'Tag']


def _held(root, reason, meter):
    """The steps of a night that call no model, once, while a limit holds the rest.

    2026-11-16: at the 99% floor catchup printed "Done: 0 nights", exited 0 and read
    nothing, while the schedule on the same notebook kept reading mail.
    """
    from datetime import datetime
    from . import native, schedule
    found = native.collect_while_held(root, reason)
    calendar = schedule.calendar_round(root)
    changed = found.get('changed', [])
    resets = meter.get('resets_at')
    # sessions is None when only the mailboxes were read into a round already open.
    return {'note': found['note'], 'mail': _mail(root, found.get('batch', {})), 'sessions': found.get('sessions'),
            'written': len(changed), 'changed': changed, 'calendar': calendar, 'day_plan': calendar['day_plan'],
            'waiting': MODEL_STAGES,
            'resumes_at': datetime.fromtimestamp(resets).astimezone().isoformat() if resets else None}


@publish_after_round
def run(root, *, nights=1, progress=lambda number, row: None, stage=None, say=None, cut_short=lambda value: None):
    """One exec round including its deepen slot per productive, completed night.

    `cut_short` prints the result when a deadline ends the process mid-night."""
    from .codex_exec import BUSY, NotebookBusy, round_lock
    from .round_voice import voice
    if nights < 1:
        raise RemError('Use at least one night: co rem catchup --nights 1')
    try:
        with round_lock(root), voice(say) as say:
            return _nights(Path(root).resolve(), nights, progress, stage, say, cut_short)
    except NotebookBusy:
        return {'outcome': 'busy', 'reason': BUSY + ' No night was counted.', 'failed': True, 'held': None}


def _nights(root, nights, progress, stage, say, cut_short):
    from . import native, quota
    from .config import read_config
    rows, reason, failed, held = [], '', False, None
    for _ in range(nights):
        config = read_config(root)
        meter = quota.meter(root, config)
        # Only the floor holds a whole night. A spent investigation budget holds
        # investigation, inside the round; the night still runs its other stages.
        reason = quota.floor_block(meter, config['limits'])
        quota.record_pause(root, meter, config['limits'])
        if reason:
            # A night that ran has read the sources and the calendar already.
            held = None if rows else _held(root, reason, meter)
            break
        seen = _wechat_ids(root)
        night = _begin(root)
        with native.last_words(lambda why: cut_short(_ended(root, night, rows, progress, why, seen))):
            reason, failed = _night(root, night, rows, progress, stage, say, seen)
        if reason:
            break
    return _result(root, rows, reason, failed, held)


def _result(root, rows, reason, failed, held):
    totals = {name: sum(row[name] for row in rows) for name in
              ('mail', 'sessions', 'written', 'decisions', 'translated', 'summarised', 'drafts', 'deepened',
               'not_deepened')}
    causes = (cause for row in rows for cause in re.split(r'; (?=enrich )', row['not_deepened_reason']) if cause)
    totals['wechat'] = sum(row.get('wechat', 0) for row in rows)
    totals['wechat_summaries'] = sorted({p for row in rows for p in row.get('wechat_summaries', [])})
    totals['tagged'] = sum(row.get('tagged', 0) for row in rows)
    return {'nights': rows, 'reason': reason, 'failed': failed, 'held': held,
            'parked': [page for row in rows for page in row['parked']], 'candidates': str(state_path(root, 'tasks')),
            'deepen_reason': '' if totals['deepened'] else
                '; '.join(dict.fromkeys(row['deepen_reason'] for row in rows if row['deepen_reason']))
                or (f'not started: {reason}' if not rows else ''),
            'not_deepened_reason': '; '.join(dict.fromkeys(causes)),
            **totals}


def _wechat_retry_items(root, record):
    from . import chat, service
    from .files import Notebook
    from .refusals import refused_pages

    if not state_path(root, "consent.json").is_file():
        raise RemError("Source access is not authorized. Run co rem start.")
    held = refused_pages(root).get(record, {})
    wanted = {m["source"] for m in held.get("material", [])
              if chat.WECHAT_CITATION.fullmatch(m.get("source", ""))}
    if not wanted or not record.startswith("people/") or not Notebook(root).exists(record):
        raise RemError("No retained WeChat messages for this person page. Check co rem status.")
    pending = read_json(state_path(root, "round.json"), {}).get("pending")
    if pending and read_json(state_path(root, f"tasks/{pending}/task.json"), {}).get("record") == record:
        raise RemError("This page already has a pending task. Resume it with `co rem exec`.")
    from datetime import datetime, timezone
    source = service.subscriptions(root).get("wechat", {})
    rows = chat.wechat_window(source, datetime.min.replace(tzinfo=timezone.utc))
    items = [m for m in rows if m["source"] in wanted]
    if len(items) != len(wanted) or {m["source"] for m in items} != wanted:
        raise RemError("Cannot reopen all held WeChat originals. The retry remains pending.")
    from .leads import _own_ids, direct_wechat_ids
    page = Notebook(root).read(record)
    if _own_ids(page, handles_only=True):
        own = direct_wechat_ids(record, page, items)
        if not own:
            raise RemError("No held WeChat conversation matches this page's Handles. The retry remains pending.")
        return [item for item in items if item["source"] in own]
    return items


def _new_wechat_citations(before, after, wanted):
    from .page_review import _cited_sources
    from .project_claim_review import _changed_candidate
    new = _changed_candidate(after, before)
    return set(_cited_sources(new).values()) & wanted


def _retry_budget(remaining, log, path):
    # The maintenance lock excludes other reservations for the duration of this retry.
    def charge():
        if log["runner_attempts"] >= remaining:
            raise RemError("WeChat retry reached the daily limit. Messages remain pending.")
        log["runner_attempts"] += 1
        write_json(path, log)
    return charge


@publish_after_round
def retry_wechat(root, record):
    """Retry one retained page without replacing the nightly cursor or re-reading other sources."""
    from . import daily, native, service
    from .codex_exec import round_lock
    from .config import read_config
    from .files import Notebook, WRITE_WAIT_SECONDS
    from .runner import WECHAT_RETRY, WeChatRetry
    from .refusals import forget_refusal

    with round_lock(root), maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        config = read_config(root)
        items = _wechat_retry_items(root, record)
        reason, meter = native._stop(root, config)
        if reason:
            raise RemError(reason)
        sources = {item["source"] for item in items}
        before = Notebook(root).read(record)
        remaining = service.daily_cap(root)["remaining"]
        log, path = daily._reserve(root, "maintain", 0, meter)
        log.update(items=len(items), sources=["wechat"], stage="maintain")
        token = WECHAT_RETRY.set(WeChatRetry(sources, _retry_budget(remaining, log, path)))
        try:
            result = service._maintain_pages(root, items, config, "wechat", [record])
            log.update(usage=result["usage"], changed=result["changed"])
            if result["refused"]:
                raise RemError(result["refusals"][0]["errors"][0])
            cited = _new_wechat_citations(before, Notebook(root).read(record), sources)
            if not cited:
                raise RemError("No retained message cited. The retry remains pending.")
            forget_refusal(root, record, [*sources, "wechat"])
            log.update(outcome="completed")
        except (RemError, OSError, KeyboardInterrupt) as error:
            log.update(outcome="failed", reason=str(error) or "Interrupted")
            raise
        finally:
            WECHAT_RETRY.reset(token)
            log.update(finished_at=service.now().isoformat())
            write_json(path, log)
        return {"outcome": "completed", "changed": result["changed"], "messages": len(items), "cited": len(cited)}
