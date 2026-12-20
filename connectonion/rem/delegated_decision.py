"""Explicit provider decisions are scoped to one owner handoff and one turn."""
import json
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import bots, task_records, work
from .files import RemError, maintenance_lock, read_json, state_path, write_json

_INITIAL = re.compile(r"\nREM Task (t-[0-9A-Z]{26}) · (bots/[a-z0-9]+(?:-[a-z0-9]+)*)$")
_INVALID = "I couldn't save this decision. Please check the task before replying."


def instance_matches(root, bot, instance):
    card = bots.read_bot(root, bot[5:])
    return bool(instance and card and card.get("status", "active") == "active"
                and card.get("delivery_instance") == instance)


def _assignment(root, task, bot):
    if not work._personal(task) or task["status"] != "open" or task.get("draft"):
        return None
    fields = dict(task["history"][0]["keys"])
    if fields.get("target") != bot:
        return None
    hand = next((dict(e["keys"]) for e in reversed(task["history"]) if e["verb"] == "hand"), {})
    if hand.get("bot") != bot:
        return None
    return hand["instance"] if instance_matches(root, bot, hand.get("instance")) else None


def question_instance(task, q):
    for event in reversed(task["history"]):
        if event["verb"] == "ask":
            fields = dict(event["keys"])
            if fields.get("q") == q:
                return fields.get("instance")


def verify_reply(root, session, prompt):
    reference = work.decision_reference(prompt)
    if not reference:
        return True
    task_id, q = reference.split("#")
    task = task_records.read(root, task_id)
    instance = question_instance(task, q)
    return not instance or instance_matches(root, "bots/" + session[4:], instance)


def _validate(payload):
    if not isinstance(payload, dict) or set(payload) != {"question", "options"}:
        return False
    question, options = payload["question"], payload["options"]
    if not isinstance(options, list) or not 2 <= len(options) <= 6:
        return False
    from .tags import privacy_marks
    for value in [question, *options]:
        if (not isinstance(value, str) or not value or value != value.strip()
                or not value.isprintable() or privacy_marks(value)):
            return False
    return (len(question) <= 300 and all(len(o) <= 100 for o in options)
            and len({o.casefold() for o in options}) == len(options))


def _early(root, task_id):
    return state_path(root, f"early-decisions/{task_id}.json")


def _commit(root, task, bot, instance, payload):
    latest = datetime.fromisoformat(task["history"][-1]["at"])
    at = max(datetime.now(timezone.utc), latest + timedelta(seconds=1))
    task_records._ask_locked(root, task, bot, payload["question"], payload["options"],
                             "bot-" + bot[5:], at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                             {"instance": instance})


def commit_early(root, task, bot, receipt):
    """Project a fast reply and its newly appended hand event in one save."""
    path = _early(root, task["id"])
    staged = read_json(path, {})
    if (not staged or not receipt.get("attempt") or staged.get("attempt") != receipt["attempt"]
            or len(task["history"]) != 2 or not _validate(staged.get("payload"))
            or not instance_matches(root, bot, receipt["instance"])):
        return False
    _commit(root, task, bot, receipt["instance"], staged["payload"])
    path.unlink(missing_ok=True)
    return True


@dataclass(frozen=True)
class Decision:
    root: Path
    task_id: str
    session: str
    instance: str
    history: tuple
    attempt: str | None
    marker: str = field(default_factory=lambda: "REM_ASK_" + secrets.token_hex(12))

    def instructions(self):
        return ("For THIS delegated task only, when you need the owner to choose before continuing, "
                "ask through REM To Do. This is a text reply, no tool calls or file access required. "
                "Return exactly one line, with this prefix and a JSON object in the owner's language:\n"
                + self.marker + ' {"question":"Short question?","options":["First choice","Second choice"]}\n'
                "Replace the example with 2 to 6 distinct, concise choices. Never use this for external "
                "actions, permission, email approval, or a choice already answered. Otherwise reply normally.")

    def consume(self, text):
        if not text.startswith(self.marker):
            return text
        try:
            if len(text) > 3000:
                return _INVALID
            payload = json.loads(text[len(self.marker):])
            if not _validate(payload):
                return _INVALID
            bot = "bots/" + self.session[4:]
            # An eager worker can start before the receiver projects its acceptance.
            if len(self.history) == 1:
                work._project_acceptance(self.root, task_records.read(self.root, self.task_id), bot)
            with maintenance_lock(self.root, wait=3):
                task = task_records.read(self.root, self.task_id)
                history = task["history"]
                if self.attempt and len(history) == 1 and self.history == (history[0]["text"],):
                    intent = work._intent(self.root, task)
                    if (intent.get("attempt") != self.attempt or intent.get("instance") != self.instance
                            or intent.get("state") not in ("uncertain", "accepted")
                            or not instance_matches(self.root, bot, self.instance)):
                        return _INVALID
                    path = _early(self.root, self.task_id)
                    if read_json(path, {}).get("attempt") == self.attempt:
                        return _INVALID
                    write_json(path, {"attempt": self.attempt, "payload": payload})
                    return payload["question"]
                if len(self.history) == 1 and history[-1]["verb"] == "hand":
                    if self.attempt != dict(history[-1]["keys"]).get("dispatch"):
                        return _INVALID
                    history = history[:-1]
                if (_assignment(self.root, task, bot) != self.instance
                        or self.history != tuple(e["text"] for e in history)):
                    return _INVALID
                _commit(self.root, task, bot, self.instance, payload)
            return payload["question"]
        except (ValueError, OSError, RemError, RecursionError):
            return _INVALID


def bind(root: Path, session: str, prompt: str) -> Decision | None:
    """Derive the target from the owner turn. Never trust a provider-supplied task ID."""
    bot = "bots/" + session[4:]
    initial = _INITIAL.search(prompt)
    followup = work.followup_reference(prompt)
    answer = work.decision_reference(prompt)
    if initial and initial[2] == bot:
        task_id = initial[1]
    elif followup and followup[1] == bot:
        task_id = followup[0]
    elif answer:
        task_id = answer.split("#")[0]
    else:
        return None
    try:
        task = task_records.read(root, task_id)
        attempt = None
        instance = _assignment(root, task, bot)
        if initial and len(task["history"]) == 1 and work._personal(task):
            intent = work._intent(root, task)
            if (intent.get("state") in ("uncertain", "accepted")
                    and instance_matches(root, bot, intent.get("instance"))):
                instance = intent["instance"]
                attempt = intent.get("attempt")
        if not instance:
            return None
        if initial and (task["history"][-1]["verb"] not in ("create", "hand")
                        or work.handoff_prompt(task) != prompt):
            return None
        if answer:
            last = task["history"][-1]
            fields = dict(last["keys"])
            if (last["verb"] != "answer" or fields.get("q") != answer.split("#")[1]
                    or fields.get("value") != work.display(prompt)):
                return None
        return Decision(root, task_id, session, instance, tuple(e["text"] for e in task["history"]), attempt)
    except (RemError, OSError):
        return None
