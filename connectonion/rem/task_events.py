"""JSON input for the Task SQLite preview's explicit event writer."""

from datetime import datetime
import json
import re

from . import task_db, task_records
from .files import RemError, maintenance_lock

_TASK = r"^t-[0-9A-Z]{26}$"
_AT = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$"
_QUESTION = r"^q[1-9]\d*$"
_STRING = {"type": "string"}
_NONEMPTY = {"type": "string", "minLength": 1}
_STRINGS = {"type": "array", "items": _STRING}
_Q = {"type": "string", "pattern": _QUESTION}
_FIELDS = {
    "create": ({"title": _NONEMPTY}, {"about": _STRINGS, "source": _STRINGS}),
    "hand": ({"bot": _NONEMPTY}, {"receipt": _STRING}),
    "ask": ({"q": _Q, "text": _NONEMPTY, "options": _STRINGS}, {"from": _STRING}),
    "answer": ({"q": _Q}, {"value": _STRING}),
    "done": ({}, {"draft": _STRING}),
    "ignore": ({}, {}),
    "reopen": ({}, {}),
}
_BASE = {"task": {"type": "string", "pattern": _TASK}, "at": {"type": "string", "pattern": _AT},
         "who": {"type": "string", "pattern": r"^[^\x00-\x1f\x7f-\x9f\u2028\u2029·]+$"}, "verb": {"enum": list(_FIELDS)}}


def schema() -> dict:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object", "required": [*_BASE, "data"], "additionalProperties": False,
        "properties": {**_BASE, "data": {"type": "object"}},
        "allOf": [{"if": {"properties": {"verb": {"const": verb}}},
                   "then": {"properties": {"data": {"type": "object", "required": list(required),
                            "properties": {**required, **optional}, "additionalProperties": False}}}}
                  for verb, (required, optional) in _FIELDS.items()],
    }


def _validate(field, value, rule):
    if "enum" in rule and value not in rule["enum"]:
        raise RemError(f"{field}: choose one of {', '.join(rule['enum'])}.")
    if rule.get("type") == "array":
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise RemError(f"{field}: expected an array of strings.")
    if rule.get("type") == "string":
        if not isinstance(value, str) or len(value) < rule.get("minLength", 0):
            raise RemError(f"{field}: expected a string with at least {rule.get('minLength', 0)} characters.")
        if "pattern" in rule and not re.fullmatch(rule["pattern"], value):
            raise RemError(f"{field}: value does not match the format in `co rem task schema`.")


def _event(value):
    if not isinstance(value, dict) or value.keys() != {*_BASE, "data"}:
        raise RemError("Task event: provide task, at, who, verb and data. See `co rem task schema`.")
    for field, rule in _BASE.items():
        _validate(field, value[field], rule)
    try:
        datetime.strptime(value["at"], "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise RemError("at: expected a valid UTC timestamp, such as 2026-12-07T10:00:00Z.") from None
    required, optional = _FIELDS[value["verb"]]
    data = value["data"]
    if not isinstance(data, dict) or data.keys() - {*required, *optional} or required.keys() - data.keys():
        raise RemError(f"data: fields do not match the {value['verb']} event in `co rem task schema`.")
    rules = {**required, **optional}
    for field in data:
        _validate(f"data.{field}", data[field], rules[field])
    data = {field: data[field] for field in rules if field in data}
    if value["verb"] == "ask":
        data["options"] = json.dumps(data["options"], ensure_ascii=False)
    return task_records._history_line(value["at"], value["who"], value["verb"], data)


def _check_order(task, line):
    history, verb = task["history"], line["verb"]
    if not history and verb != "create":
        raise RemError(f"{task['id']} needs a create event first.")
    if history and verb == "create":
        raise RemError(f"{task['id']} already has a create event.")
    if history and task_records._order(line) < task_records._order(history[-1]):
        raise RemError("at: the event is older than this Task's latest event.")
    if verb in ("ask", "answer"):
        key = dict(line["keys"])["q"]
        prior = [event["verb"] for event in history if dict(event["keys"]).get("q") == key]
        if verb == "ask" and prior:
            raise RemError("data.q: this question number is already in use.")
        if verb == "answer" and prior != ["ask"]:
            raise RemError("data.q: no unanswered question with that number.")


def put(root, value):
    line = _event(value)
    if not task_db.active(root):
        raise RemError("Enable Task SQLite storage with `co rem task migrate --sqlite --write` first.")
    task_id = value["task"]
    with maintenance_lock(root):
        task = task_db.find(root, task_id) or {"id": task_id, "history": [], "context": []}
        if line["text"] not in {event["text"] for event in task["history"]}:
            _check_order(task, line)
            task["history"].append(line)
            task_db.save_many(root, [task])
    return task_records.read(root, task_id)
