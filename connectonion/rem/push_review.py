"""Stage a night's ranked relationship proposals as local Today Tasks."""

from collections import defaultdict
from datetime import date
import hashlib
import json
import re

from . import task_db, task_questions, task_records
from .files import RemError, maintenance_lock

LIMIT = 3
ROLES = {"cofounder": 0, "partner": 0, "client": 1, "acquaintance": 2}
PERSON = re.compile(r"people/(?!\.)[^/\\\s:#]+")
PROJECT = re.compile(r"projects/(?!\.)[^/\\\s:#]+")
MODES = ("auto", "ask", "never")
SOURCE = "policy-push:"
NIGHT = "policy-push-night:"
RELATION = "policy-push-relation:"


def _day(value, field):
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError):
        raise RemError(f"{field}: use a date in YYYY-MM-DD form.") from None
    if value != parsed.isoformat():
        raise RemError(f"{field}: use a date in YYYY-MM-DD form.")
    return parsed


def _label(value):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= 120 and value.isprintable()


def _checked(value):
    if not isinstance(value, list) or len(value) > 1000:
        raise RemError("Supply an array of at most 1,000 relationship proposals.")
    seen = set()
    for row in value:
        _check_row(row)
        if row["person"] in seen:
            raise RemError("Supply only one proposal per person.")
        seen.add(row["person"])
    return value


def _check_row(row):
    fields = {"person", "name", "role", "projects", "interactions", "last_contact", "topics"}
    if not isinstance(row, dict) or row.keys() != fields:
        raise RemError("Each proposal needs person, name, role, projects, interactions, last_contact and topics.")
    if (not isinstance(row["person"], str) or not PERSON.fullmatch(row["person"]) or row["person"].endswith(".md")
            or not _label(row["name"])):
        raise RemError("Use a canonical people/<id> and a display name for each proposal.")
    if not isinstance(row["role"], str) or row["role"] not in ROLES:
        raise RemError("role: choose cofounder, partner, client or acquaintance.")
    if (not isinstance(row["projects"], list) or len(row["projects"]) > 100
            or any(not isinstance(item, str) or not PROJECT.fullmatch(item) for item in row["projects"])):
        raise RemError("projects: list the canonical projects/<id> references.")
    if type(row["interactions"]) is not int or row["interactions"] < 0:
        raise RemError("interactions: provide a nonnegative conversation count.")
    _day(row["last_contact"], "last_contact")
    topics = row["topics"]
    if (not isinstance(topics, dict) or not 0 < len(topics) <= 30
            or any(not _label(topic) or mode not in MODES for topic, mode in topics.items())
            or "auto" not in topics.values()):
        raise RemError("topics: provide up to 30 named auto, ask or never rules, with at least one auto topic.")


def _revision(row):
    material = json.dumps([row["role"], sorted(set(row["projects"]))], ensure_ascii=False)
    return RELATION + hashlib.sha256(material.encode("utf-8")).hexdigest()


def _rank(row):
    return (ROLES[row["role"]], -len(set(row["projects"])), -row["interactions"],
            -date.fromisoformat(row["last_contact"]).toordinal(), row["person"])


def _task(row, night, position, chinese):
    name, role = row["name"], row["role"]
    labels = {"auto": "推送", "ask": "先问你", "never": "不推送"} if chinese else {
        "auto": "Push", "ask": "Ask first", "never": "Never send"}
    details = [labels[mode] + " · " + ", ".join(sorted(topic for topic, choice in row["topics"].items() if choice == mode))
               for mode in MODES if mode in row["topics"].values()]
    names = {"partner": "合伙人", "cofounder": "联合创始人", "client": "客户", "acquaintance": "一般认识的人"}
    title = f"开始给{name}推送？" if chinese else f"Start pushing updates to {name}?"
    context = f"关系：{names[role]}。" if chinese else f"Relationship: {role}."
    note = "这次只把选择记在这条待办里。" if chinese else "This preview records your choice in this task."
    return task_questions.new_task(
        title, "\n".join([context, *details, note]), ("推送", "不推送") if chinese else ("Push", "Don't push"),
        who="night", about=[row["person"] + ".md"],
        source=[SOURCE + row["person"], NIGHT + night, _revision(row), f"today-order:{night}:{position}"],
    )


def stage(root, proposals, *, night, chinese=False):
    """One local choice per person and relationship, up to three per night and three pending."""
    night_id = NIGHT + _day(night, "night").isoformat()
    ordered = sorted(_checked(proposals), key=_rank)
    with maintenance_lock(root, wait=10, operation="policy review-push"):
        by_person = defaultdict(list)
        for task in task_records.listing(root):
            for source in task["source"]:
                if source.startswith(SOURCE):
                    by_person[source].append(task)
        prior = [task for tasks in by_person.values() for task in tasks]
        made = sum(night_id in task["source"] for task in prior)
        pending = sum(_pending(task) for task in prior)
        room = max(0, min(LIMIT - made, LIMIT - pending))
        selected = [row for row in ordered if _eligible(by_person[SOURCE + row["person"]], row, night_id)][:room]
        tasks = [_task(row, night, index, chinese) for index, row in enumerate(selected, made)]
        if tasks and task_db.active(root):
            task_db.save_many(root, tasks)
        else:
            for task in tasks:
                task_records._save(root, task)
    return {"night": night, "created": [task["id"] for task in tasks], "pending": len(tasks) + pending}


def _pending(task):
    return task["status"] == "open" and task["asking"] is not None


def _eligible(tasks, row, night_id):
    if not tasks:
        return True
    if any(_pending(task) for task in tasks):
        return False

    def offered(task):
        return next((source for source in task["source"] if source.startswith(NIGHT)), "")

    last = max(tasks, key=offered)
    return offered(last) < night_id and _revision(row) not in last["source"]
