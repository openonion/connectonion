"""
Purpose: Signed [CO-NODE] reports so one person's machines can find each other by email
LLM-Note:
  Dependencies: imports from [hashlib, hmac, json, html, re, socket, platform, shutil, datetime, pathlib, yaml, address, network.trust.tools] | imported by [cli/commands/node_commands.py, cli/commands/setup_commands.py] | tested by [tests/unit/test_co_node.py]
  Data flow: build_report() fills a fixed set of fields → canonical JSON (sort_keys, no spaces) → address.sign() → render_email() wraps it in a [CO-NODE] message | parse_email() reads that block back, checks the shape, and address.verify() checks the signature against the address in the payload | discover_messages() registers a verified address as a contact and writes whitelist.txt only with a second proof
  State/Effects: discover_messages(co_dir=...) writes .co/nodes.json and, through trust.tools, contacts.txt and sometimes whitelist.txt | build_report() and verify_report() are pure | announce_after_setup() sends mail only when CO_NODE_ANNOUNCE is set and a mailbox is configured
  Integration: exposes build_report, verify_report, render_email, parse_email, discover_messages, announce_after_setup | the From header is not an argument to any trust decision | the private key, recovery phrase, and shared secret never enter the report (the secret is represented by its SHA-256)
  Performance: one Ed25519 sign or verify per report | discovery is one pass over the messages the caller already fetched
  Errors: NodeReportError for a report this process refuses to build | a bad incoming report is a finding with level "rejected", not an exception, so one forged mail does not stop the scan

The mailbox is a shared bulletin board, not an authority. Anyone can put a
message in it and set From to whatever they like. The address in the signed
block is the identity, and whitelist.txt is written only when that signature
is also backed by Sent Items, the owner's shared secret, or an address the
owner named explicitly.
"""

import hashlib
import hmac
import html
import json
import os
import platform
import re
import shutil
import socket
from datetime import datetime, timezone
from pathlib import Path

import yaml

from .. import address
from .trust.tools import (
    LOCAL,
    get_level,
    is_blocked,
    promote_to_contact,
    promote_to_whitelist,
)

SCHEMA = "co-node/1"
REGISTRY_SCHEMA = "co-node-registry/1"
SUBJECT_PREFIX = "[CO-NODE]"
BLOCK_START = "--- co-node ---"
BLOCK_END = "--- end co-node ---"
MIN_SECRET_LENGTH = 8

# Signed, in this order only as a set. JSON key order is sort_keys, not this tuple.
FIELDS = (
    "schema",
    "address",
    "alias",
    "name",
    "hostname",
    "os",
    "co_version",
    "installed_tools",
    "project_dir",
    "relay_status",
    "updated_at",
    "opt_in",
    "owner_proof",
)
REQUIRED = tuple(field for field in FIELDS if field != "owner_proof")
FORBIDDEN = {
    "signing_key", "private_key", "seed_phrase", "recovery", "password",
    "api_key", "token", "secret",
}
# Names a machine can report. Presence is shutil.which, never "run the tool".
KNOWN_TOOLS = (
    "node", "npm", "pnpm", "bun", "python", "python3", "uv",
    "git", "docker", "codex", "claude",
)
TOOL_NAME = re.compile(r"^[A-Za-z0-9._+-]{1,64}$")
ADDRESS = re.compile(r"^0x[0-9a-f]{64}$")
STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
RELAY_STATUS = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
SUBJECT = re.compile(
    r"^\[CO-NODE\] (?P<hostname>.+) \((?P<short>0x[0-9a-fA-F]{4}\.\.\.[0-9a-fA-F]{4})\)$"
)
REPLY_PREFIX = re.compile(r"^(?:re|fwd|fw)\s*:\s*", re.IGNORECASE)
SECRET_MARKERS = (
    "private key", "begin openssh", "begin rsa", "begin ec private",
    "seed phrase", "recovery phrase", "api_key", "sk-",
)
_TAG = re.compile(r"<[^>]+>")
_RANK = {"blocked": 0, "self": 1, "contact": 1, "whitelist": 2}


class NodeReportError(ValueError):
    """This process will not build or store the report as given."""


def short_address(agent_address: str) -> str:
    """The same shortening address.py uses: 0x plus four hex, ellipsis, four hex."""
    return f"{agent_address[:6]}...{agent_address[-4:]}"


def owner_proof(secret: str) -> str:
    """SHA-256 of the shared secret. The secret itself is not what gets emailed."""
    _require_secret(secret)
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def build_report(
    identity,
    *,
    alias=None,
    name=None,
    hostname=None,
    os_name=None,
    co_version=None,
    installed_tools=None,
    project_dir=None,
    relay_status=None,
    updated_at=None,
    opt_in=False,
    owner_secret=None,
    co_dir=None,
    profile=None,
):
    """Sign the fields a node is willing to publish.

    `identity` is the dict from address.load() or address.generate(). Only
    `address` and `signing_key` are read. The key is used to sign and then
    dropped; it is not a field of the report.
    """
    if not identity or "signing_key" not in identity or "address" not in identity:
        raise NodeReportError("identity has no signing key")
    agent_address = str(identity["address"]).strip().lower()
    if not ADDRESS.fullmatch(agent_address):
        raise NodeReportError("identity address is not an Ed25519 public key")

    if not isinstance(opt_in, bool):
        raise NodeReportError("opt_in must be true or false")
    profile = profile if profile is not None else _read_profile(identity, co_dir)
    facts = _local_facts(co_dir)
    label = _text("alias", alias or _profile_text(profile, "alias", "name") or facts["hostname"], 128)
    report = {
        "schema": SCHEMA,
        "address": agent_address,
        "alias": label,
        "name": _text("name", name or _profile_text(profile, "name") or label, 128),
        "hostname": _text("hostname", hostname or facts["hostname"], 128),
        "os": _text("os", os_name or facts["os"], 128),
        "co_version": _text("co_version", co_version or facts["co_version"], 32),
        "installed_tools": _tools(facts["installed_tools"] if installed_tools is None else installed_tools),
        "project_dir": _project_label(project_dir or facts["project_dir"]),
        "relay_status": _relay(relay_status or facts["relay_status"]),
        "updated_at": _stamp(updated_at or _now()),
        "opt_in": opt_in,
    }
    if owner_secret:
        report["owner_proof"] = owner_proof(owner_secret)
        exposed = {key: value for key, value in report.items() if key != "owner_proof"}
        if owner_secret in json.dumps(exposed):
            raise NodeReportError("refusing to put the shared secret in the report")
    report["signature"] = address.sign(identity, canonical_bytes(report)).hex()
    return report


def canonical_bytes(report: dict) -> bytes:
    """The bytes the signature covers: the public fields, nothing else."""
    payload = {field: report[field] for field in FIELDS if field in report}
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def verify_report(report: dict) -> str:
    """Empty string when the signature matches the address. Otherwise the reason.

    The address in the report is the public key. A signature made by a
    different key does not verify, whatever the email said it was from.
    """
    try:
        _check_shape(report)
    except NodeReportError as exc:
        return str(exc)
    signature = bytes.fromhex(report["signature"])
    if not address.verify(report["address"], canonical_bytes(report), signature):
        return "signature mismatch"
    return ""


def render_email(report: dict) -> tuple[str, str]:
    """Subject and plain-text body. The JSON block is what verification parses."""
    reason = verify_report(report)
    if reason:
        raise NodeReportError(reason)
    subject = f"{SUBJECT_PREFIX} {report['hostname']} ({short_address(report['address'])})"
    tools = ", ".join(report["installed_tools"]) or "(none detected)"
    prose = "\n".join([
        f"ConnectOnion node {report['hostname']}",
        "",
        f"address: {report['address']}",
        f"alias: {report['alias']}",
        f"name: {report['name']}",
        f"os: {report['os']}",
        f"co_version: {report['co_version']}",
        f"tools: {tools}",
        f"project: {report['project_dir']}",
        f"relay: {report['relay_status']}",
        f"updated: {report['updated_at']}",
        "",
        "Signed by this node's Ed25519 key. The signature covers the JSON block.",
        "",
        BLOCK_START,
        json.dumps({field: report[field] for field in (*FIELDS, "signature") if field in report},
                   sort_keys=True, separators=(",", ":")),
        BLOCK_END,
        "",
    ])
    return subject, prose


def parse_email(subject: str, body: str) -> dict:
    """Parse one message.

    Returns {candidate, ok, reason, report}. candidate is false when the
    subject is not a [CO-NODE] report, so ordinary mail is skipped. ok is
    false when it claims to be one and the block or the signature is wrong.
    """
    bare = _bare_subject(subject)
    if not bare.startswith(SUBJECT_PREFIX):
        return {"candidate": False, "ok": False, "reason": "not a node report", "report": None}
    block = _extract_block(body)
    if block is None:
        return {"candidate": True, "ok": False, "reason": "missing report block", "report": None}
    try:
        data = _load_block(block)
        _check_shape(data)
    except (NodeReportError, json.JSONDecodeError, yaml.YAMLError, TypeError, ValueError) as exc:
        reason = str(exc) if isinstance(exc, NodeReportError) else "report is not valid JSON or YAML"
        return {"candidate": True, "ok": False, "reason": reason, "report": None}
    reason = verify_report(data)
    if reason:
        return {"candidate": True, "ok": False, "reason": reason, "report": None}
    match = SUBJECT.fullmatch(bare)
    if match is None or match.group("short").lower() != short_address(data["address"]):
        return {
            "candidate": True, "ok": False, "report": None,
            "reason": "subject does not match the signed address",
        }
    return {"candidate": True, "ok": True, "reason": "", "report": data}


def discover_messages(
    inbox,
    sent=(),
    *,
    co_dir=None,
    owner_secret=None,
    accept_opt_in=(),
    self_address=None,
):
    """Verify each [CO-NODE] message and, when co_dir is set, record the peers.

    `inbox` and `sent` are the messages the caller already read. A message
    counts as Sent only when it is in `sent` and its own signature verifies.
    Nothing in this function reads a From header.

    A verified node becomes a contact. It is written to whitelist.txt only
    when the same signature is in `sent`, the owner_proof matches
    `owner_secret`, or the address is in `accept_opt_in`. A blocked address
    stays blocked. This machine's own address is recorded and not added to
    either list.
    """
    sent_signatures = set()
    for message in sent:
        parsed = _parse_message(message)
        if parsed["ok"]:
            sent_signatures.add(parsed["report"]["signature"].lower())

    accepted = set(item.strip().lower() for item in accept_opt_in if item and item.strip())
    findings = []
    seen = set()
    for message in tuple(sent) + tuple(inbox):
        parsed = _parse_message(message)
        if not parsed["candidate"]:
            continue
        if not parsed["ok"]:
            findings.append(_finding("rejected", parsed["reason"], None, ()))
            continue
        report = parsed["report"]
        marker = report["signature"].lower()
        if marker in seen:
            continue
        seen.add(marker)
        level, proofs, why = _decide(
            report,
            in_sent=marker in sent_signatures,
            owner_secret=owner_secret,
            accepted=accepted,
            self_address=self_address,
            co_dir=co_dir,
        )
        findings.append(_finding(level, why, report, proofs))

    if co_dir is not None:
        _record(Path(co_dir), findings)
    return findings


def announce_after_setup(*, identity=None, co_dir=None, send=None) -> dict:
    """Send a node report after setup, when the operator asked and mail is configured.

    CO_NODE_ANNOUNCE=1 is the ask. Without it this returns before any mailbox
    code is imported, so `co init` does not open a network connection.
    """
    flag = os.environ.get("CO_NODE_ANNOUNCE", "").strip().lower()
    if flag not in {"1", "true", "yes"}:
        return {"sent": False, "reason": "CO_NODE_ANNOUNCE is not set"}
    email = os.environ.get("AGENT_EMAIL", "").strip()
    if not email or not os.environ.get("OPENONION_API_KEY"):
        return {"sent": False, "reason": "email is not configured"}
    if identity is None:
        from ..project import project_identity
        identity = project_identity(co_dir)
    if not identity:
        return {"sent": False, "reason": "no agent identity"}
    report = build_report(identity, co_dir=co_dir, owner_secret=_configured_secret(co_dir) or None)
    subject, body = render_email(report)
    if send is None:
        from ..useful_tools.send_email import send_email
        send = send_email
    result = send(email, subject, body)
    return {
        "sent": bool(result.get("success")),
        "to": email,
        "subject": subject,
        "reason": result.get("error", ""),
        "result": {key: result.get(key) for key in ("success", "message_id", "error")},
    }


def load_opt_in(co_dir) -> set:
    """Addresses the owner listed in .co/node_opt_in.txt, one per line."""
    path = Path(co_dir) / "node_opt_in.txt"
    if not path.exists():
        return set()
    found = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        item = line.strip()
        if not item or item.startswith("#"):
            continue
        if not ADDRESS.fullmatch(item.lower()):
            raise NodeReportError(f"{path} has {item!r}, which is not an agent address")
        found.add(item.lower())
    return found


def configured_secret(co_dir=None, secret_file=None) -> str:
    """The shared secret: --secret-file, else .co/node_secret, else CO_NODE_SECRET.

    Empty when none of those is set. Shorter than 8 characters is refused,
    because a secret that travels as a hash is only as strong as the phrase.
    """
    if secret_file is not None:
        return _read_secret(Path(secret_file))
    return _configured_secret(co_dir)


def _configured_secret(co_dir) -> str:
    if co_dir is not None:
        path = Path(co_dir) / "node_secret"
        if path.exists():
            return _read_secret(path)
    from_env = os.environ.get("CO_NODE_SECRET", "")
    if not from_env:
        return ""
    _require_secret(from_env)
    return from_env


def _read_secret(path: Path) -> str:
    if not path.is_file():
        raise NodeReportError(f"shared secret file {path} does not exist")
    secret = path.read_text(encoding="utf-8").strip()
    _require_secret(secret)
    return secret


def _require_secret(secret: str) -> None:
    if not isinstance(secret, str) or len(secret.strip()) < MIN_SECRET_LENGTH:
        raise NodeReportError(
            f"the shared secret must be at least {MIN_SECRET_LENGTH} characters"
        )


def _decide(report, *, in_sent, owner_secret, accepted, self_address, co_dir):
    agent = report["address"]
    if self_address and agent == self_address.strip().lower():
        return "self", ("signature",), "this machine"
    if co_dir is not None and is_blocked(agent, co_dir):
        return "blocked", ("signature",), "blocked"
    proofs = ["signature"]
    if in_sent:
        proofs.append("sent")
    if owner_secret and _proof_matches(report, owner_secret):
        proofs.append("shared-secret")
    if agent in accepted:
        proofs.append("opt-in")
    if len(proofs) > 1:
        return "whitelist", tuple(proofs), "verified " + "+".join(proofs[1:])
    return "contact", ("signature",), "signed report"


def _proof_matches(report, secret: str) -> bool:
    presented = report.get("owner_proof") or ""
    if not isinstance(presented, str) or not re.fullmatch(r"[0-9a-f]{64}", presented):
        return False
    try:
        expected = owner_proof(secret)
    except NodeReportError:
        return False
    return hmac.compare_digest(presented, expected)


def _record(co_dir: Path, findings: list) -> None:
    if not any(item["report"] for item in findings):
        return
    registry = _load_registry(co_dir)
    nodes = registry["nodes"]
    for finding in findings:
        report = finding["report"]
        if report is None:
            continue
        agent = report["address"]
        current = nodes.get(agent, {})
        newer = report["updated_at"] >= current.get("updated_at", "")
        stored = _public_record(report) if newer or not current else {
            key: current[key] for key in _public_record(report) if key in current
        }
        if not stored.get("address"):
            stored = _public_record(report)
        stored["seen_at"] = _now()
        stored["trust"] = _keep_trust(current.get("trust"), finding["level"])
        stored["proofs"] = list(dict.fromkeys([*current.get("proofs", []), *finding["proofs"]]))
        nodes[agent] = stored
        _apply_trust(co_dir, agent, finding["level"])
    _save_registry(co_dir, registry)


def _apply_trust(co_dir: Path, agent: str, level: str) -> None:
    if level == "contact":
        if get_level(agent, co_dir) not in {"whitelist", "blocked"}:
            promote_to_contact(agent, co_dir, reason="[CO-NODE] signed report", by=LOCAL)
        return
    if level == "whitelist" and not is_blocked(agent, co_dir):
        promote_to_contact(agent, co_dir, reason="[CO-NODE] verified report", by=LOCAL)
        promote_to_whitelist(agent, co_dir, by=LOCAL)


def _keep_trust(previous, level: str) -> str:
    if previous == "blocked" or level == "blocked":
        return "blocked"
    if _RANK.get(level, 0) >= _RANK.get(previous, 0):
        return level
    return previous or level


def _public_record(report: dict) -> dict:
    """Registry fields. owner_proof stays out: it is a hash of a secret."""
    return {field: report[field] for field in REQUIRED if field in report}


def _load_registry(co_dir: Path) -> dict:
    path = co_dir / "nodes.json"
    if not path.exists():
        return {"schema": REGISTRY_SCHEMA, "nodes": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("nodes"), dict):
        raise NodeReportError(f"{path} is not a node registry")
    data.setdefault("schema", REGISTRY_SCHEMA)
    return data


def _save_registry(co_dir: Path, data: dict) -> None:
    co_dir.mkdir(parents=True, exist_ok=True)
    path = co_dir / "nodes.json"
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _finding(level: str, reason: str, report, proofs) -> dict:
    return {
        "level": level,
        "reason": reason,
        "address": None if report is None else report["address"],
        "report": report,
        "proofs": tuple(proofs),
    }


def _parse_message(message: dict) -> dict:
    subject = str(message.get("subject") or "")
    body = message.get("body")
    if body is None:
        body = message.get("message")
    if body is None:
        body = message.get("text") or ""
    return parse_email(subject, str(body))


def _check_shape(report: dict) -> None:
    if not isinstance(report, dict):
        raise NodeReportError("report must be a JSON object")
    unknown = set(report) - set(FIELDS) - {"signature"}
    forbidden = FORBIDDEN.intersection(report)
    if forbidden:
        raise NodeReportError("report contains secret fields: " + ", ".join(sorted(forbidden)))
    if unknown:
        raise NodeReportError("unknown report fields: " + ", ".join(sorted(unknown)))
    missing = [field for field in REQUIRED if field not in report]
    if missing:
        raise NodeReportError("missing field: " + ", ".join(missing))
    if report["schema"] != SCHEMA:
        raise NodeReportError("unsupported schema")
    if not isinstance(report["address"], str) or not ADDRESS.fullmatch(report["address"]):
        raise NodeReportError("bad address")
    for field in ("alias", "name", "hostname", "os", "co_version", "project_dir"):
        _text(field, report[field], 256 if field == "project_dir" else 128)
    if not RELAY_STATUS.fullmatch(str(report["relay_status"])):
        raise NodeReportError("bad relay_status")
    _stamp(report["updated_at"])
    if not isinstance(report["opt_in"], bool):
        raise NodeReportError("opt_in must be true or false")
    _tools(report["installed_tools"])
    proof = report.get("owner_proof")
    if proof is not None and not (isinstance(proof, str) and re.fullmatch(r"[0-9a-f]{64}", proof)):
        raise NodeReportError("owner_proof must be a sha256 hex digest")
    signature = report.get("signature")
    if not isinstance(signature, str) or not re.fullmatch(r"[0-9a-fA-F]{128}", signature):
        raise NodeReportError("signature must be 128 hex characters")
    if "/" in report["project_dir"] or "\\" in report["project_dir"]:
        raise NodeReportError("project_dir must be a folder name, not a path")


def _load_block(block: str):
    text = block.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[A-Za-z0-9]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    if text.startswith("{"):
        data = json.loads(text)
    else:
        data = yaml.safe_load(text)
    if not isinstance(data, dict):
        raise NodeReportError("report must be a JSON object")
    stamp = data.get("updated_at")
    if isinstance(stamp, datetime):
        moment = stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)
        data["updated_at"] = moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return data


def _extract_block(body: str):
    text = _visible_text(body)
    start = text.find(BLOCK_START)
    if start < 0:
        return None
    end = text.find(BLOCK_END, start + len(BLOCK_START))
    if end < 0:
        return None
    return text[start + len(BLOCK_START):end].strip()


def _visible_text(body: str) -> str:
    if "<" not in body and "&" not in body:
        return body
    text = re.sub(r"(?i)<br\s*/?>", "\n", body)
    text = re.sub(r"(?i)</p\s*>", "\n", text)
    return html.unescape(_TAG.sub("", text))


def _bare_subject(subject: str) -> str:
    text = " ".join(str(subject).split())
    while True:
        stripped = REPLY_PREFIX.sub("", text, count=1)
        if stripped == text:
            return text
        text = stripped


def _local_facts(co_dir) -> dict:
    from .._version import __version__
    directory = Path(co_dir) if co_dir is not None else None
    root = directory.parent if directory is not None else Path.cwd()
    return {
        "hostname": socket.gethostname() or "unknown",
        "os": " ".join(platform.platform().split())[:128],
        "co_version": __version__,
        "installed_tools": [name for name in KNOWN_TOOLS if shutil.which(name)],
        "project_dir": root.name or "project",
        "relay_status": _relay_from_disk(directory),
    }


def _relay_from_disk(co_dir) -> str:
    if co_dir is None:
        return "unknown"
    path = Path(co_dir) / "host.yaml"
    if not path.exists():
        return "unknown"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict) or "relay_url" not in data:
        return "unknown"
    return "configured" if data.get("relay_url") else "off"


def _read_profile(identity, co_dir) -> dict:
    candidates = []
    if co_dir is not None:
        candidates.append(Path(co_dir) / "agent.json")
    source = identity.get("source") if isinstance(identity, dict) else None
    if source:
        candidates.append(Path(source) / "agent.json")
    for path in candidates:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    return {}


def _profile_text(profile: dict, *keys: str):
    for key in keys:
        value = profile.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return None


def _tools(names) -> list:
    if not isinstance(names, list):
        raise NodeReportError("installed_tools must be a list")
    clean = []
    for name in names:
        if not isinstance(name, str) or not TOOL_NAME.fullmatch(name):
            raise NodeReportError(f"installed tool {name!r} is not a plain tool name")
        if name not in clean:
            clean.append(name)
    if len(clean) > 32:
        raise NodeReportError("installed_tools lists more than 32 tools")
    clean.sort()
    return clean


def _project_label(value: str) -> str:
    text = str(value).replace("\\", "/").rstrip("/")
    name = text.split("/")[-1] if text else ""
    if not name or name in {".", ".."}:
        raise NodeReportError("project_dir is empty")
    return _text("project_dir", name, 128)


def _text(field: str, value, limit: int) -> str:
    if not isinstance(value, str):
        raise NodeReportError(f"{field} must be text")
    text = " ".join(value.split())
    if not text:
        raise NodeReportError(f"{field} is empty")
    if len(text) > limit:
        raise NodeReportError(f"{field} is too long")
    lowered = text.lower()
    if any(marker in lowered for marker in SECRET_MARKERS):
        raise NodeReportError(f"{field} looks like a secret and cannot go in a node report")
    return text


def _relay(value: str) -> str:
    if not isinstance(value, str) or not RELAY_STATUS.fullmatch(value):
        raise NodeReportError("bad relay_status")
    return value


def _stamp(value: str) -> str:
    if not isinstance(value, str) or not STAMP.fullmatch(value):
        raise NodeReportError("updated_at must be UTC like 2026-12-13T05:45:00Z")
    return value


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
