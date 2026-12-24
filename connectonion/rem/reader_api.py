"""Read-only v1 JSON projections shared by the loopback Host and OIP.

The transport chooses the generation. An OIP request has no switch to the local
reader. All lookups stay inside one already-published data file.
"""

import base64
import gzip
import hashlib
import json
from collections import Counter
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import reader
from .files import RemError
from .reader_model import _source_ids


class APIError(RemError):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code = status, code


class Empty(BaseModel):
    model_config = ConfigDict(extra="forbid")


class View(Empty):
    generation: str = Field(default="", max_length=64, description="Pin follow-up reads to a returned generation.")


class Inbox(View):
    known: str = Field(default="", max_length=64)


class ListView(View):
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0, le=10_000_000)
    query: str = Field(default="", max_length=512)
    tag: str = Field(default="", max_length=128)


class Records(ListView):
    category: str = Field(default="", max_length=64)


class Search(Records):
    query: str = Field(min_length=1, max_length=512, pattern=r"\S")


class Page(View):
    record: str = Field(min_length=1, max_length=1024)


class Source(Page):
    id: str = Field(min_length=1, max_length=512)


class History(Empty):
    before: str = Field(default="", max_length=64, description="Page back: answers before this time.")
    limit: int = Field(default=50, ge=1, le=200)


# Each name has one schema for query parameters and signed params.
VIEWS = {
    "capabilities": Empty,
    "shell": View,
    "inbox": Inbox,
    "lookup": Search,
    **dict.fromkeys(("queue", "directory", "bot_list", "project_list", "brief", "questions"), View),
    "details": View,
    "today": View,
    "memory": View,
    "records": Records,
    "search": Search,
    "people": ListView,
    "projects": ListView,
    "bots": ListView,
    "page": Page,
    "source": Source,
    "changes": View,
    "settings": View,
    "graph": View,
    "agenda": View,
    # Live, not pinned to a generation: an answer leaves To Do in the same request (#3765).
    "todo": Empty,
    "reply_previews": Empty,
    "history": History,
}
FIELDS = {
    "today": (
        "today_queue",
        "thread_counts",
        "public_thread_counts",
        "connections",
        "task_questions",
        "approval_pending",
        "day_plan",
        "threads",
        "drafts",
    ),
    "settings": ("owner_language", "language", "your_languages", "timezone", "connections", "services"),
    "graph": ("graph",),
    "agenda": ("calendar", "todos"),
    "changes": ("week_additions", "policy_changes", "night_outcomes", "logs"),
}


@lru_cache(maxsize=2)
def _load(path: Path, mtime_ns: int, inode: int) -> dict:
    # Published filenames are immutable. Keep only the latest local/remote pair hot.
    data = json.loads(reader._read(path) or "null")
    if not isinstance(data, dict) or not isinstance(data.get("records"), list) or "as_of" not in data:
        raise ValueError("Invalid reader generation")
    return data


def _snapshot(root: Path, remote: bool, expected: str, *, inbox: bool = False) -> tuple[dict, str, bool]:
    build, name = ("remote", "remote-data.json") if remote else ("full", "data.json")
    manifest = reader._manifest(root)
    version = reader.reader_version(root)
    file = manifest["files"].get(name)
    row = manifest["rows"].get(build, {})
    now = reader._now()
    behind = not file or reader._behind(row, version, now, build)
    pending = behind or reader._unchecked(row, now)
    if pending:
        # A read needs only this projection. Polls must not invalidate owner edits.
        reader._spawn_refresh(root, [build])
    if behind:
        # Stay on the selected local or remote publication. Never mix scopes.
        if not (file and (inbox or expected) and 0 <= now - row.get("built_at", 0) < 900):
            raise APIError(503, "preparing", "REM is preparing the reader. Try again shortly.")
    generation = hashlib.sha256(file.encode()).hexdigest()[:24]
    if expected and generation != expected:
        raise APIError(409, "stale", "Refresh the reader before loading this item.")
    path = reader._cache_dir() / file
    try:
        stat = path.lstat()
        return _load(path, stat.st_mtime_ns, stat.st_ino), generation, pending
    except (OSError, ValueError):
        reader._replace(reader._cached(root, "invalid-" + build), file)
        reader._spawn_refresh(root, [build])
    raise APIError(503, "preparing", "REM is preparing the reader. Try again shortly.")


def _page(full: dict, params: Page) -> dict:
    record = next((r for r in full["records"] if r["path"] == params.record), None)
    if not record:
        raise APIError(404, "missing", "Page unavailable.")
    contexts = full.get("source_context", {})
    cited = {k: contexts[k] for k in _source_ids([record]) if k in contexts}
    if isinstance(params, Source):
        if params.id not in cited:
            raise APIError(404, "missing", "Cited source unavailable.")
        return {"id": params.id, "context": cited[params.id]}
    return {"record": record, "source_context": cited}


def _listing(full: dict, name: str, params: ListView) -> dict:
    category = params.category if isinstance(params, Records) else name
    query = params.query.strip().casefold()
    items = []
    for row in full["records"]:
        if category and row["category"] != category:
            continue
        if params.tag and params.tag not in row.get("tags", []):
            continue
        if query and query not in row["title"].casefold() and query not in row["text"].casefold():
            continue
        items.append(row)
    rows = items[params.offset : params.offset + params.limit]
    result = {
        "items": [{k: v for k, v in row.items() if k not in reader.DEFERRED} for row in rows],
        "total": len(items),
    }
    if name == "bots":
        result["active_bots"] = full.get("active_bots", [])
    if name == "projects":
        result["inferred_projects"] = full.get("inferred_projects", [])
    return result


def _pick(data: dict, fields: str) -> dict:
    return {k: data[k] for k in fields.split() if k in data}


def _stub(row: dict) -> dict:
    fields = ("path category title updated written last_activity service agent bot needs_review "
              "catalog_parent private_project private privacy_tags masked_number written_in speaks tags "
              "session_title_hidden")
    return dict(_pick(row, fields), text="", translations={}, body_deferred=True)


def _inbox(full: dict) -> dict:
    rows = full.get("today_queue", [])
    active = [r for r in rows if r["bucket"] == "mine" and not r.get("closed")][:24]
    paths = {r["record"] for r in active}
    # The profile avatar is visible before the directory has been requested.
    if not full.get("shared") and full.get("owner"):
        paths.add(full["owner"])
    data = _pick(full, "language timezone your_languages owner_language languages_from shared cover_sets "
                 "categories counts totals owner thread_counts public_thread_counts public_threads_only "
                 "connections ignored_senders task_questions release version")
    return dict(data, mobile_inbox=True, page_query=True, today_queue=active, queue_more=len(rows) > len(active),
                records=[_stub(r) for r in full["records"] if r["path"] in paths],
                source_context={}, drafts=[], threads=[], logs=[], active_bots=[], tags=[],
                status=_pick(full.get("status") or {}, "night_outcome"))


def _section(full: dict, name: str, params: View) -> dict:
    if name == "inbox":
        data = _inbox(full)
        # A fresh install has no saved calendar. Avoid a second relay round trip
        # without putting large schedules on the critical path for every poll.
        if not params.known and not full.get("shared") and isinstance(full.get("calendar"), dict):
            agenda = _project(full, "agenda", View())
            if len(json.dumps(agenda, ensure_ascii=False, separators=(",", ":")).encode()) <= 12 * 1024:
                data["initial_agenda"] = agenda
        return data
    if name == "lookup":
        needle = params.query.casefold()
        matches = {}
        for row in full["records"]:
            lines = []
            for line in row["text"].splitlines():
                if needle in line.casefold():
                    lines.append(line[:2048])
                    if len(lines) == 3:
                        break
            if lines:
                matches[row["path"]] = "\n".join(lines)
        return {"matches": matches}
    if name == "questions":
        return _pick(full, "reviews contact_candidates contact_coverage")
    if name == "brief":
        summary = reader._today_data({**full, "records": []})
        return _pick(summary, "calendar day_plan weather night_runs week_additions night_outcomes night_counts "
                     "night_stall approval_pending approval_outcomes sent_by_rem policy_changes first_run_at "
                     "night_throughput stage_levels brief_logs services coverage_gaps subscriptions logs "
                     "idle_people chat_activity written_count untranslated_count")
    if name == "directory":
        return dict(_pick(full, "tags people_coverage person_marks public_projects services counts totals"),
                    records=[_stub(r) for r in full["records"]])
    if name in ("bot_list", "project_list", "queue"):
        if name == "queue":
            paths = {r["record"] for r in full.get("today_queue", [])}
            rows = [r for r in full["records"] if r["path"] in paths]
            fields = "today_queue threads drafts todos task_questions bot_work source_context source_labels"
        else:
            category = "bots" if name == "bot_list" else "projects"
            rows = [r for r in full["records"] if r["category"] == category]
            fields = ("active_bots bot_device bot_host bot_work" if category == "bots"
                      else "inferred_projects project_activity public_projects")
        subset = reader._today_data({**full, "records": rows})
        return dict(_pick(subset, fields), records=[dict(r, body_deferred=True) for r in subset["records"]])
    raise APIError(404, "unknown", "Unknown REM resource.")


def _project(full: dict, name: str, params: View) -> dict:
    if isinstance(params, Page):
        return _page(full, params)
    if isinstance(params, ListView):
        return _listing(full, name, params)
    if name == "memory":
        counts = Counter(row["category"] for row in full["records"])
        return {"counts": dict(counts), "categories": full["categories"], "totals": full.get("totals", {})}
    if name in FIELDS:
        return {key: full.get(key) for key in FIELDS[name]}
    shell = reader._today_data(full)
    if name == "shell":
        shell.setdefault("connections", [])
        shell.setdefault("models", None)
        return {**shell, "deferred_details": True, "page_query": True}
    return reader._deferred_detail(reader._detail_data(full, shell), shell)


def read(root: Path, name: str, params: dict, *, remote: bool) -> dict:
    if not isinstance(name, str) or name not in VIEWS:
        raise APIError(404, "unknown", "Unknown REM resource.")
    try:
        validated = VIEWS[name].model_validate(params)
    except ValidationError as error:
        raise APIError(400, "invalid", "Invalid REM query parameters.") from error
    if name == "capabilities":
        return {"version": 1, "resources": list(VIEWS), "read_only": True}
    if name in ("todo", "history", "reply_previews"):
        from . import todo, work
        from .service import now
        if name == "reply_previews":
            result = {"items": todo.reply_previews(root)}
        elif name == "todo":
            cards = todo.todo(root)
            result = {"cards": cards, "personal": work.rows(root),
                      "actions": ["compose", "create", "edit_task", "finish", "followup", "reopen", "review", "revise_mail", "transcribe", "outline_task"]}
            if any(c.get("draft") for c in cards):
                result["reply_previews"] = True
        else:
            result = {"items": todo.history(root, validated.before or None, validated.limit)}
        # A token of these answers, so a client can tell an unchanged list from a new one.
        token = hashlib.sha256(json.dumps(result, sort_keys=True, default=str).encode()).hexdigest()[:24]
        return {**result, "generation": token, "as_of": now().isoformat()}
    full, generation, pending = _snapshot(root, remote, validated.generation, inbox=name == "inbox")
    if isinstance(validated, Inbox) and validated.known == generation:
        result = {"unchanged": True}
    elif name in ("inbox", "queue", "directory", "project_list", "bot_list", "brief", "questions", "lookup"):
        result = _section(full, name, validated)
        if remote and name != "inbox":
            raw = json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode()
            if len(raw) > 65536:
                result = {"encoding": "gzip+base64", "data": base64.b64encode(gzip.compress(raw, 3, mtime=0)).decode()}
    else:
        result = _project(full, name, validated)
        if type(validated) is Page:
            from .todo import tasks_about
            result["tasks"] = tasks_about(root, validated.record)
    if pending and name == "inbox":
        result["refresh_pending"] = True
    if remote and name == "shell":
        result.pop("root", None)
        result.pop("root_display", None)
        result["status"] = {k: v for k, v in result["status"].items() if k != "root"}
    return {**result, "generation": generation, "as_of": full["as_of"]}


def _object(**fields: dict) -> dict:
    return {"type": "object", "properties": fields, "required": list(fields)}


def _response_schema(name: str) -> dict:
    text, obj = {"type": "string"}, {"type": "object"}
    if name == "capabilities":
        return _object(version={"const": 1}, resources={"type": "array", "items": text}, read_only={"const": True})
    row = _object(path=text, category=text, title=text)
    items = {"type": "array", "items": obj}
    if name == "inbox":
        variants = [
            _object(generation=text, as_of=text, unchanged={"const": True}),
            _object(generation=text, as_of=text, mobile_inbox={"const": True},
                    records=items, today_queue=items, queue_more={"type": "boolean"}),
        ]
        variants[1]["properties"]["initial_agenda"] = _object(calendar=obj, todos={"type": ["object", "null"]})
        for variant in variants:
            variant["properties"]["refresh_pending"] = {"const": True}
        return {"oneOf": variants}
    fields = {
        "lookup": {"matches": obj},
        "queue": {"records": items, "today_queue": items},
        "directory": {"records": items},
        "bot_list": {"records": items},
        "project_list": {"records": items},
        "brief": {},
        "questions": {},
        "page": {"record": _object(**row["properties"], text=text), "source_context": obj, "tasks": items},
        "source": {"id": text, "context": obj},
        "memory": {
            "categories": {"type": "array", "items": text},
            "counts": {"type": "object", "additionalProperties": {"type": "integer"}},
            "totals": obj,
        },
        "shell": {"records": items, "deferred_details": {"const": True}, "page_query": {"const": True}},
        "details": {"records": items, "source_context": obj},
        "today": {"today_queue": items, "thread_counts": obj, "public_thread_counts": obj},
        "graph": {"graph": obj},
        "changes": {"logs": items},
        "agenda": {"calendar": {"type": ["object", "null"]}, "todos": {"type": ["object", "null"]}},
        "settings": {"language": text, "owner_language": text},
    }
    if name == "todo":
        return _object(generation=text, as_of=text, cards=items, personal=items)
    if name in ("history", "reply_previews"):
        return _object(generation=text, as_of=text, items=items)
    listing = {"items": {"type": "array", "items": row}, "total": {"type": "integer"}}
    return _object(generation=text, as_of=text, **fields.get(name, listing))


def _response(description: str, schema: dict) -> dict:
    return {"description": description, "content": {"application/json": {"schema": schema}}}


def openapi() -> dict:
    paths = {}
    error = _object(code={"type": "string"}, error={"type": "string"})
    failures = {
        "400": "Invalid query",
        "401": "Owner session required",
        "404": "Unavailable",
        "405": "GET required",
        "409": "Generation changed",
        "503": "Preparing the reader",
    }
    for name, model in VIEWS.items():
        schema = model.model_json_schema()
        parameters = [
            {"in": "query", "name": key, "schema": value, "required": key in schema.get("required", [])}
            for key, value in schema["properties"].items()
        ]
        responses = {code: _response(label, error) for code, label in failures.items()}
        responses["200"] = _response(name, _response_schema(name))
        paths[f"/rem/api/v1/{name}"] = {
            "get": {
                "operationId": f"rem_{name}",
                "parameters": parameters,
                "responses": responses,
            }
        }
    return {
        "openapi": "3.1.0",
        "info": {"title": "REM Reader", "version": "1.0.0"},
        "paths": paths,
        "security": [{"owner": []}],
        "components": {"securitySchemes": {"owner": {"type": "apiKey", "in": "cookie", "name": "co_rem"}}},
    }
