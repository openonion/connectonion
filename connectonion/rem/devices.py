"""This machine's own device page, from local facts only (#3506).

The reader has had a Devices place since #3453, and nothing wrote to it, so the
rail hid it (an empty category stays hidden on purpose, #3091). This is the
first producer: it writes `devices/<slug>.md` for the computer the notebook runs
on, from what the machine itself proves -- the agent identity in ~/.co (public
address only), the hostname, the platform, the notebook's root, the CLI
version. No model, no network.

Rules, so the list stays one the owner can trust:
- Evidence only. Every fact cites the source that proved it; a fact nothing
  proved says Unknown and why, and with no source naming the device there is
  no page at all.
- A revoked or lost device keeps its page and its status: this module never
  deletes a page and never moves an owner's `revoked`/`lost` back to `active`.
- Device pages are owner-private (`store_build._privacy_kind`): never in a
  public snapshot or a public query. The page holds the public address and
  never a key, a seed phrase or any other credential.
"""

import platform
import re
import shutil
import socket
import subprocess
from datetime import date
from pathlib import Path

from .files import Notebook

ENDED = ("revoked", "lost")
STATUS = re.compile(r"^- Status: (\w+)", re.M)


def _address(co_dir: Path) -> str:
    """The public address of the identity saved in co_dir; '' when there is none.

    Only the verify key is derived; the signing key and recovery phrase are not
    read into anything that is written."""
    key = co_dir / "keys" / "agent.key"
    if not key.is_file():
        return ""
    from nacl.signing import SigningKey
    return "0x" + bytes(SigningKey(key.read_bytes()).verify_key).hex()


def _kind() -> tuple[str, str]:
    """(kind, what proved it); ('', '') when nothing local says."""
    if Path("/.dockerenv").exists() or Path("/run/.containerenv").exists():
        return "container", "container marker file in /"
    if platform.system() == "Linux" and any(Path("/sys/class/power_supply").glob("BAT*")):
        return "laptop", "a battery under /sys/class/power_supply"
    if platform.system() == "Darwin" and shutil.which("pmset"):
        out = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True, timeout=5).stdout
        if "InternalBattery" in out:
            return "laptop", "pmset reports an internal battery"
    return "", ""


def local_facts(root: Path) -> dict:
    """What this machine proves about itself, each value beside its source."""
    from .._version import __version__
    from ..project import selected_identity_dir
    co_dir = selected_identity_dir()
    kind, kind_source = _kind()
    return {"host": socket.gethostname().strip(), "address": _address(co_dir), "identity": str(co_dir),
            "platform": f"{platform.system()} {platform.release()} ({platform.machine()})".strip(),
            "kind": kind, "kind_source": kind_source, "root": str(root), "version": __version__,
            "today": date.today().isoformat()}


def _existing(notebook: Notebook, facts: dict) -> str:
    """The page already written for this machine: same address, else same host with no address."""
    for record in notebook.list("devices"):
        text = notebook.read(record)
        if facts["address"] and f"- Address: {facts['address']} " in text:
            return record
        if (f"- Host: {facts['host']} [" in text and "- Address: Unknown" in text
                and "[1] hostname — socket.gethostname()" in text):
            return record
    return ""


def _slug(facts: dict) -> str:
    """The page sits beside this machine's policy file (`devices/<host>.policy.md`, rem/policy_own.py, #3542), under
    the same name: the hostname without the `.local` the network adds. Two names for one machine drew it twice in
    the Devices list, once as a page and once as a policy with no page."""
    name = re.sub(r"[^\w-]+", "-", facts["host"].strip().split(".")[0].lower()).strip("-")[:60] or "this-machine"
    return f"devices/{name}.md"


def page(facts: dict, status: str = "active") -> str:
    """The Markdown page. Sources: [1] hostname, [2] identity, [3] platform, [4] notebook, [5] CLI."""
    host = facts["host"] or "this machine"
    kind = f"{facts['kind']} [6]" if facts["kind"] else "Unknown (nothing on this machine says laptop, server or vm)"
    address = (f"{facts['address']} [2]" if facts["address"]
               else f"Unknown (no agent identity in {facts['identity']}; run co init)")
    host_line = f"{host} [1]" if facts["host"] else "Unknown (the hostname was empty)"
    sources = [f"[1] hostname — socket.gethostname() on this machine returned {host}" if facts["host"] else "",
               f"[2] identity — public key of {facts['identity']}/keys/agent.key" if facts["address"] else "",
               f"[3] platform — {facts['platform']}",
               f"[4] notebook — this notebook's root, {facts['root']}, is on this machine",
               f"[5] co — connectonion {facts['version']} wrote this page on {facts['today']}",
               f"[6] kind — {facts['kind_source']}" if facts["kind"] else ""]
    return "\n".join([
        f"# {host}", "",
        "## Facts",
        f"- Kind: {kind}",
        f"- Host: {host_line}",
        "- Location: Unknown (no local source says where this machine is)",
        "- Role: owner [4]",
        f"- Status: {status} [5]",
        f"- Last activity: {facts['today']} [5]",
        f"- Address: {address}",
        f"- Platform: {facts['platform']} [3]", "",
        "## What it is",
        f"The computer this notebook runs on: {facts['platform']} [3], with the notebook at {facts['root']} [4].", "",
        "## What it reads",
        "This notebook and the sources connected to it on this machine [4].", "",
        "## What may flow to it",
        "Its policy decides (the Policy section of this page); it is the owner's own machine [4].", "",
        "## Last activity",
        f"connectonion {facts['version']} ran here on {facts['today']} [5].", "",
        "## Sources",
        *[f"- {line}" for line in sources if line], ""])


def map_this_device(notebook: Notebook, facts: dict | None = None) -> dict:
    """Write or refresh this machine's page. {'record', 'written'}; record '' when nothing names the device."""
    facts = facts if facts is not None else local_facts(notebook.root)
    policies = _policy_files(notebook)
    record = _local_record(notebook, facts, set(notebook.list("devices")) | policies.keys(), policies)
    if not record:
        return {"record": "", "written": False}
    old = STATUS.search(notebook.read(record)) if notebook.exists(record) else None
    status = old[1] if old and old[1] in ENDED else "active"
    return {"record": record, "written": notebook.write(record, page(facts, status))}



def _local_record(notebook, facts, occupied, policies):
    if not facts.get("host") and not facts.get("address"):
        return ""
    existing = _existing(notebook, facts)
    record = _slug(facts)
    if existing:
        return existing
    if policies.get(record, {}).get("this_machine") and not notebook.exists(record):
        return record
    return _available(notebook, record, facts["address"] or facts["host"], occupied)


def _available(notebook, record, identity, occupied):
    """Find a stable flat page name without taking another device's name or policy."""
    from hashlib import sha256
    def available(name):
        if name in occupied:
            return False
        page = notebook.root / name
        policy = page.with_suffix(".policy.md")
        return not any(path.exists() or path.is_symlink() for path in (page, policy))

    if available(record):
        return record
    stem = record.removesuffix(".md")
    digest = sha256(identity.encode()).hexdigest()[:12]
    number = 1
    while True:
        suffix = digest if number == 1 else f"{digest}-{number}"
        candidate = f"{stem}-{suffix}.md"
        if available(candidate):
            return candidate
        number += 1


def _policy_files(notebook):
    from ..network.trust import nodes
    from .files import safe_path
    directory = safe_path(notebook.root, "devices")
    return {f"devices/{path.name.removesuffix(nodes.SUFFIX)}.md":
            nodes.parse_policy(path.read_text(encoding="utf-8"), source=str(path))[0]
            for path in sorted(directory.glob("*" + nodes.SUFFIX))
            if not path.name.startswith(".") and path.is_file() and not path.is_symlink()}


def _registered_target(config, target):
    """Use a registry's literal address only when user config leaves it direct.

    A legacy `ssh alias` stores the invocation, with no pin to its old endpoint.
    Resolving it now could transfer an existing policy to a different machine.
    """
    from ipaddress import ip_address
    from .ssh_devices import hostname
    if not isinstance(target, str) or any(c.isspace() for c in target):
        return None
    host = hostname(target.rsplit("@", 1)[-1])
    try:
        ip_address(host)
    except ValueError:
        return None
    coordinate = (host, 22)
    if host not in config.aliases and config.target(host) == coordinate:
        return coordinate
    return None


def _anchors(config, policies, registered, local_record, facts):
    """Pin any policy reuse to stored coordinates. Keep unresolved aliases separate."""
    from . import policy_own
    from .ssh_devices import endpoint, hostname
    index = {}

    def add(key, record):
        if key:
            index.setdefault(key, set()).add(record)

    if local_record and (host := hostname(facts["host"])):
        add((host, 22), local_record)
    for record, policy in policies.items():
        if policy.get("kind", "device") != "device":
            continue
        evidence = policy.get("ssh_discovery") or {}
        if saved := evidence.get("endpoint"):
            add(endpoint(saved), record)
        elif evidence:
            for alias in evidence.get("aliases", ()):
                add(alias, record)
        else:
            for reach in policy.get("reach", ()):
                if isinstance(reach, str) and reach.startswith("ssh "):
                    add(_registered_target(config, reach[4:]), record)
    for name, target in registered.items():
        slug = policy_own._slug(name)
        record = f"devices/{slug}.md"
        if slug and record != local_record and record not in policies:
            add(_registered_target(config, target), record)
    return index


def _discover(config, directory):
    """Collect aliases by statically equal endpoint, and leave unresolved aliases independent."""
    from .ssh_devices import known_hosts
    groups = {}
    for alias, spelling in config.aliases.items():
        target = config.target(alias)
        group = groups.setdefault(target or alias, {"target": target, "aliases": {}, "known": False})
        group["aliases"][alias] = spelling
    for target in known_hosts(directory):
        groups.setdefault(target, {"target": target, "aliases": {}, "known": False})["known"] = True
    return groups.values()


def _ssh_page(name, group):
    from .ssh_devices import label
    aliases, target = group["aliases"], group["target"]
    sources = []
    if aliases:
        sources.append(f"- [1] SSH config — literal Host {'aliases' if len(aliases) > 1 else 'alias'}: "
                       + ", ".join(aliases.values()))
    if group["known"]:
        sources.append(f"- [2] SSH known_hosts — named entry for {label(target)}")
    refs = (" [1]" if aliases else "") + (" [2]" if group["known"] else "")
    discovery = " · ".join(part for part, present in (("SSH config", aliases), ("Known host", group["known"])) if present)
    host = (f"{target[0]}{refs}" if target else "Unknown (SSH alias only)")
    return "\n".join([
        f"# {name}", "", "## Facts", "- Kind: Unknown", f"- Host: {host}",
        "- Location: Unknown", "- Role: Unknown", "- Status: Unknown", "- Last activity: Unknown",
        f"- Discovery source: {discovery}{refs}",
        *([f"- SSH endpoint: {label(target)}{refs}"] if target else []), "",
        "## What it is", f"Local SSH files name this device.{refs}", "",
        "## What it reads", "Unknown.", "",
        "## What may flow to it", "Review ownership and topic choices in Policy. Personal context asks first by default.",
        "", "## Sources", *sources, ""])


def map_devices(notebook: Notebook, *, dry_run=False, home: Path | None = None) -> list[dict]:
    """Plan or write the same private pages and policies. The caller holds the REM write lock."""
    from ..network.trust import nodes
    from . import policy_own
    from .ssh_devices import Config, label

    home = home if home is not None else Path.home()
    directory = home / ".ssh"
    config = Config(directory)
    policies = _policy_files(notebook)
    registered = policy_own.servers(home / ".co" / "servers.yaml")
    pages = set(notebook.list("devices"))
    reserved = {f"devices/{policy_own._slug(name)}.md" for name in registered}
    occupied = pages | policies.keys() | reserved | {"devices/agents.md", "devices/skill.md", "devices/claude.md"}
    facts = local_facts(notebook.root)
    local_record = _local_record(notebook, facts, occupied, policies)
    rows = []
    if local_record:
        rows.append(_map_local(notebook, local_record, facts, dry_run))
        occupied.add(local_record)
    anchors = _anchors(config, policies, registered, local_record, facts)
    for group in _discover(config, directory):
        target, names = group["target"], group["aliases"]
        name = next(iter(names.values())) if names else label(target)
        matches = anchors.get(target or next(iter(names)), set())
        if len(matches) > 1:
            rows.append({"name": name, "record": "", "written": False, "policy_written": False,
                         "ambiguous": sorted(matches), "source": "ssh"})
            continue
        record = next(iter(matches), "")
        if not record:
            record = _available(notebook, f"devices/{policy_own._slug(name) or 'ssh-device'}.md",
                                label(target) if target else name, occupied)
        if record != local_record:
            rows.append(_map_ssh(notebook, record, name, group, pages, policies, dry_run))
            occupied.add(record)
    if not dry_run:
        indexed = nodes.index(notebook.root)["nodes"]
        if any(row["policy_written"] or (row["record"] and row["record"][:-3] not in indexed) for row in rows):
            nodes.compile(notebook.root)
    return rows


def _map_local(notebook, record, facts, dry_run):
    from .policy_own import ensure_this_device
    old = STATUS.search(notebook.read(record)) if notebook.exists(record) else None
    status = old[1] if old and old[1] in ENDED else "active"
    body = page(facts, status)
    policy = notebook.root / (record[:-3] + ".policy.md")
    return {"record": record, "name": facts["host"] or "this machine", "source": "local",
            "written": (not notebook.exists(record) or notebook.read(record) != body) if dry_run
                       else notebook.write(record, body),
            "policy_written": not policy.exists() if dry_run
                              else ensure_this_device(notebook.root, record[:-3], facts["host"].split(".")[0])}


def _map_ssh(notebook, record, name, group, pages, policies, dry_run):
    from ..network.trust import nodes
    from .ssh_devices import label
    title = policies.get(record, {}).get("name") or name
    evidence = {"aliases": sorted(group["aliases"])}
    if group["target"]:
        evidence["endpoint"] = label(group["target"])
    policy_written = record not in policies
    written = record not in pages and not notebook.exists(record)
    if not dry_run:
        policy_written = nodes.ensure(notebook.root, record[:-3],
                                      {"kind": "device", "name": name, "ssh_discovery": evidence})
        if written:
            written = notebook.write(record, _ssh_page(title, group))
    return {"record": record, "name": title, "source": "ssh", "written": written, "policy_written": policy_written}
