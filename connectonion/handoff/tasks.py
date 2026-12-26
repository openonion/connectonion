"""One plain task for a personal agent somewhere else (Grok Bot, Muse, Cue), and its report back.

The agent gets the task by whatever its vendor accepts, with a few lines appended: install co if it is
missing, then `co report <code> "<result>"`. The code is a handoff code with no handoff behind it, so the
report comes back over the agent inbox and is matched by task id and secret like any handoff reply
(replies.settle). The record sits with the sent handoffs: `co handoff status <id> --wait` reads it.
"""

import hashlib
import json
import secrets
from datetime import datetime, timezone

from ..address import agent_email
from ..environment import global_config_dir
from ..useful_tools.send_email import _plain_text_as_html
from . import replies, transport

REPORT_SINCE = "1.9.9a11"   # the first release with `co report`; older ones would fail at step 2


def new(text: str) -> dict:
    """An unsent task's record: its id, secret and reply code."""
    task_id, secret = f"ho-{secrets.token_hex(4)}", replies.new_secret()
    address, content_hash = transport.my_address(), hashlib.sha256(text.encode()).hexdigest()[:16]
    # The mailbox half of a code is only for replies by mail; a report always goes to the agent inbox.
    code = replies.make_code({"address": address, "mailbox": agent_email(address), "id": task_id,
                              "hash": content_hash, "secret": secret})
    return {"id": task_id, "task": text, "content_hash": content_hash, "secret": secret, "code": code, "inbox": True}


def message(record: dict) -> str:
    """What the agent reads: the task as written, then how to report back."""
    return (f"{record['task'].strip()}\n\n"
            "When you finish, or if you cannot, report back to me with ConnectOnion:\n"
            f"1. Run `co report --help`. If that fails, run `pip install -U \"connectonion>={REPORT_SINCE}\"` "
            "(Python 3.11+), then `co init --yes --no-host --no-rem`.\n"
            f"2. Run: co report {record['code']} \"what you did, the result, any links\"\n"
            "   Add --file PATH to send a file.\n"
            "This goes only to my own agent. If your platform stops a step, say so in this chat.\n"
            + ("If you cannot run co, reply to everyone on this mail with the result.\n" if record.get("cc") else ""))


def save(record: dict, to: str, via: str, **sent) -> None:
    """Saved before the task leaves, and again with how it went: when a send's answer is lost the task may
    still have arrived, and its report needs this record to match."""
    folder = global_config_dir() / "handoff" / "sent"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{record['id']}.json"
    record.update(to=to, via=via, sent_at=datetime.now(timezone.utc).isoformat(timespec="seconds"), **sent)
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    path.chmod(0o600)


def mail(record: dict, to: str, via: str = "agent", cc: str = "") -> dict:
    """The task mailed to `to`, from this agent's mailbox or the person's own Gmail or Outlook (transport.channel_for).
    `cc` (own mailbox only) is this agent's mailbox, for an agent that may answer everyone on the mail but not run co.
    Returns the send's result: success, from, error."""
    if cc:
        record["cc"] = cc
    text, subject = message(record), f"{replies._short(record['task'])} ({record['id']})"
    # Escaped here: a task that quotes a tag would otherwise go out as HTML and lose its line breaks.
    page = _plain_text_as_html(text)
    channel = transport.channel_for(via)
    save(record, to, channel, subject=subject)
    result = transport._mail_from(channel, to, {"subject": subject, "text": text, "html": page, "cc": cc}, record["id"])
    save(record, to, channel, subject=subject, **{"from": result.get("from")},
         error=None if result.get("success") else str(result.get("error")))
    return result
