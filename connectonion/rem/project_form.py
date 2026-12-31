"""The form an agent fills in for `co project update`: its schema, the check, and the help made from it.

project_update.schema.json is the one place that says what a field is and why it matters. The check quotes it when a
value does not fit, and `co project update --help` prints it, so the help and the check cannot differ.
"""

import json
import math
import re
import textwrap
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from .files import RemError

SOURCE = Path(__file__).with_name("project_update.schema.json")
SEE = "See `co project update --help`."
TYPES = {"object": dict, "array": list, "string": str, "null": type(None), "number": (int, float)}


@lru_cache(maxsize=1)
def schema() -> dict:
    return json.loads(SOURCE.read_text(encoding="utf-8"))


# ----------------------------------------------------------------- the check

def _is(value, name: str) -> bool:
    if isinstance(value, bool):
        return False
    return isinstance(value, TYPES[name]) and not (isinstance(value, float) and not math.isfinite(value))


def _day(value: str) -> bool:
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


FORMATS = {"date": _day, "uri": lambda value: bool(re.match(r"[A-Za-z][A-Za-z0-9+.-]*:\S", value))
           and bool(urlsplit(value).netloc or urlsplit(value).path)}


def _fits(value, rule: dict) -> bool:
    return next(_problems(value, rule, ""), None) is None


def _simple(value, rule: dict) -> bool:
    """Everything that is about this value alone, not about what is inside it."""
    types = rule.get("type")
    if types and not any(_is(value, name) for name in ([types] if isinstance(types, str) else types)):
        return False
    if "enum" in rule and value not in rule["enum"] or "const" in rule and value != rule["const"]:
        return False
    if isinstance(value, str):
        pattern = rule.get("pattern", "")
        found = re.fullmatch(pattern, value) if pattern.endswith("$") else re.match(pattern, value)
        return bool(found) and len(value) >= rule.get("minLength", 0) and FORMATS.get(rule.get("format"), bool)(value or " ")
    if isinstance(value, list):
        return len(value) >= rule.get("minItems", 0)
    return not isinstance(value, dict) or len(value) >= rule.get("minProperties", 0)


def _problems(value, rule: dict, path: str, about: str = ""):
    """What does not fit, each with the field's own words from the schema."""
    if rule is False:
        yield f"{path}: leave this out here."
        return
    about = rule.get("description", about)
    if "$ref" in rule:
        rule = {**schema()["$defs"][rule["$ref"].rpartition("/")[2]], **rule}
    if not _simple(value, rule):
        choices = f" One of: {', '.join(rule['enum'])}." if "enum" in rule else ""
        yield f"{path or 'The update'}: {json.dumps(value, ensure_ascii=False)[:80]} does not fit.{choices} {about}".rstrip()
        return
    branches = rule.get("anyOf", [])
    if branches and not any(_fits(value, branch) for branch in branches):
        yield from _best(value, branches, path, about)
        return
    if isinstance(value, list):
        for index, item in enumerate(value):
            yield from _problems(item, rule.get("items", {}), f"{path}[{index}]", about)
        if "contains" in rule:
            count = sum(_fits(item, rule["contains"]) for item in value)
            if not rule.get("minContains", 1) <= count <= rule.get("maxContains", count):
                yield f"{path}: {about}"
    elif isinstance(value, dict):
        yield from _inside(value, rule, path)


def _best(value, branches: list, path: str, about: str):
    """A list that has one wrong item is told about the item, not that it is no list."""
    for branch in branches:
        if isinstance(value, list) and _simple(value, branch):
            yield from _problems(value, branch, path, about)
            return
    needs = [" and ".join(branch["required"]) for branch in branches if "required" in branch]
    shown = json.dumps(value, ensure_ascii=False)[:80]
    yield f"{path}: send {', or '.join(needs)}." if needs else f"{path}: {shown} does not fit. {about}".rstrip()


def _inside(value: dict, rule: dict, path: str):
    fields, dot = rule.get("properties", {}), path + "." if path else ""
    for name in rule.get("required", []):
        if name not in value:
            yield f"{dot}{name}: missing. {fields.get(name, {}).get('description', '')}".rstrip()
    for name, item in value.items():
        if name in fields:
            yield from _problems(item, fields[name], dot + name)
        elif rule.get("additionalProperties") is False:
            yield f"{dot}{name}: there is no such field. The fields here are {', '.join(fields)}."
    if "if" in rule:
        branch = rule["then" if _fits(value, rule["if"]) else "else"]
        yield from _problems(value, {**branch, "properties": {**fields, **branch.get("properties", {})}}, path)


def check(update) -> dict:
    """The update as sent, or a RemError that names each thing to change."""
    found = list(dict.fromkeys(_problems(update, schema(), "")))
    if not found:
        try:
            datetime.strptime(update["at"], "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            found = [f"at: {update['at']} is not a real time."]
    if found:
        more = [f"And {len(found) - 5} more."] if len(found) > 5 else []
        raise RemError("\n".join(["Nothing was saved. " + SEE, *found[:5], *more]))
    return update


# ----------------------------------------------------------------- the help

def _rows(fields: dict, required=()) -> list[str]:
    width = max(map(len, fields)) + 2
    lines = []
    for name, rule in fields.items():
        words = [rule.get("description", ""), "Required." if name in required else "",
                 f"One of: {', '.join(rule['enum'])}." if "enum" in rule else ""]
        text = " ".join(filter(None, words)) or {"number": "A number."}.get(rule.get("type"), "Text.")
        lines += textwrap.wrap(text, 98, initial_indent=name.ljust(width), subsequent_indent=" " * width,
                               break_on_hyphens=False, break_long_words=False)
    return lines


def _example(value: dict) -> list[str]:
    """One field to a line, so an agent can copy the shape."""
    body = [f"  {json.dumps(key)}: {json.dumps(item, ensure_ascii=False)}" for key, item in value.items()]
    return ["{", *",\n".join(body).split("\n"), "}"]


def page() -> str:
    """`co project update --help`."""
    fields = schema()["properties"]
    lists = ("tasks", "readings", "decisions", "principles")
    task, project = fields["tasks"]["items"], schema()["examples"][0]
    out = ["Usage: co project update < update.json", "",
           "Record progress, start a project or finish one, with one JSON update on stdin. Writes to REM's notebook.db.",
           "It answers with where the project stands and what needs attention, with a next step for each.", "",
           "Read `co project show NAME` first. If your update conflicts with what is there, merge the two before you send it.",
           "Send only what changed. members, resources and targets are the exception: send the whole list, it replaces the old one.",
           "One update per source. Sending the same update twice changes nothing.", "",
           "THE UPDATE", *_rows({name: rule for name, rule in fields.items() if name != "set"}, schema()["required"]), "",
           'A PROJECT, in "set"', *_rows(fields["set"]["properties"]), "",
           "The first update for a new name starts the project. It needs a name and a goal. A good one:",
           *_example(project), "",
           'A TASK, in "tasks"', *_rows(task["properties"]), "",
           "An idea needs only a title. For any other new task, fill in owner, due, about, source and context.",
           'Looked and found nothing? Send "unknown", for a task or a project. Never guess. A good one:',
           json.dumps(task["examples"][0], ensure_ascii=False), ""]
    for name in lists[1:]:
        rule = fields[name]["items"]
        out += [f'ONE OF "{name}"', *_rows(rule["properties"], rule.get("required", ())), ""]
    out += ["Options:", "  --schema  Print the JSON Schema this page is made from", "  --help    Show this page", "",
            "Example: co project update < update.json  |  co project update --schema", "Back: co project --help"]
    return "\n".join(out)
