"""
Purpose: `co whatsapp lookup`, `co whatsapp contacts add|ls|rm` (#2964), `co whatsapp group ls` (#3419) and `co whatsapp download` (#2853)
LLM-Note:
  Dependencies: imports from [json, sys, inbox/whatsapp_contacts.py, cli/commands/listen_commands.py (_configured, _full_id, errors), command_tips] | imported by [cli/main.py (the whatsapp group)] | tested by [tests/unit/test_whatsapp_contacts.py]
  Data flow: lookup → phone_digits() for each number → WhatsApp.lookup() through the listener's outbox → one JSON object per number on stdout | contacts add/rm → contacts.json | contacts ls → one line per contact
  State/Effects: lookup asks WhatsApp's servers and sends nothing to the person | contacts touch only <inbox>/whatsapp/contacts.json
  Integration: exit 0 every number is on WhatsApp, 4 at least one is not, 2 a number that is not a number, 1 the listener could not answer, 3 the listener cannot start
  Errors: a refusal is one sentence on stderr ending in the next command
"""

import json
import sys
from typing import List, Optional

from ...inbox.whatsapp_contacts import add_contact, phone_digits, read_contacts, remove_contact
from .command_tips import print_tip
from .listen_commands import _configured, _full_id, _refused, errors

EXIT_NOT_ON_WHATSAPP = 4


def _digits_or_exit(phones: List[str], country: Optional[str]) -> List[str]:
    try:
        return [phone_digits(phone, country) for phone in phones]
    except ValueError as exc:
        errors.print(str(exc), style="red")
        sys.exit(2)


def handle_lookup(phones: List[str], country: Optional[str] = None) -> None:
    """One JSON line per number; exit 4 when any of them has no WhatsApp account."""
    digits = _digits_or_exit(phones, country)
    p = _configured("whatsapp", sends=True)
    try:
        results = p.lookup(digits)
    except RuntimeError as exc:
        _refused("whatsapp", exc)
    for result in results:
        print(json.dumps(result, ensure_ascii=False))
    absent = [r["phone"] for r in results if not r["on_whatsapp"]]
    if absent:
        errors.print(f"not on WhatsApp: {', '.join(absent)}. Nothing was sent to anyone.", style="yellow")
        sys.exit(EXIT_NOT_ON_WHATSAPP)
    print_tip(f'Next: co whatsapp contacts add {results[0]["jid"]} --name "<their name>"')


def handle_contacts_add(target: str, name: str, note: str = "", country: Optional[str] = None) -> None:
    try:
        contact = add_contact(target, name, note=note, country=country)
    except ValueError as exc:
        errors.print(str(exc), style="red")
        sys.exit(2)
    print(f"{contact['jid']}\t{contact['name']}")
    print_tip(f'Next: co whatsapp send "{contact["name"]}" "<text>"')


def handle_contacts_ls() -> None:
    contacts = read_contacts()
    if not contacts:
        errors.print("no saved contacts.", style="dim")
        print_tip('Next: co whatsapp contacts add +61412345678 --name "Alex Example"')
        return
    for contact in sorted(contacts.values(), key=lambda c: c["name"].casefold()):
        print(f"{contact['jid']}\t{contact['name']}\t{contact.get('note', '')}")


def handle_contacts_rm(which: str) -> None:
    removed = remove_contact(which)
    if removed is None:
        errors.print(f"no saved contact {which!r}. Next: co whatsapp contacts ls", style="red")
        sys.exit(1)
    print(f"{removed['jid']}\t{removed['name']}")


GROUP_NAMES = "group-names.json"


def _remember_group_names(groups: list) -> None:
    """Keep the names `group ls` just read, so `chats` can show them offline (#2971)."""
    from ...inbox.store import Inbox
    path = Inbox("whatsapp").root / GROUP_NAMES
    path.write_text(json.dumps({g["chat"]: g["name"] for g in groups}, ensure_ascii=False), encoding="utf-8")


def group_names() -> dict:
    """Group id → name as `group ls` last saw them; empty until it has run."""
    from ...inbox.store import Inbox
    path = Inbox("whatsapp").root / GROUP_NAMES
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def handle_group_ls(search: str = "", as_json: bool = False) -> None:
    """The groups this account is in, one per line: chat id, member count, name (#3419)."""
    p = _configured("whatsapp", sends=True)
    try:
        groups = p.groups()
    except RuntimeError as exc:
        _refused("whatsapp", exc)
    _remember_group_names(groups)
    want = search.strip().casefold()
    shown = [g for g in groups if want in g["name"].casefold()]
    for group in shown:
        if as_json:
            print(json.dumps(group, ensure_ascii=False))
        else:
            print(f"{group['chat']}\t{group['members']}\t{group['name']}")
    if not shown:
        what = f"no group named like {search!r}" if search else "this account is in no groups"
        errors.print(f"{what}. It can only send to groups it is in. Next: co whatsapp group ls", style="dim")
        return
    if not as_json:
        # --json output is one object per line for a parser; a Next line there breaks it.
        print_tip(f'Next: co whatsapp send "{shown[0]["name"]}" "<text>"')


EXIT_GONE = 4


def parse_size(text: str) -> int:
    """`500M`, `2G` or a number of bytes."""
    units = {"K": 1024, "M": 1024 ** 2, "G": 1024 ** 3}
    text = text.strip().upper().rstrip("B")
    try:
        if text and text[-1] in units:
            return int(float(text[:-1]) * units[text[-1]])
        return int(text)
    except ValueError:
        raise ValueError(f"--max-size takes a size like 500M or 2G, not {text!r}") from None


def handle_download(message_id: str, to: Optional[str] = None, max_size: Optional[str] = None) -> None:
    """Fetch a stored message's media again. Prints the path it was saved to.

    Streams to disk, so a document of a gigabyte or more (how people send an
    uncompressed video) arrives without being held in memory (#3079)."""
    from pathlib import Path

    from ...inbox import Inbox
    from ...inbox.whatsapp import MEDIA_KINDS, _media_suffix
    from ...inbox.whatsapp_media import MAX_STREAMED, MediaError, MediaGone, download_to

    try:
        limit = parse_size(max_size) if max_size else MAX_STREAMED
    except ValueError as exc:
        errors.print(str(exc), style="red")
        sys.exit(2)
    inbox = Inbox("whatsapp")
    message_id = _full_id("whatsapp", inbox, message_id)
    message = inbox.lookup(message_id)
    if message is None:
        errors.print(f"no message {message_id} in {inbox.received}. Next: co whatsapp log", style="red")
        sys.exit(1)
    ref = next((a for a in message.attachments or [] if a.get("direct_path")), None)
    if ref is None:
        _no_reference(message, MEDIA_KINDS)
    folder = Path(to) if to else inbox.root / "media"
    folder.mkdir(parents=True, exist_ok=True)
    safe = "".join(ch if ch.isalnum() or ch in "_.-" else "_" for ch in message.id)
    target = folder / f"{safe}{_media_suffix(ref['kind'], ref.get('file_name', ''), ref.get('mime', ''))}"
    shown = [0]

    def progress(done: int, total: int) -> None:
        # One line per 100 MB, and only for files big enough to wait on.
        if total >= 100 * 1024 * 1024 and done - shown[0] >= 100 * 1024 * 1024:
            shown[0] = done
            errors.print(f"  {done // (1024 * 1024)} of {total // (1024 * 1024)} MB", style="dim")

    try:
        download_to(ref, target, max_bytes=limit, progress=progress)
    except MediaGone as exc:
        errors.print(f"{exc}. Nothing was saved.", style="red")
        sys.exit(EXIT_GONE)
    except MediaError as exc:
        _refused("whatsapp", exc)
    print(target)


def _no_reference(message, media_kinds) -> None:
    """Exit 1, saying whether the message has no media or only no stored keys."""
    if message.kind in media_kinds:
        errors.print(f"{message.id} is a {message.kind} that arrived before its keys were kept for a later "
                     "download, so it cannot be fetched again. Next: co whatsapp log", style="red")
    else:
        errors.print(f"{message.id} has no media to download (kind: {message.kind}). "
                     "Next: co whatsapp log", style="red")
    sys.exit(1)
