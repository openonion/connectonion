"""Discover candidate devices without writing ownership or storage policy."""

from datetime import datetime, timedelta, timezone
import json
import re

from .. import address
from . import task_records
from .files import maintenance_lock
from .fleet_wire import ADDRESS, canonical

KIND = "co-device/1"
SIGNATURE = re.compile(r"[0-9a-f]{128}")
MAX_CARD_BYTES = 4096
MAX_PENDING_DEVICES = 10


def encode_card(keys, name, account, at):
    card = {"kind": KIND, "address": keys["address"], "name": name,
            "account": account, "seen": at.isoformat(timespec="seconds")}
    return json.dumps({"card": card, "signature": address.sign(keys, canonical(card)).hex()},
                      ensure_ascii=False)


def _decode(body, account, at):
    if not body or len(body) > MAX_CARD_BYTES:
        return None
    try:
        envelope = json.loads(body)
        card, signature = envelope["card"], envelope["signature"]
        if (set(envelope) != {"card", "signature"}
                or set(card) != {"kind", "address", "name", "account", "seen"}
                or not all(isinstance(value, str) for value in card.values())
                or card["kind"] != KIND or card["account"] != account
                or not ADDRESS.fullmatch(card["address"]) or not SIGNATURE.fullmatch(signature)
                or not (0 < len(card["name"]) <= 80) or not card["name"].isprintable()
                or not address.verify(card["address"], canonical(card), bytes.fromhex(signature))):
            return None
        seen = datetime.fromisoformat(card["seen"])
        if seen > at + timedelta(minutes=5):
            return None
        return {**card, "seen": seen}
    except (KeyError, TypeError, ValueError, RecursionError):
        return None


def _latest_cards(mailbox, account, at):
    cards, ignored = {}, 0
    for draft_id, body in mailbox.cards():
        card = _decode(body, account, at)
        if card is None:
            ignored += 1
            continue
        peer = card["address"]
        existing = cards.get(peer)
        if existing is None or (card["seen"], draft_id) > (existing["seen"], existing["draft_id"]):
            cards[peer] = {**card, "draft_id": draft_id}
    return cards, ignored


def _publish(mailbox, own, keys, name, account, at):
    if own and own["name"] == name and at - own["seen"] < timedelta(hours=12):
        return "unchanged"
    mailbox.save_card(own["draft_id"] if own else None, encode_card(keys, name, account, at))
    return "updated" if own else "created"


def _question(root, source, card):
    peer, name = card["address"], card["name"]
    item = task_records._question_record(
        f"New device: {name}", f"{name} ({peer}) appeared in your Gmail. Is it your device?",
        source, f"mailbox:gmail:{card['draft_id']}", ("是我的", "不是"),
    )
    task_records._save(root, item)
    return task_records.read(root, item["id"])


def _questions(root, local, cards):
    prefix = f"device-discovery:{local}:"
    known = {source: task for task in task_records.listing(root)
             for source in task["source"] if source.startswith(prefix)}
    room = MAX_PENDING_DEVICES - sum(task["status"] == "open" and bool(task["asking"])
                                     for task in known.values())
    devices, deferred = [], 0
    # Stable on repeated scans. A new card cannot displace an unanswered question.
    for peer, card in sorted(cards.items(), key=lambda item: (-item[1]["seen"].timestamp(), item[0])):
        source = prefix + peer
        task = known.get(source)
        if task is None:
            if room <= 0:
                deferred += 1
                continue
            task = _question(root, source, card)
            room -= 1
        devices.append({"address": peer, "name": card["name"], "task": task["id"], "status": task["status"],
                        "question": task["asking"]["text"] if task["asking"] and task["status"] == "open" else None})
    return devices, deferred


def scan(root, mailbox, keys, name, *, at=None):
    """Publish this identity and record any other device as a question."""
    at = datetime.now(timezone.utc) if at is None else at
    name = "".join(char for char in name if char.isprintable()).strip()[:80] or "ConnectOnion device"
    account = mailbox.account_id()
    local = keys["address"]
    with maintenance_lock(root, wait=10, operation="devices scan"):
        cards, ignored = _latest_cards(mailbox, account, at)
        published = _publish(mailbox, cards.pop(local, None), keys, name, account, at)
        devices, deferred = _questions(root, local, cards)
    return {"published": published, "local": {"address": local, "name": name},
            "ignored": ignored, "devices": devices, "deferred": deferred}
