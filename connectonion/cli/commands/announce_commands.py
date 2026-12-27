"""
Purpose: `co announce` — sign & send a publishable ANNOUNCE (profile + inlined SKILL.md bodies) to the relay.

LLM-Note:
  Dependencies: imports from [asyncio, json, pathlib, websockets, rich, connectonion.address, connectonion.network.announce] | imported by [cli/main.py via handle_announce()]
  Data flow:
    1. Read ~/.co/agent.json → load alias, bio, version, skills[]
    2. List all skills as metadata; inline body only when publish: true
    3. Allocate a monotonic signed profile revision under ~/.co/profile-publish-state/
    4. Build profile {alias, bio, version, attestation_version, revision, skills:[{name, description, body?}]}
    5. create_announce_message(..., profile=profile) — signs everything
    6. WS connect to the configured backend /ws/announce → send → persist accepted revision
  State/Effects: reads ~/.co/agent.json + ~/.co/skills/<name>/SKILL.md | writes the accepted publisher revision atomically | opens one outbound WS
  Integration: skills are listed by default; publish: true controls whether the body is public.
"""

import asyncio
import base64
import json
import re
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from rich.console import Console

from ... import address
from ...backend import backend_ws_url
from ...environment import global_config_dir
from ...network.announce import create_announce_message
from ...network.profile_freshness import next_revision, revision_lock, write_state

console = Console()

LOCAL_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")


def _revision_path(publisher: str) -> Path:
    return global_config_dir() / "profile-publish-state" / f"{publisher}.json"


def _load_profile() -> dict:
    path = global_config_dir() / "agent.json"
    if not path.exists():
        console.print(f"[red]No {path}. Run `co setup` first.[/red]")
        raise SystemExit(1)
    return json.loads(path.read_text(encoding="utf-8"))


def _build_listed_skills(profile: dict) -> list:
    skills_out = []
    for skill in profile.get("skills", []):
        name = skill["name"]
        if not isinstance(name, str) or not LOCAL_NAME_RE.fullmatch(name):
            raise ValueError("published skill name is not a safe local directory name")
        listed = {
            "name": name,
            "description": skill.get("description", ""),
        }
        if skill.get("publish"):
            body_path = global_config_dir() / "skills" / name / "SKILL.md"
            if body_path.parent.is_symlink():
                raise ValueError(f"{name}: published skill directory must be a regular directory")
            if body_path.exists():
                if body_path.is_symlink():
                    raise ValueError(f"{name}: published SKILL.md must be a regular file")
                listed["body"] = body_path.read_text(encoding="utf-8")
                if len(listed["body"].encode("utf-8")) > 50_000:
                    raise ValueError(f"{name}: published SKILL.md exceeds the relay's 50 KB limit")
                from .skills_commands import _is_secret

                files = {}
                for item in sorted(body_path.parent.rglob("*")):
                    if not item.is_file() or item == body_path:
                        continue
                    relative = item.relative_to(body_path.parent)
                    components = [body_path.parent.joinpath(*relative.parts[:i])
                                  for i in range(1, len(relative.parts) + 1)]
                    if any(part.is_symlink() or _is_secret(part) for part in components):
                        continue
                    if len(files) >= 32 or item.stat().st_size > 64_000:
                        raise ValueError(
                            f"{name} has too many or oversized companion files; "
                            "publish at most 32 files of 64 KB each"
                        )
                    files[relative.as_posix()] = base64.b64encode(item.read_bytes()).decode("ascii")
                if files:
                    listed["files"] = files
            else:
                console.print(f"[yellow]Listing {name} without body: {body_path} not found[/yellow]")
        skills_out.append(listed)
    return skills_out


def print_announce_summary(alias: str, skills: list) -> None:
    """How many skills were listed, how many carry a body, and which ones do.

    The names used to be all of them, printed straight after "N with public
    body". On this machine that read:

        Listing linkedin-thumbup without body: … not found
        ...
        skills: 39 listed, 19 with public body (co-install, …,
        linkedin-comment-draft, linkedin-comment-generate, linkedin-thumbup, …

    — the three the same command had just reported as missing, inside the list a
    reader takes to be the nineteen. The count was right; the names beside it
    were everything.

    A listed skill without a body is legitimate: it advertises something you have
    not published. So the total still says how many, and only the published ones
    are named.
    """
    published = [s["name"] for s in skills if "body" in s]
    console.print(f"  skills: {len(skills)} listed, {len(published)} with public body" + (
        f" ({', '.join(published)})" if published else ""
    ))


def _announce_ws_url(relay_url: str) -> str:
    """Return the concrete /ws/announce URL for a base or endpoint relay URL."""
    url = relay_url.replace("https://", "wss://", 1).replace("http://", "ws://", 1).rstrip("/")
    if url.endswith("/ws/announce"):
        return url
    return url + "/ws/announce"


async def _send(message: dict, relay_url: str) -> None:
    import websockets
    ws_url = _announce_ws_url(relay_url)
    async with websockets.connect(ws_url) as ws:
        await ws.send(json.dumps(message))
        try:
            reply = await asyncio.wait_for(ws.recv(), timeout=3.0)
        except asyncio.TimeoutError:
            console.print("[red]Relay did not acknowledge announce.[/red]")
            raise SystemExit(1)

        parsed = json.loads(reply)
        if parsed.get("type") == "ERROR":
            console.print(f"[red]Relay rejected announce: {parsed.get('error')}[/red]")
            raise SystemExit(1)
        if parsed.get("type") != "ANNOUNCE_OK":
            console.print(f"[red]Unexpected relay response: {parsed.get('type')}[/red]")
            raise SystemExit(1)


def handle_announce(relay: Optional[str] = None, dry_run: bool = False):
    """Publish ~/.co/agent.json + selected SKILL.md bodies to the relay."""
    profile_file = _load_profile()
    addr_data = address.load(global_config_dir())

    state_path = _revision_path(addr_data["address"])
    with revision_lock(state_path):
        revision = next_revision(state_path)
        skills = _build_listed_skills(profile_file)
        profile = {
            "alias": profile_file.get("alias"),
            "bio": profile_file.get("bio", ""),
            "version": profile_file.get("version", "v0.1.0"),
            "attestation_version": "profile-v2",
            "revision": revision,
            "skills": skills,
        }
        if any("files" in skill for skill in skills):
            if len(json.dumps(profile).encode("utf-8")) > 500_000:
                raise ValueError("Published skill files exceed the relay's 500 KB profile limit")
        summary = profile_file.get("bio") or f"Agent {profile['alias']}"

        relay_url = relay or backend_ws_url()
        message = create_announce_message(
            address_data=addr_data,
            summary=summary[:1000],
            endpoints=[],
            relay=relay_url,
            profile=profile,
        )

        # Relay URLs can include credentials, signed paths and query tokens.
        parts = urlsplit(relay_url)
        relay_origin = f"{parts.scheme}://{parts.netloc.rsplit('@', 1)[-1]}"
        console.print(f"[cyan]Announcing[/cyan] {addr_data['address']} → {relay_origin}")
        console.print(f"  alias:  {profile['alias']}")
        console.print(f"  revision: {revision}")
        print_announce_summary(profile['alias'], skills)

        if dry_run:
            console.print_json(data=message)
            return

        from websockets.exceptions import WebSocketException
        try:
            asyncio.run(_send(message, relay_url))
        except (OSError, WebSocketException):
            console.print(f"[red]Could not reach the relay at {relay_origin}.[/red] "
                          "Check your connection, then run co announce again.")
            raise SystemExit(1) from None
        write_state(state_path, revision)
    console.print("[green]✓ Announced.[/green]")
