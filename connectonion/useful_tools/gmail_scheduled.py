"""
Purpose: Gmail scheduled send (`co gmail send --at`, `co gmail reply --at`), held and sent by this computer (#934, #814)
LLM-Note:
  Dependencies: imports from [environment.global_config_dir, cli/browser_agent/transport.acquire_singleton_lock] | imported by [cli/commands/gmail_commands.py]
  Data flow: schedule(gmail, ...) → gmail.compose_raw(), or schedule_reply(gmail, ...) → gmail._compose_reply() → <id>.json (pending) | send_due(gmail) claims <id>.json → <id>.sending by rename → gmail.send_raw() → <id>.sent.json | cancel() renames <id>.json → <id>.cancelled.json
  State/Effects: ~/.co/gmail-scheduled/ (mode 0700); a pending job holds the whole message, so attachments are read when it is scheduled; a sent or cancelled record keeps who, what and when but drops the message
  Integration: Gmail has no server-side scheduled send, so co holds the message; `python -m connectonion.useful_tools.gmail_scheduled [--env-file PATH]` is the background sender, started by send --at, reply --at and scheduled
  Errors: a job for another account is never sent from this one | a crash while sending leaves <id>.sending and a lost answer <id>.stuck.json, both reported as "may have been sent", never sent twice | offline before the send: waits, uncounted | 5 refusals end in <id>.failed.json
"""

import json
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from ..environment import global_config_dir

MAX_TRIES = 5
# A sender that died mid-send leaves a .sending file. After this long it is
# reported, not retried: Gmail may already have it, and a second copy is worse
# than a question.
STUCK_SECONDS = 600
RETRY_SECONDS = (60, 300, 900, 1800)


def directory() -> Path:
    path = global_config_dir() / "gmail-scheduled"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def _iso(moment: float) -> str:
    return datetime.fromtimestamp(moment, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ts(value: str) -> float:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def _write(path: Path, record: dict) -> None:
    staged = path.with_name(path.name + ".partial")
    with open(staged, "w", encoding="utf-8") as handle:
        json.dump(record, handle)
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(staged, 0o600)
    staged.replace(path)


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def schedule(gmail, to: str, subject: str, body: str, due: str, *, cc=None, bcc=None,
             attachments=None) -> dict:
    """Store the message `send` would send now, to go out at `due` (UTC ISO)."""
    raw = gmail.compose_raw(to, subject, body, cc=cc, bcc=bcc, attachments=attachments)
    return _hold(gmail, due, to=to, subject=subject, raw=raw)


def schedule_reply(gmail, email_id: str, body: str, due: str, **options) -> dict:
    """Store the reply `reply` would send now, to go out in its thread at `due` (UTC ISO)."""
    return _hold(gmail, due, **gmail._compose_reply(email_id, body, **options))


def _hold(gmail, due: str, **message) -> dict:
    job = {"id": uuid.uuid4().hex[:12], "account": gmail.get_account_email(), "due": due,
           "created": _iso(time.time()), "tries": 0, **message}
    _write(directory() / f"{job['id']}.json", job)
    return job


def jobs() -> list:
    """Every job with its state, soonest first. The message itself is left out."""
    found = []
    for path in directory().iterdir():
        name = path.name
        if not (name.endswith(".json") or name.endswith(".sending")):
            continue  # the sender's lock, a half-written .partial
        if name.endswith(".sending"):
            state = "stuck" if time.time() - path.stat().st_mtime > STUCK_SECONDS else "sending"
        else:
            state = name.split(".")[1] if name.count(".") == 2 else "pending"
        record = {k: v for k, v in _read(path).items() if k != "raw"}
        found.append({**record, "state": state})
    return sorted(found, key=lambda job: job["due"])


def pending() -> list:
    return [job for job in jobs() if job["state"] == "pending"]


def cancel(job_id: str) -> dict:
    """Take a job back before it is sent. Raises LookupError or RuntimeError saying why not."""
    folder = directory()
    source = folder / f"{job_id}.json"
    target = folder / f"{job_id}.cancelled.json"
    try:
        # The same rename the sender uses to claim a job, so exactly one wins.
        source.rename(target)
    except FileNotFoundError:
        if any((folder / f"{job_id}.{state}").exists() for state in ("sending", "stuck.json", "sent.json")):
            raise RuntimeError("it is already being sent or was sent") from None
        raise LookupError(f"no scheduled email {job_id}") from None
    record = {k: v for k, v in _read(target).items() if k != "raw"}
    _write(target, {**record, "cancelled": _iso(time.time())})
    return record


def send_due(gmail, now: float = None) -> list:
    """Send every pending job that is due; return what happened to each."""
    from googleapiclient.errors import HttpError

    now = time.time() if now is None else now
    account = None
    results = []
    for job in pending():
        if _ts(job["due"]) > now or _ts(job.get("retry_at", job["due"])) > now:
            continue
        folder = directory()
        claimed = folder / f"{job['id']}.sending"
        try:
            (folder / f"{job['id']}.json").rename(claimed)
        except FileNotFoundError:
            continue  # cancelled, or another sender took it
        record = _read(claimed)
        try:
            account = account or gmail.get_account_email()
        except Exception as error:  # offline or signed out: nothing was sent, so it waits
            results.append({**job, "state": _wait(claimed, record, error, now + RETRY_SECONDS[0])})
            continue
        if record["account"] != account:
            _finish(claimed, record, "failed", error=f"Gmail is now signed in as {account}, "
                                                   f"not {record['account']}, so it was not sent")
            results.append({**job, "state": "failed"})
            continue
        try:
            sent_id = gmail.send_raw(record["raw"], record.get("thread_id"))
        except Exception as error:
            if isinstance(error, HttpError) and error.resp.status < 500:  # refused: keep it and try again
                results.append({**job, "state": _retry(claimed, record, error, now)})
                continue
            # A timeout or a 5xx can come after Gmail took the mail. The next
            # mail waits for the next pass, which first checks Gmail is reachable.
            _finish(claimed, record, "stuck", error=str(error)[:300])
            results.append({**job, "state": "stuck"})
            break
        late = max(0, int(now - _ts(record["due"])))
        _finish(claimed, record, "sent", message_id=sent_id, sent=_iso(now), late_seconds=late)
        results.append({**job, "state": "sent", "late_seconds": late})
    return results


def _finish(claimed: Path, record: dict, state: str, **detail) -> None:
    kept = {k: v for k, v in record.items() if k != "raw"}
    _write(claimed.with_name(f"{record['id']}.{state}.json"), {**kept, **detail})
    claimed.unlink()


def _retry(claimed: Path, record: dict, error: Exception, now: float) -> str:
    tries = record.get("tries", 0) + 1
    if tries >= MAX_TRIES:
        _finish(claimed, record, "failed", error=str(error)[:300], tries=tries)
        return "failed"
    wait = RETRY_SECONDS[min(tries - 1, len(RETRY_SECONDS) - 1)]
    return _wait(claimed, {**record, "tries": tries}, error, now + wait)


def _wait(claimed: Path, record: dict, error: Exception, until: float) -> str:
    _write(claimed.with_name(f"{record['id']}.json"),
           {**record, "error": str(error)[:300], "retry_at": _iso(until)})
    claimed.unlink()
    return "pending"


def lock_path() -> Path:
    return directory() / "sender.lock"


def run_sender(gmail_factory, *, poll: float = 30.0, sleep=time.sleep) -> None:
    """The background sender: send what is due until nothing is left, then exit.

    One sender at a time, held by a kernel lock so a dead one holds nothing.
    """
    from ..cli.browser_agent.transport import acquire_singleton_lock

    handle = acquire_singleton_lock(str(lock_path()))
    if handle is None:
        return
    try:
        while pending():
            send_due(gmail_factory())
            waiting = pending()
            if not waiting:
                break
            soonest = min(max(_ts(job["due"]), _ts(job.get("retry_at", job["due"])))
                          for job in waiting)
            sleep(max(1.0, min(poll, soonest - time.time())))
    finally:
        handle.close()


def sender_running() -> bool:
    from ..cli.browser_agent.transport import acquire_singleton_lock

    handle = acquire_singleton_lock(str(lock_path()))
    if handle is None:
        return True
    handle.close()
    return False


if __name__ == "__main__":  # the background sender that co gmail send --at starts
    import sys

    from ..cli.commands.gmail_commands import run_scheduled_sender

    args = sys.argv[1:]
    run_scheduled_sender(args[1] if args[:1] == ["--env-file"] and len(args) > 1 else None)
