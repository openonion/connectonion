"""The night keeps each counterpart's policy file: who waits, what the model is handed, what review refuses.

A person or organisation page waits when its text hashes differently from when its policy was last written
(`.state/policy-pages.json`), so whoever the night rewrote today waits with no wiring of its own, and nobody
else does. The first time, every page as it stands is the baseline: only people the owner already sent
something (they are in the flow record) get a policy before they are next touched.

The model returns JSON; code writes. It cannot reach a `never` line, an owner's `open` entry or a trust
level: `nodes.write_body` carries those over, `add_open` refuses evidence that is not the owner's row (the
topic is kept as a suggestion instead), and `add_ask` / `add_suggest` leave a topic the owner already chose
as it is. After every turn the files are compiled and the night's report says, per counterpart, what now
flows by itself, what waits for the owner and what waits for someone else (`.state/policy-changes.json`).
docs/rem-policy.md is the contract; useful_skills/rem-policy/SKILL.md the prompt.
"""

import hashlib
import json
import re
from pathlib import Path

from ..network.trust import nodes, record
from .files import Notebook, RemError, read_json, state_path, write_json

BATCH = 8
EXCERPT = 5000
OWNER_ROWS = 20
MARKS = "policy-pages.json"
REPORT = "policy-changes.json"
PAGED = ("people", "orgs", "agents", "devices")


def digest(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def node_of(record_path: str) -> str:
    return record_path.removesuffix(".md")


def _pages(root: Path) -> dict[str, str]:
    """Every written, non-private counterpart page: {record: text}. A policy file is not a page."""
    from .census import written
    from .files import CATEGORIES
    from .store_build import _privacy_kind
    book, found = Notebook(root), {}
    for category in PAGED:
        if category not in CATEGORIES:
            continue
        for path in book.list(category):
            if path.endswith(nodes.SUFFIX):
                continue
            text = book.read(path)
            # A stub the map made, or a page with no Facts yet, says nothing a policy could be written from.
            if (written(text) and re.search(r"(?m)^## Facts[ \t]*$", text)
                    and _privacy_kind(path, text, root) != "private_page"):
                found[path] = text
    return found


def _told(root: Path) -> set[str]:
    return {node + ".md" for row in record.rows(root) for node in row.get("to", [])}


def _sends(root: Path) -> dict[str, int]:
    """{page: how many things the owner himself sent them}: who a policy is worth writing for first."""
    counts = {}
    for row in record.rows(root):
        if row.get("decided_by") == "owner" and row.get("flow") == "tell":
            for node in row.get("to", []):
                counts[node + ".md"] = counts.get(node + ".md", 0) + 1
    return counts


def candidates(root: Path) -> list[str]:
    """Counterpart pages whose policy waits: changed since it was written; before the baseline, those the
    owner already sent something. Whoever he writes to most comes first, because a round offers only
    `limits.policies_per_round` of them and the rest wait for the next. Read-only."""
    marks, pages, sends = read_json(state_path(root, MARKS), None), _pages(root), _sends(root)
    waiting = (set(pages) & _told(root) if marks is None
               else {path for path, text in pages.items() if marks.get(path) != digest(text)})
    return sorted(waiting, key=lambda path: (-sends.get(path, 0), path))


def baseline(root: Path) -> None:
    """Once: every page as it stands needs no policy until it changes, except those already told something."""
    if read_json(state_path(root, MARKS), None) is None:
        told = _told(root)
        write_json(state_path(root, MARKS), {path: digest(text) for path, text in _pages(root).items() if path not in told})


def _excerpt(text: str) -> str:
    body = re.split(r"(?m)^## Sources[ \t]*$", text)[0].strip()
    return body[:EXCERPT] + ("\n…" if len(body) > EXCERPT else "") + "\n"


def _standing(root: Path, compiled: dict, node_id: str) -> dict:
    """What already stands for a node, for the model to read and not to rewrite."""
    path = nodes._path(root, node_id)
    body = nodes.parse_policy(path.read_text(encoding="utf-8"), source=str(path))[1] if path.exists() else ""
    node = compiled["nodes"].get(node_id, {})
    return {"body": body, "level": node.get("level", "stranger"), "never": node.get("never", []),
            "open": node.get("open", []), "ask": node.get("ask", []), "suggest": node.get("suggest", []),
            "identities": sorted(key for key, found in compiled["identities"].items() if found["node"] == node_id),
            "edges": [edge for edge in compiled["edges"] if node_id in (edge["from"], edge["to"])]}


def _owner_rows(root: Path, node_id: str) -> list[dict]:
    rows = [row for row in record.rows(root) if row.get("decided_by") == "owner" and node_id in row.get("to", [])
            and row.get("outcome") != "deny" and row.get("flow") in ("tell", "hand", "store", "process", "answer")]
    return [{key: row[key] for key in ("id", "at", "flow", "what", "via") if key in row} for row in rows[-OWNER_ROWS:]]


def _language(root: Path) -> str:
    """What the owner reads REM's own words in (`languages.owner_language`, the one rule drafts and the reader
    use: a list of `en, zh` is a Chinese reader), else the language his pages are written in."""
    from .config import read_config
    from .languages import owner_language
    return owner_language(root) or read_config(root).get("language") or "en"


def prepare(root: Path, records: list[str], *, directory: Path, native: bool = False) -> dict:
    book, compiled = Notebook(root), nodes.index(root)
    before = {path: book.read(path) for path in records}
    ids = {f"n{i}": path for i, path in enumerate(records, 1)}
    for folder in ("pages", "policies", "flows"):
        (directory / folder).mkdir(parents=True, exist_ok=True)
    for node_key, path in ids.items():
        node_id = node_of(path)
        (directory / "pages" / f"{node_key}.md").write_text(_excerpt(before[path]), encoding="utf-8")
        write_json(directory / "policies" / f"{node_key}.json", {"node": node_id, **_standing(root, compiled, node_id)},
                   readable=True)
        write_json(directory / "flows" / f"{node_key}.json", _owner_rows(root, node_id), readable=True)
    output = directory / "candidate.json"
    task = (f"<co_rem_task> Write the policy for {len(ids)} counterparts: "
            f"{', '.join(f'{key} = {node_of(path)}' for key, path in ids.items())}. The files are named by these "
            f"ids, not by the counterpart's name: for n1 read {directory}/pages/n1.md, {directory}/policies/n1.json "
            f"and {directory}/flows/n1.json, and so on. Write every topic and every body in the language "
            f"`{_language(root)}`. Write the JSON object to {output}. </co_rem_task>")
    if native:
        prompt = "/rem-policy " + task
    else:
        from .runner import useful_skills_dir
        skill = (useful_skills_dir() / "rem-policy" / "SKILL.md").read_text(encoding="utf-8")
        (directory / "rem-policy.md").write_text(re.sub(r"\A---\n.*?\n---\n", "", skill, flags=re.S), encoding="utf-8")
        prompt = f"Read {directory / 'rem-policy.md'}: it is the skill for this task, and follow it.\n" + task
    return {"records": records, "ids": ids, "before": before, "candidate": str(output), "prompt": prompt}


def _rows(value, keys: tuple) -> list[dict]:
    """The dict rows of a list the model wrote, with only the keys this stage reads, as strings."""
    return [{key: (row[key] if key == "tags" and isinstance(row[key], list) else str(row[key]))
             for key in keys if row.get(key) not in (None, "")}
            for row in (value if isinstance(value, list) else []) if isinstance(row, dict)]


def check(root: Path, task: dict, output: dict) -> dict:
    """The reply as a plan: one entry a node, shaped, nothing written yet."""
    reply = re.sub(r"\A```(?:json)?\s*\n?(.*?)\n?```\Z", r"\1", str(output.get("result") or "").strip(), flags=re.S)
    value = json.loads(reply)
    rows = value.get("policies") if isinstance(value, dict) else None
    if (not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows)
            or sorted(str(row.get("id")) for row in rows) != sorted(task["ids"])):
        raise RemError("The policy reply must return every id exactly once: " + ", ".join(task["ids"]))
    plan = {"nodes": {}, "usage": output.get("usage") or {}}
    for row in rows:
        path = task["ids"][row["id"]]
        # An edge or an identity in another shape is said so in the night's report: dropping it silently read
        # as "the model saw no relation", when it had written one the code could not read.
        malformed = [{"field": part, "entry": json.dumps(entry, ensure_ascii=False)[:120], "why": f"expected {shape}"}
                     for part, keys, shape in (("edges", ("rel", "to"), '{"rel": …, "to": "kind/name" or "me"}'),
                                               ("identities", ("id",), '{"id": "mail:…", "type": …}'))
                     for entry in (row.get(part) if isinstance(row.get(part), list) else [])
                     if not isinstance(entry, dict) or any(not entry.get(key) for key in keys)]
        plan["nodes"][path] = {
            "malformed": malformed,
            "before": task["before"][path], "body": str(row.get("body") or "").strip(),
            "identities": [found for found in _rows(row.get("identities"), ("id", "type", "seen")) if found.get("id")],
            "edges": [edge for edge in _rows(row.get("edges"), ("rel", "to", "seen")) if edge.get("rel") and edge.get("to")],
            "open": _rows(row.get("open"), ("topic", "tags", "level", "evidence", "why")),
            "ask": _rows(row.get("ask"), ("topic", "tags", "by", "seen"))}
    return plan


def _is_node(root: Path, value: str) -> bool:
    try:
        nodes._path(root, value)
    except ValueError:
        return value == nodes.OWNER
    return True


def _apply(root: Path, node_id: str, entry: dict, refused: list) -> None:
    def refuse(part, what, why):
        refused.append({"node": node_id, "field": part, "entry": what, "why": why})

    for bad in entry.get("malformed", []):
        refuse(bad["field"], bad["entry"], bad["why"])
    edges = [edge for edge in entry["edges"] if edge.get("rel") in nodes.EDGES and _is_node(root, edge.get("to", ""))]
    for edge in entry["edges"]:
        if edge not in edges and edge.get("rel") and edge.get("to"):
            refuse("edges", f"{edge.get('rel')} {edge.get('to')}", "not a relation between nodes")
    path = nodes._path(root, node_id)
    kept = nodes.parse_policy(path.read_text(encoding="utf-8"), source=str(path))[1] if path.exists() else ""
    if entry["body"] or ((entry["identities"] or edges) and kept):
        nodes.write_body(root, node_id, entry["body"] or kept, entry["identities"], edges)
    for topic in entry["ask"]:
        by = topic.get("by", nodes.OWNER)
        if not topic.get("topic") or not _is_node(root, by):
            refuse("flow.ask", topic.get("topic", ""), f"{by!r} is not me or a node")
            continue
        already = nodes.add_ask(root, node_id, topic["topic"], topic.get("tags", []), by, topic.get("seen", ""))
        if already:
            refuse("flow.ask", topic["topic"], f"already under {already}; the owner's choice stands")
    for topic in entry["open"]:
        if not topic.get("topic"):
            continue
        tags, why = topic.get("tags", []), topic.get("why", "")
        if topic.get("evidence"):
            try:
                nodes.add_open(root, node_id, topic["topic"], tags, topic.get("level", "personal"), topic["evidence"])
                continue
            except ValueError as error:   # not the owner's row: the topic is kept as a suggestion, said so
                refuse("flow.open", topic["topic"], f"{error}; kept as a suggestion")
        already = nodes.add_suggest(root, node_id, topic["topic"], tags, why)
        if already and already != "suggest":
            refuse("flow.suggest", topic["topic"], f"already under {already}")


def line(node_id: str, node: dict) -> dict:
    """One counterpart, a line each for what he set to flow by itself, what he already discusses with them
    (the night read it from his own sends; it sends nothing by itself), what waits for him and for others."""
    asks = node.get("ask", [])
    mine = [entry["topic"] for entry in asks if entry.get("by", nodes.OWNER) == nodes.OWNER]
    return {"node": node_id,
            "flows_by_itself": [entry["topic"] for entry in node.get("open", []) if entry.get("by") == "owner"],
            "discussed": [entry["topic"] for entry in node.get("open", []) if entry.get("by") != "owner"],
            "waits_for_you": mine + [entry["topic"] + " (REM suggests)" for entry in node.get("suggest", [])],
            "waits_for_others": [f"{entry['topic']} ({entry['by']})" for entry in asks
                                 if entry.get("by", nodes.OWNER) != nodes.OWNER]}


def promote(root: Path, plan: dict) -> dict:
    """Write what the plan holds, compile, and report; the caller holds the maintenance lock.

    A page that changed since it was read waits for the next turn. A node whose reply says nothing gets no
    file: when unsure the model writes nothing, and the page is marked so it is not asked again until it changes.
    """
    baseline(root)   # writing the marks is what ends the first-run rule, so the baseline is taken first
    book, marks, refused, written = Notebook(root), read_json(state_path(root, MARKS), {}), [], []
    for path, entry in plan["nodes"].items():
        if book.read(path) != entry["before"]:
            continue
        node_id, file = node_of(path), nodes._path(root, node_of(path))
        was = file.read_text(encoding="utf-8") if file.exists() else None
        _apply(root, node_id, entry, refused)
        if file.exists() and file.read_text(encoding="utf-8") != was:
            written.append(node_id)
        marks[path] = digest(entry["before"])
    compiled = nodes.compile(root)
    write_json(state_path(root, MARKS), marks)
    # The body is shown to the owner on the page, so it speaks to him. One that calls him "the user" is still
    # written (rewriting a model's sentence by rule is how a wrong word becomes a wrong fact), and said here.
    findings = [{"node": node_of(path), "field": "body", "why": "calls the owner " + found.group(0) + ", not you"}
                for path, entry in plan["nodes"].items()
                if (found := re.search(r"用户|\bthe (?:user|owner)\b", entry["body"], re.I))]
    lines = [line(node_id, compiled["nodes"][node_id]) for node_id in written]
    report = {"at": record.now(), "policies": lines, "refused": refused, "problems": compiled["problems"],
              "findings": findings}
    if written or refused or compiled["problems"]:
        write_json(state_path(root, REPORT), report, readable=True)
    return {"changed": [], "policy_files": [node_id + nodes.SUFFIX for node_id in written], "policies": lines,
            "refused_policy": refused, "policy_problems": compiled["problems"], "policy_findings": findings}


def summary(result: dict) -> str:
    """The night's report of policy changes: per counterpart, one line each for what flows, waits, waits elsewhere."""
    out = []
    for row in result["policies"]:
        out += [f"{row['node']}",
                "  flows by itself: " + (", ".join(row["flows_by_itself"]) or "nothing"),
                "  already discussed: " + (", ".join(row.get("discussed", [])) or "nothing"),
                "  waits for you: " + (", ".join(row["waits_for_you"]) or "nothing"),
                "  waits for someone else: " + (", ".join(row["waits_for_others"]) or "nothing")]
    out += [f"refused {row['node']} {row['field']} {row['entry']}: {row['why']}" for row in result["refused_policy"]]
    out += [f"problem {row['node']} {row['field']} {row['entry']}: {row['why']}" for row in result["policy_problems"]]
    out += [f"finding {row['node']} {row['field']}: {row['why']}" for row in result.get("policy_findings", [])]
    return "\n".join(out) or "No policy changed."
