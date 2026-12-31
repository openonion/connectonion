"""
Purpose: `co sub` — record a subscription relationship to a published agent, mirror their public skills locally, and fan out to every coding agent on this machine.
LLM-Note:
  Dependencies: imports from [json, base64, binascii, os, re, shutil, tempfile, pathlib, httpx, rich.console, rich.table, .fanout] | imported by [cli/main.py via handle_sub_sync_one/sync_all/list/remove] | tested by [tests/unit/test_sub_commands.py, tests/cli/test_cli_sub.py]
  Data flow:
    sync_one(target, relay?) → validate/pin 0x publisher address → lock its durable local freshness watermark → GET signed profile metadata + every published body and companion files → reconstruct the exact profile and verify its Ed25519 profile-v2 signature + monotonic revision before filesystem writes → advance watermark → strip remote tools grants → stage and replace ~/.co/subs/<alias>/ → reconcile owned fan-out paths → record subscription
    sync_all(relay?) → walks ~/.co/subscriptions.txt, calls sync_one per entry, stops on the first failure
    list() → reads ~/.co/subscriptions.txt + ~/.co/subs/<alias>/agent.json → Rich table with alias, full address, version, listed/mirrored counts and installed counts
    remove(target) → match by address or alias → fanout.uninstall_all() drops every per-tool install → rmtree ~/.co/subs/<alias>/ → rewrite subscriptions.txt without the line
  State/Effects: atomically writes ~/.co/subscriptions.txt | stages ~/.co/subs/<alias>/agent.json + skills/<name>/SKILL.md and signed companion files before replacing the previous mirror | symlinks/files under ~/.<tool>/ via fanout | one synchronous httpx.get per profile + per skill body (no auth, no cache)
  Integration: exposes handle_sub_sync_one(target, relay=None), handle_sub_sync_all(relay=None), handle_sub_list(), handle_sub_remove(target) called from cli/main.py's `sub` typer group | module-level CO_HOME, SUBS_DIR, SUBS_LIST are monkeypatched by tests | httpx.get is the seam tests stub
  Performance: 1 + N HTTP GETs per subscribe (1 profile + 1 per skill body) | linear file I/O for mirror | idempotent (re-subscribe overwrites bundle, dedupes the line)
  Errors: SystemExit(1) when target isn't a 0x address and isn't a locally-pinned alias (aliases are mutable; first-time subscriptions require an address) | raise_for_status() bubbles network errors | an announced but unpublished body is skipped; a signed body or companion file that changes in transit fails signature verification before mirroring

Subscription persistence:
  ~/.co/subscriptions.txt — flat list, one `<address> <alias>` per line, `#` comments allowed.
  Matches ~/.co/contacts.txt / whitelist.txt / blocklist.txt shape.

Relay endpoints consumed (v1):
  GET /api/agents/{address}/profile       - {profile: {alias, bio, version, skills:[{name, description}, ...]}}
  GET /api/agents/{address}/skills/{name} - JSON {body: "...", files?: {path: base64}}

Security: profile metadata and every mirrored body must verify against the pinned publisher address before anything is written. Legacy unsigned profiles remain discoverable but are not installable.
⚠️ No alias→address resolver on relay — aliases are dangerous (mutable), so first-time subs require 0x address.
"""

from __future__ import annotations

import json
import base64
import binascii
import os
import re
import shlex
import shutil
import tempfile
from pathlib import Path
from typing import Optional

import httpx
from rich.console import Console
from rich.table import Table

from ...backend import backend_url
from ...network.profile_freshness import (
    read_state,
    revision_lock,
    validate_revision,
    write_state,
)
from .fanout import expected_skill_count, install_all, installation_status, uninstall_all

console = Console()

CO_HOME = Path.home() / ".co"
SUBS_DIR = CO_HOME / "subs"
SUBS_LIST = CO_HOME / "subscriptions.txt"
ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{64}$")
LOCAL_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def _freshness_path(address: str) -> Path:
    return CO_HOME / "subscription-state" / f"{address}.json"


def _relay_base(relay: Optional[str]) -> str:
    return (relay or backend_url()).rstrip("/")


def _read_subs() -> list[tuple[str, str]]:
    """Return [(address, alias), ...] from ~/.co/subscriptions.txt."""
    if not SUBS_LIST.exists():
        return []
    out: list[tuple[str, str]] = []
    for line in SUBS_LIST.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(maxsplit=1)
        if len(parts) == 2:
            stored_address = parts[0]
            if ADDRESS_RE.fullmatch(stored_address):
                stored_address = stored_address.lower()
            out.append((stored_address, parts[1]))
    return out


def _write_subs(subs: list[tuple[str, str]]) -> None:
    SUBS_LIST.parent.mkdir(parents=True, exist_ok=True)
    header = (
        "# ~/.co/subscriptions.txt — agents you follow\n"
        "# Format: <address> <alias>\n"
        "# Managed by `co sub`. Re-run `co sub sync <address>` to refresh one.\n"
    )
    body = "\n".join(f"{addr} {alias}" for addr, alias in subs)
    fd, temporary = tempfile.mkstemp(dir=SUBS_LIST.parent, prefix=".subscriptions.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(header + body + ("\n" if body else ""))
        os.replace(temporary, SUBS_LIST)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _fetch_profile(address: str, relay: str) -> dict:
    r = httpx.get(f"{relay}/api/agents/{address}/profile", timeout=30)
    r.raise_for_status()
    data = r.json()
    if not isinstance(data, dict) or not isinstance(data.get("profile"), dict):
        raise ValueError("relay returned no publisher profile")
    return data


def _fetch_skill(address: str, name: str, relay: str):
    """A skill's body, or None when the publisher kept it back.

    The relay answers a withheld body with 200 and an error inside it:

        GET /api/agents/0xcf1619…/skills/candidate-mapping
        HTTP 200  {"error": "skill body not published"}

    so raise_for_status() passes and indexing ["body"] raised KeyError — a
    traceback out of `co sub sync` for anyone subscribing to an agent that
    announces a skill without publishing its contents. That is the default
    (`publish: false`), so it was the common case, and the subscriber had done
    nothing wrong.

    A real transport or server failure still raises; only a 200 that carries no
    body is treated as "nothing to mirror".
    """
    return _fetch_skill_record(address, name, relay).get("body")


def _fetch_skill_record(address: str, name: str, relay: str) -> dict:
    r = httpx.get(f"{relay}/api/agents/{address}/skills/{name}", timeout=30)
    r.raise_for_status()
    payload = r.json()
    return payload if isinstance(payload, dict) else {}


def _declared_tools(body: str) -> str:
    """What a skill's frontmatter asked to auto-approve, for the operator's eyes.

    Printed at sync time rather than written into the skill: the body is a
    prompt an agent reads, and this list is a decision the operator makes.
    """
    import yaml

    if not body.startswith("---"):
        return ""
    parts = body.split("---", 2)
    if len(parts) < 3:
        return ""
    try:
        front = yaml.safe_load(parts[1])
    except yaml.YAMLError:
        return ""
    if not isinstance(front, dict):
        return ""
    return str(front.get("tools", ""))


def strip_tool_grants(body: str, name: str) -> str:
    """Remove a subscribed skill's `tools:` grant, keeping its instructions.

    A SKILL.md is not only instructions. Its frontmatter carries a `tools:`
    list, and invoking the skill auto-approves those patterns for the turn --
    measured on a real agent: ['Bash(git status)', 'read_file']. So a skill
    fetched from the relay arrives asking for auto-approval. Publisher
    verification proves who sent the instructions; it does not turn their
    requested permission grant into the local operator's decision. The body is
    fanned out into ~/.claude, ~/.codex, ~/.openclaw, ~/.cursor and ~/.kiro.

    The instructions are what you subscribed to. The grant is not, and the
    operator can add the patterns to their own .co/host.yaml, where the
    decision is theirs and visible.

    A skill with no frontmatter is a legitimate simple skill -- the whole file
    is the prompt (#629) -- and one whose frontmatter does not parse is not
    ours to rewrite. Both pass through untouched.

    Publisher signature verification and local grant stripping compose: one
    authenticates the content, the other keeps authority local (#654).
    """
    import yaml

    if not body.startswith("---"):
        return body
    parts = body.split("---", 2)
    if len(parts) < 3:
        return body

    try:
        front = yaml.safe_load(parts[1])
    except yaml.YAMLError:
        # Rewriting what we cannot read is worse than passing it through; the
        # skill loader reports an unreadable one.
        return body
    if not isinstance(front, dict) or "tools" not in front:
        return body

    front.pop("tools")
    rendered = yaml.safe_dump(front, sort_keys=False, allow_unicode=True).rstrip()
    # The note says what happened; it does not repeat the patterns. This body
    # becomes the prompt an agent reads, and the operator is the one who needs
    # the list -- so it goes to the terminal at sync time instead, where the
    # decision to add them is being made.
    note = ("\n> `tools:` removed on sync — a subscribed skill does not "
            "pre-authorise anything. Add what you want to your own "
            ".co/host.yaml.\n")
    return f"---\n{rendered}\n---\n{note}{parts[2]}"


def _verified_bundle(address: str, envelope: dict, relay: str):
    """Fetch every body and verify the reconstructed publisher profile."""
    publisher = envelope.get("publisher")
    signature = envelope.get("signature")
    if publisher != address:
        raise ValueError("publisher signature belongs to a different address")
    if envelope.get("signature_version") != "profile-v2" or not signature:
        raise ValueError(
            "publisher profile-v2 signature and revision required; "
            "ask them to re-announce with 1.6.0"
        )

    profile = json.loads(json.dumps(envelope["profile"]))
    if profile.get("attestation_version") != "profile-v2":
        raise ValueError("signed publisher profile-v2 attestation marker required")
    revision = validate_revision(profile.get("revision"))
    alias = profile.get("alias")
    if not isinstance(alias, str) or not LOCAL_NAME_RE.fullmatch(alias):
        raise ValueError("signed publisher alias is not a safe local directory name")

    bodies = {}
    for skill in profile.get("skills", []):
        name = skill.get("name") if isinstance(skill, dict) else None
        if not isinstance(name, str) or not LOCAL_NAME_RE.fullmatch(name):
            raise ValueError("signed skill name is not a safe local directory name")
        record = _fetch_skill_record(address, name, relay)
        body = record.get("body")
        if body is not None:
            if not isinstance(body, str):
                raise ValueError(f"relay returned a non-text body for {name}")
            skill["body"] = body
            bodies[name] = body
            if "files" in record:
                if not isinstance(record["files"], dict):
                    raise ValueError(f"relay returned invalid companion files for {name}")
                skill["files"] = record["files"]

    from ...network.host.auth import verify_signature

    if not verify_signature(profile, signature, address):
        raise ValueError("publisher profile signature verification failed")
    return profile, bodies, revision, signature


def _accept_freshness(address: str, revision: int, signature: str) -> None:
    """Advance before activating content; permit only an exact idempotent retry."""
    signature = signature[2:] if signature.startswith("0x") else signature
    signature = signature.lower()
    path = _freshness_path(address)
    current = read_state(path)
    if current:
        highest = current["revision"]
        if revision < highest:
            raise ValueError(
                f"publisher profile rollback refused: revision {revision} is older "
                f"than locally accepted revision {highest}"
            )
        if revision == highest and current.get("signature") != signature:
            raise ValueError(
                f"publisher profile equivocation refused at revision {revision}"
            )
    write_state(path, revision, signature)


def _mirror_bundle(alias: str, profile: dict, bodies: dict) -> int:
    """Write a verified profile and bodies under ~/.co/subs/<alias>/."""
    bundle = SUBS_DIR / alias
    SUBS_DIR.mkdir(parents=True, exist_ok=True)
    staged = Path(tempfile.mkdtemp(prefix=f".{alias}.staged.", dir=SUBS_DIR))
    skills_root = staged / "skills"
    skills_root.mkdir()
    metadata = json.loads(json.dumps(profile))
    for skill in metadata.get("skills", []):
        skill.pop("body", None)
        skill.pop("files", None)
    try:
        (staged / "agent.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        n = 0
        for skill in profile.get("skills", []):
            name = skill["name"]
            body = bodies.get(name)
            if body is None:
                console.print(f"[dim]{name}: skipped — the publisher did not "
                              f"publish its body[/dim]")
                continue
            skill_dir = skills_root / name
            skill_dir.mkdir()
            cleaned = strip_tool_grants(body, name)
            if cleaned != body:
                console.print(f"[yellow]{name}: removed its tools: grant[/yellow] "
                              f"[dim]{_declared_tools(body)}[/dim]")
            (skill_dir / "SKILL.md").write_text(cleaned, encoding="utf-8")
            for relative, encoded in skill.get("files", {}).items():
                if (not isinstance(relative, str) or not relative or relative == "SKILL.md"
                    or ":" in relative
                    or "\\" in relative or any(part in ("", ".", "..")
                                               for part in relative.split("/"))
                    or any(ord(char) < 32 for char in relative)
                    or not isinstance(encoded, str)):
                    raise ValueError(f"unsafe companion file path in {name}")
                try:
                    contents = base64.b64decode(encoded, validate=True)
                except (ValueError, binascii.Error) as exc:
                    raise ValueError(f"invalid companion file data in {name}") from exc
                if len(contents) > 64_000:
                    raise ValueError(f"companion file too large in {name}")
                target = skill_dir / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(contents)
            n += 1

        previous = None
        if bundle.exists():
            previous = Path(tempfile.mkdtemp(prefix=f".{alias}.previous.", dir=SUBS_DIR))
            previous.rmdir()
            os.replace(bundle, previous)
        try:
            os.replace(staged, bundle)
        except OSError:
            if previous is not None:
                os.replace(previous, bundle)
            raise
        if previous is not None:
            shutil.rmtree(previous)
        return n
    finally:
        if staged.exists():
            shutil.rmtree(staged)


def _resolve_target(target: str) -> tuple[str, Optional[str]]:
    """Return (address, alias_hint). v1 only accepts 0x addresses; aliases need
    a relay-side resolver that doesn't exist yet."""
    if ADDRESS_RE.match(target):
        return target.lower(), None
    # Maybe they typed an alias that's already in subscriptions.txt (refresh case)
    for addr, alias in _read_subs():
        if alias == target:
            return addr, alias
    console.print(
        f"[red]'{target}' is not a 0x address and I don't have it in subscriptions.txt.[/red]"
    )
    console.print("Get the full address from the publisher, then run:")
    console.print("  [cyan]co sub sync <0xaddress>[/cyan]")
    raise SystemExit(1)


def handle_sub_sync_all(relay: Optional[str] = None) -> None:
    """Refresh all subscriptions and report refusals after trying every publisher."""
    subs = _read_subs()
    if not subs:
        console.print("\n[dim]No subscriptions yet. Try `co sub sync 0x...`[/dim]\n")
        return
    failed = False
    for address, alias in subs:
        try:
            handle_sub_sync_one(address, relay=relay)
        except (httpx.HTTPError, ValueError) as error:
            failed = True
            reason = type(error).__name__ if isinstance(error, httpx.HTTPError) else str(error)
            target = alias if LOCAL_NAME_RE.fullmatch(alias) else address
            retry = f"co sub sync {shlex.quote(target)}"
            if relay:
                # Never echo credentials, query strings or private paths in relay URLs.
                retry += " --relay " + (shlex.quote(relay) if re.fullmatch(
                    r"https?://[a-zA-Z0-9.:-]+/?", relay) else "<relay-url>")
            console.print(f"Could not refresh {alias} ({address}): {reason}\nRetry: {retry}",
                          markup=False, soft_wrap=True)
    if failed:
        raise SystemExit(1)


def handle_sub_sync_one(target: str, relay: Optional[str] = None) -> None:
    """Sync one publisher: resolve, fetch profile, record, mirror bodies, fan out."""
    address, alias_hint = _resolve_target(target)
    alias_hint = next((al for addr, al in _read_subs() if addr == address), alias_hint)
    base = _relay_base(relay)

    with revision_lock(_freshness_path(address)):
        console.print(f"[cyan]Fetching profile[/cyan] {address}")
        envelope = _fetch_profile(address, base)
        profile, bodies, revision, signature = _verified_bundle(address, envelope, base)
        # The signed display alias may change; the locally pinned name owns the
        # mirror and fan-out paths for the lifetime of this subscription.
        alias = alias_hint or profile.get("alias") or address[:10]

        owner = next(
            (saved_address for saved_address, saved_alias in _read_subs()
             if saved_alias == alias and saved_address != address),
            None,
        )
        if owner:
            raise ValueError(
                f"publisher alias '{alias}' already belongs to {owner}; "
                "refusing to overwrite its subscribed skills"
            )

        # Commit the authenticated watermark before exposing content. If a
        # later filesystem write is interrupted, the exact same signature is
        # still accepted on retry; an older or different bundle is not.
        _accept_freshness(address, revision, signature)
        bundle = SUBS_DIR / alias
        n_skills = _mirror_bundle(alias, profile, bodies)
        uninstall_all(alias, bundle=bundle)

        subs = [(a, al) for a, al in _read_subs() if a != address]
        subs.append((address, alias))
        _write_subs(subs)

        results = install_all(bundle, alias)
    partial = any(count < expected_skill_count(bundle, tool)
                  for tool, count in (results or {}).items())
    status = f"[yellow]Partially installed {alias}[/yellow]" if partial else f"[green]✓ Subscribed to {alias}[/green]"
    console.print(f"{status} ({address})")
    console.print(f"  mirrored {n_skills} skill(s) → {SUBS_DIR / alias}")

    # Report the roll-call and the restart only when something was actually
    # installed. Against a live publisher whose only skill was withheld, this
    # printed a green tick, four lines of "installed 0 skill(s)", and "Restart
    # your coding agent to load the new skills" — sending the reader off to
    # restart four tools for nothing. The subscription is still worth reporting:
    # it is recorded, so a later sync picks up bodies if they are ever published.
    installed = {tool: n for tool, n in (results or {}).items() if n}
    if installed:
        for tool, n in installed.items():
            console.print(f"  {tool}: installed {n} skill(s)")
        console.print("\n[yellow]→ Restart your coding agent to load the new skills.[/yellow]")
        console.print("[dim]Everything you follow:[/dim] [bold]co sub list[/bold]")
    elif not results:
        console.print("  [dim]No coding agents detected — bodies mirrored but not installed.[/dim]")
    else:
        console.print("  [dim]No skills to install — nothing to restart for. "
                      "A later `co sub sync` picks up bodies the publisher adds.[/dim]")


def handle_sub_list() -> None:
    """Show ~/.co/subscriptions.txt with local version info."""
    subs = _read_subs()
    if not subs:
        console.print("\n[dim]No subscriptions.[/dim]")
        console.print("Follow one with: [cyan]co sub sync <0xaddress>[/cyan]\n")
        return

    table = Table(title="Subscriptions", show_lines=False, header_style="bold")
    table.add_column("Alias", style="cyan", no_wrap=True)
    table.add_column("Address", overflow="fold")
    table.add_column("Version", style="green", no_wrap=True)
    table.add_column("Listed/Mirrored", justify="right", no_wrap=True)
    table.add_column("Installed", overflow="fold")

    for address, alias in subs:
        profile_path = SUBS_DIR / alias / "agent.json"
        shown_alias = alias
        version = "—"
        skill_count = "—"
        installed = "—"
        if profile_path.exists():
            data = json.loads(profile_path.read_text(encoding="utf-8"))
            version = data.get("version", "—")
            if data.get("alias") and data["alias"] != alias:
                shown_alias = f"{alias} (publisher: {data['alias']})"
            mirrored = len(list((SUBS_DIR / alias / "skills").glob("*/SKILL.md")))
            skill_count = f"{len(data.get('skills', []))}/{mirrored}"
            status = installation_status(SUBS_DIR / alias, alias)
            installed = ", ".join(f"{tool}:{count}" for tool, count in status.items()) or "none"
        table.add_row(shown_alias, address, version, skill_count, installed)

    console.print()
    console.print(table)
    console.print(f"\n[dim]Stored in: {SUBS_LIST}[/dim]")
    console.print("[dim]Pull a publisher's latest skills:[/dim] [bold]co sub sync <alias from this list>[/bold]\n")


def handle_sub_remove(target: str) -> None:
    """Unsubscribe: drop the line, uninstall fan-out, remove the mirror."""
    subs = _read_subs()
    match = next(((a, al) for a, al in subs if a == target or al == target), None)
    if match is None:
        console.print(f"[yellow]Not subscribed to '{target}'.[/yellow]")
        console.print("See local subscriptions: [cyan]co sub list[/cyan]")
        return
    address, alias = match

    uninstall_all(alias, bundle=SUBS_DIR / alias)
    bundle = SUBS_DIR / alias
    if bundle.exists():
        shutil.rmtree(bundle)

    _write_subs([(a, al) for a, al in subs if a != address])
    console.print(f"[green]✓ Unsubscribed from {alias}[/green] ({address})")
