"""Signed, account-bound discovery. Only approved or pinned keys can propagate decisions."""

from datetime import datetime, timedelta, timezone
import json
import re

from .. import address
from . import device_ownership as ownership, task_questions, task_records
from .files import RemError, maintenance_lock
from .fleet_wire import ADDRESS, canonical

KIND = "co-device/1"
SIGNATURE = re.compile(r"[0-9a-f]{128}")
MAX_CARD_BYTES = 4096
MAX_PENDING_DEVICES = 10


def encode_card(keys, name, account, at, *, seq=1, mine=(), not_mine=()):
    card = {"kind": KIND, "address": keys["address"], "name": name,
            "account": account, "seen": at.isoformat(timespec="seconds"),
            "seq": seq, "mine": sorted(mine), "not_mine": sorted(not_mine)}
    return json.dumps({"card": card, "signature": address.sign(keys, canonical(card)).hex()},
                      ensure_ascii=False)


def _decode(body, account, at):
    if not isinstance(body, str) or len(body.encode("utf-8", "replace")) > MAX_CARD_BYTES:
        return None
    try:
        envelope = json.loads(body)
        card, signature = envelope["card"], envelope["signature"]
        base = {"kind", "address", "name", "account", "seen"}
        if (set(envelope) != {"card", "signature"}
                or set(card) not in (base, base | {"seq", "mine", "not_mine"})
                or not all(isinstance(card[field], str) for field in base)
                or type(card.get("seq", 1)) is not int or not 0 < card.get("seq", 1) < 2**63
                or not all(isinstance(card.get(k, []), list) and all(ADDRESS.fullmatch(peer)
                           for peer in card.get(k, [])) for k in ("mine", "not_mine"))
                or card["kind"] != KIND or card["account"] != account
                or not ADDRESS.fullmatch(card["address"]) or not SIGNATURE.fullmatch(signature)
                or not (0 < len(card["name"]) <= 80) or not card["name"].isprintable()
                or not address.verify(card["address"], canonical(card), bytes.fromhex(signature))):
            return None
        seen = datetime.fromisoformat(card["seen"])
        if seen > at + timedelta(minutes=5):
            return None
        return {"seq": 0, "mine": [], "not_mine": [], **card, "seen": seen}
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
        if existing is None or (card["seq"], card["seen"], draft_id) > (existing["seq"], existing["seen"], existing["draft_id"]):
            cards[peer] = {**card, "draft_id": draft_id}
    return cards, ignored


def _publish(mailbox, own, keys, name, account, at, data, sequences):
    local = keys["address"]
    seq = max(own["seq"] if own else 0, sequences.get(local, 0))
    if (own and own["name"] == name and at - own["seen"] < timedelta(hours=12)
            and seq == own["seq"] and seq and all(own[k] == sorted(data[k]) for k in ("mine", "not_mine"))):
        sequences[local] = seq
        return "unchanged"
    body = encode_card(keys, name, account, at, seq=seq + 1, mine=data["mine"], not_mine=data["not_mine"])
    if len(body.encode()) > MAX_CARD_BYTES - 2:
        raise RemError("Device card exceeds 4 KiB. Your local decisions are preserved.")
    mailbox.save_card(own["draft_id"] if own else None, body)
    sequences[local] = seq + 1
    return "updated" if own else "created"


def _question(root, source, card, account, prior=None):
    peer, name = card["address"], card["name"]
    provider = "Outlook" if account.startswith("microsoft:") else "Gmail"
    item = task_questions.new_task(
        f"New device: {name}", f"{name} ({peer}) appeared in your {provider}. Is it your device?",
        ("是我的", "不是"), who="device-scan", source=[source, f"mailbox:{account}:{peer}"])
    if prior:  # Upgrade the preview's undeliverable ask without changing the task id.
        prior["history"].append(item["history"][-1])
        item = prior
    task_records._save(root, item)
    return task_records.read(root, item["id"])


def _questions(root, local, cards, account, data):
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
        status = "revoked" if peer in data["not_mine"] else "mine" if peer in data["mine"] else None
        if status:
            devices.append({"address": peer, "name": card["name"], "task": task["id"] if task else "",
                            "status": status, "question": None})
            continue
        if task is None:
            if room <= 0:
                deferred += 1
                continue
            task = _question(root, source, card, account)
            ownership.register(data, peer, task, account)
            room -= 1
        elif task["status"] == "open" and task["asking"] and not task["asking"]["from"]:
            task = _question(root, source, card, account, task)
            ownership.register(data, peer, task, account)
        devices.append({"address": peer, "name": card["name"], "task": task["id"], "status": task["status"],
                        "question": task["asking"]["text"] if task["asking"] and task["status"] == "open" else None})
    return devices, deferred


def _receive(root, local, data, cards, sequences, at):
    for peer, card in list(cards.items()):
        if card["seq"] < sequences.get(peer, 0) or at - card["seen"] >= timedelta(hours=36):
            del cards[peer]
            continue
        if peer in data["pins"] or peer in data["mine"] or peer in data["pending"] or peer in data["not_mine"]:
            sequences[peer] = card["seq"]
    trusted = [peer for peer in cards if ownership.is_mine(root, local, peer)]
    for peer in trusted:
        card = cards[peer]
        for revoked in card["not_mine"]:
            target = peer if revoked == local else revoked
            if target in data["mine"]:
                ownership.apply(root, local, target, data, "not-mine", f"card:{peer}#{card['seq']}")
    for peer, card in cards.items():
        if (peer in data["pins"] and peer not in data["not_mine"]
                and local in card["mine"] and local not in card["not_mine"]):
            ownership.apply(root, local, peer, data, "mine", f"card:{peer}#{card['seq']}")


def scan(root, mailbox, keys, name, *, at=None):
    """Publish this identity and record any other device as a question."""
    at = datetime.now(timezone.utc) if at is None else at
    name = "".join(char for char in name if char.isprintable()).strip()[:80] or "ConnectOnion device"
    account = mailbox.account_id()
    local = keys["address"]
    with maintenance_lock(root, wait=10, operation="devices scan"):
        cards, ignored = _latest_cards(mailbox, account, at)
        own = cards.pop(local, None)
        data = ownership.state(root, local)
        sequences = data["sequences"].setdefault(account, {})
        total = len(cards)
        _receive(root, local, data, cards, sequences, at)
        ignored += total - len(cards)
        published = _publish(mailbox, own, keys, name, account, at, data, sequences)
        devices, deferred = _questions(root, local, cards, account, data)
        for peer in data["pending"].keys() & cards.keys():
            sequences[peer] = cards[peer]["seq"]
        ownership.save(root, local, data)
    return {"published": published, "local": {"address": local, "name": name},
            "ignored": ignored, "devices": devices, "deferred": deferred}
