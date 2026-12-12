"""Read-only v1 JSON projections shared by the loopback Host and OIP.

The transport chooses the generation. An OIP request has no switch to the local
reader. All lookups stay inside one already-published data file.
"""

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


# Each name has one schema for query parameters and signed params.
VIEWS = {
    "capabilities": Empty,
    "shell": View,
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


def _snapshot(root: Path, remote: bool, expected: str) -> tuple[dict, str]:
    build, name = ("remote", "remote-data.json") if remote else ("full", "data.json")
    manifest = reader._manifest(root)
    version = reader.reader_version(root)
    file = manifest["files"].get(name)
    row = manifest["rows"].get(build, {})
    page = reader.REMOTE_PAGE if remote else name
    now = reader._now()
    if not file or reader._behind(row, version, now, build):
        reader._rebuild_stale(root, page, version, owner=True)
    else:
        if reader._unchecked(row, now):
            reader._rebuild_stale(root, page, version, owner=True)
        generation = hashlib.sha256(file.encode()).hexdigest()[:24]
        if expected and generation != expected:
            raise APIError(409, "stale", "Refresh the reader before loading this item.")
        path = reader._cache_dir() / file
        try:
            stat = path.lstat()
            return _load(path, stat.st_mtime_ns, stat.st_ino), generation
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
    full, generation = _snapshot(root, remote, validated.generation)
    result = _project(full, name, validated)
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
    fields = {
        "page": {"record": _object(**row["properties"], text=text), "source_context": obj},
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
