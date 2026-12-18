"""One explicitly paired REM project, with immutable Markdown revisions."""

import re
from pathlib import Path

from ..network.trust import flow, nodes
from . import devices, fleet_wire as wire
from .files import Notebook, RemError, maintenance_lock, read_json, state_path, write_json

STATE = "fleet-preview.json"
PAGE = re.compile(r"projects/[a-z0-9][a-z0-9._-]{0,95}")
SOURCE = re.compile(r"[a-z0-9][a-z0-9._-]{0,79}")


def _state(root, keys):
    state = read_json(state_path(root, STATE), None)
    if state is None:
        raise RemError("Pair this notebook with one device first")
    if state["pair"]["local"] != keys["address"]:
        raise RemError("The selected identity differs from the one used to pair this notebook")
    return state


def _save(root, state):
    write_json(state_path(root, STATE), state)


def _active_devices(root, compiled, pair):
    book = Notebook(root)
    bound = {}
    for role in ("local", "peer"):
        device, verified = nodes.resolve(compiled, pair[role])
        node = compiled["nodes"].get(device, {})
        owned = any(edge["from"] == device and edge["to"] == nodes.OWNER
                    and edge["rel"] == "belongs_to" and edge["verified"] in nodes.VERIFIED
                    for edge in compiled["edges"])
        if (not verified or not owned or not device.startswith("devices/") or node.get("kind") != "device"
                or node.get("level") == "blocked" or node.get("store_level") not in nodes.LEVELS):
            raise RemError("Each address needs a verified, owner-held device policy with an explicit storage level")
        record = device + ".md"
        statuses = devices.STATUS.findall(book.read(record)) if book.exists(record) else []
        ended = next((status for status in statuses if status.casefold() in devices.ENDED), None)
        if ended:
            raise RemError(f"Fleet device {device} is {ended.casefold()}")
        if len(statuses) != 1 or statuses[0].casefold() != "active":
            raise RemError(f"Fleet device {device} needs a current device page with Status: active")
        bound[role] = device
    if bound["local"] == bound["peer"]:
        raise RemError("Pairing needs two distinct device policies")
    return bound


def _policy(root, pair):
    # Always compile from current policy. No stale index can allow a new export.
    compiled = nodes.compile(root)
    bound = _active_devices(root, compiled, pair)
    if pair.get("devices", bound) != bound:
        raise RemError("A paired address moved to a different device policy")
    return compiled, nodes.red_lines(root), bound


def pair(root, keys, peer, page, publisher):
    local = keys["address"]
    if not wire.ADDRESS.fullmatch(peer) or peer == local or publisher not in (local, peer):
        raise RemError("Supply a different full peer address and name one of the two addresses as publisher")
    if not PAGE.fullmatch(page):
        raise RemError("Use an agreed project ID such as projects/demo, based on established identity or citations")
    pairing = {"local": local, "peer": peer, "page": page, "publisher": publisher}
    with maintenance_lock(root):
        existing = read_json(state_path(root, STATE), None)
        _, _, pairing["devices"] = _policy(root, pairing)
        if existing is not None and existing["pair"] != pairing:
            raise RemError("This preview notebook already has a different pairing")
        if existing is None:
            _save(root, {"pair": pairing, "revisions": {}, "offered": [], "acked": []})
    return pairing


def _artifact(pairing, author, kind, source):
    return wire.digest([pairing["page"], author, kind, source])


def _latest(revisions):
    current = {}
    for row in revisions.values():
        old = current.get(row["artifact"])
        if old is None or old["number"] < row["number"]:
            current[row["artifact"]] = row
    return current


def _fingerprint(rows):
    # Matching citations and source versions denote the same evidence even when
    # two devices preserved different renderings of it.
    evidence = {wire.digest([row["refs"], row["source_revision"]])
                for row in rows if row["kind"] == "contribution"}
    corrections = {row["revision"] for row in rows if row["kind"] == "correction"}
    return wire.digest([sorted(evidence), sorted(corrections)])


def _inputs(state):
    rows = sorted((row for row in _latest(state["revisions"]).values() if row["kind"] != "synthesis"),
                  key=lambda row: row["revision"])
    return rows, wire.digest([row["revision"] for row in rows]), _fingerprint(rows)


def _insert(state, kind, source, markdown, level, **provenance):
    pairing = state["pair"]
    author = pairing["local"]
    artifact = _artifact(pairing, author, kind, source)
    row = {"artifact": artifact, "author": author, "kind": kind, "source": source,
           "markdown": markdown, "level": level, **provenance}
    history = [other for other in state["revisions"].values() if other["artifact"] == artifact]
    if kind != "synthesis":
        for other in history:
            identity = ("source_revision", "version", "refs")
            if all(other[key] == row[key] for key in identity):
                if any(other[key] != value for key, value in row.items()):
                    raise RemError("That source revision and summarizer version already have different immutable content")
                return other
    row["number"] = max((other["number"] for other in history), default=0) + 1
    row["revision"] = wire.digest(row)
    _validate(row, pairing, author)
    state["revisions"][row["revision"]] = row
    return row


def add(root, keys, source, markdown, level, refs, source_revision, version, *, correction=False):
    kind = "correction" if correction else "contribution"
    with maintenance_lock(root):
        state = _state(root, keys)
        count = len(state["revisions"])
        row = _insert(state, kind, source, markdown, level, refs=sorted(set(refs)),
                      source_revision=source_revision, version=version)
        if len(state["revisions"]) != count:
            _save(root, state)
        return {"revision": row["revision"], "artifact": row["artifact"], "number": row["number"]}


def _assessment(current, rows, fingerprint, version, reason=None):
    return {"outcome": "no-change" if reason is not None else "published",
            "fingerprint": fingerprint, "inputs": [row["revision"] for row in rows],
            "revision": current["revision"], "version": version, **({"reason": reason} if reason is not None else {})}


def publish(root, keys, markdown, level, version, reviewed, *, rebuild=False, no_change=None):
    with maintenance_lock(root):
        state = _state(root, keys)
        if state["pair"]["publisher"] != keys["address"]:
            raise RemError("Only the designated publisher can publish this project's synthesis")
        rows, review_token, fingerprint = _inputs(state)
        if not rows or reviewed != review_token:
            raise RemError("Review the current inputs in fleet status and provide its current --reviewed token")
        current = _synthesis(state)
        assessed = state.get("assessment") or current
        if no_change is not None:
            return _record_no_change(root, state, current, rows, fingerprint, markdown, version, no_change, rebuild)
        if assessed and assessed["fingerprint"] == fingerprint and not rebuild:
            return {"outcome": "unchanged", "revision": current["revision"]}
        _check_level(level, rows)
        row = _insert(state, "synthesis", "abstract", markdown, level, version=version,
                      inputs=[row["revision"] for row in rows], fingerprint=fingerprint)
        state["assessment"] = _assessment(row, rows, fingerprint, version)
        _save(root, state)
        return {"outcome": "published", "revision": row["revision"]}


def _check_level(level, rows):
    if level not in nodes.LEVELS or any(nodes.LEVELS.index(level) < nodes.LEVELS.index(row["level"]) for row in rows):
        raise RemError("Synthesis must carry at least the most restrictive input level")


def _record_no_change(root, state, current, rows, fingerprint, markdown, version, reason, rebuild):
    if rebuild or not _label(reason.strip()) or not _label(version):
        raise RemError("--no-change needs a reason and version and cannot be used with --rebuild")
    if not current or current["markdown"] != markdown:
        raise RemError("--no-change requires Markdown identical to the current published synthesis")
    _check_level(current["level"], rows)
    state["assessment"] = _assessment(current, rows, fingerprint, version, reason.strip())
    _save(root, state)
    return {"outcome": "no-change", "revision": current["revision"], "reason": reason.strip()}


def _synthesis(state):
    pairing = state["pair"]
    artifact = _artifact(pairing, pairing["publisher"], "synthesis", "abstract")
    return _latest(state["revisions"]).get(artifact)


def _label(value):
    return (isinstance(value, str) and 0 < len(value) <= 512
            and all(char.isprintable() for char in value))


def _ids(values):
    return (isinstance(values, list) and all(isinstance(value, str) and wire.DIGEST.fullmatch(value)
                                             for value in values) and len(values) == len(set(values)))


def _validate(row, pairing, author):
    common = {"artifact", "revision", "author", "kind", "source", "markdown", "level", "number", "version"}
    if not isinstance(row, dict):
        raise RemError("Invalid fleet revision")
    kind = row.get("kind")
    synthesis = kind == "synthesis"
    extra = {"inputs", "fingerprint"} if synthesis else {"refs", "source_revision"}
    if (set(row) != common | extra or kind not in ("contribution", "correction", "synthesis")
            or row["author"] != author or not _label(row["source"]) or not SOURCE.fullmatch(row["source"])
            or row["level"] not in nodes.LEVELS or type(row["number"]) is not int or row["number"] < 1
            or not _label(row["version"]) or not isinstance(row["markdown"], str) or not row["markdown"].strip()):
        raise RemError("Invalid fleet revision")
    if synthesis:
        if (author != pairing["publisher"] or row["source"] != "abstract"
                or not _ids(row["inputs"]) or not row["inputs"] or not _ids([row["fingerprint"]])):
            raise RemError("Invalid fleet synthesis or publisher")
    elif (not _label(row["source_revision"]) or not isinstance(row["refs"], list) or not row["refs"]
          or not all(_label(ref) for ref in row["refs"]) or row["refs"] != sorted(set(row["refs"]))):
        raise RemError("Fleet contributions require stable source citations and a source revision")
    row["markdown"].encode("utf-8")
    if (row["artifact"] != _artifact(pairing, author, kind, row["source"])
            or row["revision"] != wire.digest({key: value for key, value in row.items() if key != "revision"})):
        raise RemError("Fleet artifact or revision ID did not match its content")


def _dependencies(row, revisions):
    return [revisions.get(revision) for revision in row.get("inputs", [])]


def _allowed(row, dependencies, policy, pairing, target):
    compiled, red, _ = policy
    facts = []
    for item in [row, *dependencies]:
        # Classify every field eligible for disclosure, including source refs,
        # versions and prose. Uncertain material must be staged as sensitive.
        text = "\n".join([pairing["page"], item["author"], item["kind"], item["source"], item["version"],
                          item["artifact"], item["revision"], item["markdown"], item.get("source_revision", ""),
                          *item.get("refs", []), *item.get("inputs", [])])
        facts.append({"title": text, "tags": [pairing["page"], item["source"]], "level": item["level"]})
    return flow.classify(compiled, red, facts, [target])[0] == "recoverable"


def export(root, keys, output: Path, revisions=()):
    with maintenance_lock(root):
        state = _state(root, keys)
        pairing = state["pair"]
        policy = _policy(root, pairing)
        available = {rid: row for rid, row in state["revisions"].items() if row["author"] == pairing["local"]}
        if set(revisions) - available.keys():
            raise RemError("Select only locally authored revision IDs from fleet status")
        selection = sorted(revisions or available)
        rows, withheld, acknowledged = [], 0, set(state["acked"])
        for rid in dict.fromkeys(selection):
            if rid in acknowledged:
                continue
            row = available[rid]
            dependencies = _dependencies(row, state["revisions"])
            if _allowed(row, dependencies, policy, pairing, pairing["peer"]):
                rows.append(row)
            else:
                withheld += 1
        if rows:
            state["offered"] = sorted(set(state["offered"]) | {row["revision"] for row in rows})
            _save(root, state)
            wire.write_packet(output, pairing, keys, "bundle", rows)
        return {"exported": len(rows), "withheld": withheld, "file": str(output) if rows else None,
                "peer": pairing["peer"]}


def _check_inputs(row, dependencies):
    if row["kind"] != "synthesis":
        return
    if (any(item["kind"] == "synthesis" for item in dependencies)
            or len({item["artifact"] for item in dependencies}) != len(dependencies)
            or _fingerprint(dependencies) != row["fingerprint"]
            or any(nodes.LEVELS.index(item["level"]) > nodes.LEVELS.index(row["level"]) for item in dependencies)):
        raise RemError("Fleet synthesis does not match its cited input revisions")


def _keep(state, row):
    for other in state["revisions"].values():
        if other["artifact"] != row["artifact"]:
            continue
        same_source = row["kind"] != "synthesis" and all(
            other[key] == row[key] for key in ("source_revision", "version", "refs"))
        if other["number"] == row["number"] or same_source:
            raise RemError("Conflicting revisions for one author and artifact")
    state["revisions"][row["revision"]] = row


def apply(root, keys, path, ack_path, *, local_file=False):
    with maintenance_lock(root):
        state = _state(root, keys)
        pairing = state["pair"]
        policy = _policy(root, pairing)
        rows = wire.read_packet(path, pairing, keys, "bundle", local_file=local_file)
        for row in rows:
            _validate(row, pairing, pairing["peer"])
        accepted, deferred, withheld, added = set(), 0, 0, 0
        for row in sorted(rows, key=lambda row: row["kind"] == "synthesis"):
            rid = row["revision"]
            dependencies = _dependencies(row, state["revisions"])
            if None in dependencies:
                deferred += 1
                continue
            _check_inputs(row, dependencies)
            if not _allowed(row, dependencies, policy, pairing, pairing["local"]):
                withheld += 1
                continue
            if rid not in state["revisions"]:
                _keep(state, row)
                added += 1
            accepted.add(rid)
        if added:
            _save(root, state)
        if accepted:
            wire.write_packet(ack_path, pairing, keys, "ack", sorted(accepted))
        return {"applied": added, "already_present": len(accepted) - added, "deferred": deferred,
                "withheld": withheld, "acknowledgment": str(ack_path) if accepted else None,
                "peer": pairing["peer"]}


def acknowledge(root, keys, path, *, local_file=False):
    with maintenance_lock(root):
        state = _state(root, keys)
        _policy(root, state["pair"])
        items = wire.read_packet(path, state["pair"], keys, "ack", local_file=local_file)
        if not _ids(items) or not set(items) <= set(state["offered"]):
            raise RemError("ACK contains IDs that were not exported to this paired peer")
        new = set(items) - set(state["acked"])
        if new:
            state["acked"] = sorted(set(state["acked"]) | new)
            _save(root, state)
        return {"acknowledged": len(new), "already_acknowledged": len(items) - len(new)}


def status(root, keys):
    state = _state(root, keys)
    rows, reviewed, fingerprint = _inputs(state)
    current = _synthesis(state)
    current_ids = {row["revision"] for row in _latest(state["revisions"]).values()}
    history = [{**{key: value for key, value in row.items() if key != "markdown"},
                "current": rid in current_ids, "acknowledged": rid in state["acked"]}
               for rid, row in state["revisions"].items()]
    assessment = state.get("assessment")
    assessed = assessment or current
    return {**state["pair"], "reviewed": reviewed, "input_fingerprint": fingerprint, "assessment": assessment,
            "inputs": [row["revision"] for row in rows], "history": history,
            "synthesis": current["revision"] if current else None,
            "publish_due": (state["pair"]["publisher"] == keys["address"] and bool(rows)
                            and (not assessed or assessed["fingerprint"] != fingerprint))}


def markdown(root, keys, revision):
    state = _state(root, keys)
    selected = state["revisions"].get(revision or (_synthesis(state) or {}).get("revision"))
    if selected is None:
        raise RemError("No such fleet revision. Run fleet status to list stored revisions")
    return selected["markdown"]
