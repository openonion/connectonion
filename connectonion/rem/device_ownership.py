"""Explicit, local device decisions. A draft, a verification or an unbound Task cannot grant ownership."""

import hashlib

from ..network.trust import nodes, record
from . import devices, task_records
from .files import Notebook, RemError, maintenance_lock, read_json, state_path, write_json
from .fleet_wire import ADDRESS


def state(root, local):
    if not ADDRESS.fullmatch(local):
        raise RemError("Use the full local device address.")
    return read_json(state_path(root, f"device-owners/{local}.json"),
                     {"mine": [], "not_mine": [], "pins": [], "pending": {}, "sequences": {}})


def save(root, local, data):
    write_json(state_path(root, f"device-owners/{local}.json"), data)


def _node(peer):
    return f"devices/peer-{peer[2:]}"


def is_mine(root, local, peer):
    if not local or not peer or peer == local or not ADDRESS.fullmatch(peer):
        return False
    data = state(root, local)
    if peer not in data["mine"] or peer in data["not_mine"]:
        return False
    page = _node(peer) + ".md"
    book = Notebook(root)
    if not book.exists(page) or devices.STATUS.findall(book.read(page)) != ["active"]:
        return False
    policy = book.path(_node(peer) + nodes.SUFFIX)
    if not policy.is_file():
        return False
    node = nodes._read(policy, _node(peer), "device")
    return node.level != "blocked" and any(edge.get("rel") == "belongs_to" and edge.get("to") == nodes.OWNER
                                           and edge.get("verified") == "owner" for edge in node.edges)


def owned_peers(root, local):
    return [peer for peer in state(root, local)["mine"] if is_mine(root, local, peer)] if local else []


def _publish(root, peer, mine, evidence):
    node, book = _node(peer), Notebook(root)
    level = "contact" if mine else "blocked"
    status = "active" if mine else "revoked"
    owner = "mine" if mine else "not-mine"
    page = node + ".md"
    content = (f"# Paired device {peer[:12]}\n\n## Facts\n- Address: {peer} [1]\n"
               f"- Status: {status} [1]\n- owner: {owner} [1]\n\n## Sources\n[1] {evidence}\n")
    if not book.exists(page):
        book.write(page, content)
    elif not mine:
        text = devices.STATUS.sub("- Status: revoked", book.read(page))
        book.write(page, text.replace("- owner: mine", "- owner: not-mine"))
    book.path(node + nodes.SUFFIX, writing=True)
    def change(config):
        config.update(identities=[{"id": peer, "type": "address", "verified": "owner"}],
                      edges=[{"rel": "belongs_to", "to": nodes.OWNER if mine else nodes.SOMEONE_ELSE,
                              "verified": "owner"}], trust={"level": level, "set_by": "owner"})
        config.setdefault("store_level", "personal")
    nodes._edit(root, node, change)
    record.append(root, flow="trust", to=[node], via="devices", what=[{"title": level}],
                  decided_by="owner", rule=evidence, outcome="allow" if mine else "deny")


def _close_question(root, peer, data, mine):
    pending = data["pending"].pop(peer, None)
    if pending is None:
        return
    task = task_records.read(root, pending["id"])
    if task["status"] == "open" and task["asking"] and _revision(task) == pending["revision"]:
        fields = {"q": task["asking"]["q"], "value": "是我的" if mine else "不是"}
        task["history"].append(task_records._history_line(None, "owner", "answer", fields))
        task["history"].append(task_records._history_line(None, "owner", "done", {}))
        task_records._save(root, task)


def apply(root, local, peer, data, action, evidence, *, answering=False):
    """Caller holds the notebook lock. Rejections always win, even over a fresh card or invite."""
    if not ADDRESS.fullmatch(peer) or peer == local or action not in ("mine", "not-mine", "pin"):
        raise RemError("Choose another device's full 0x address and an ownership decision.")
    if peer in data["not_mine"] and action != "not-mine":
        raise RemError("This device key was revoked. Use a new device key.")
    if action == "pin":
        if peer not in data["pins"]:
            data["pins"].append(peer)
    else:
        mine = action == "mine"
        target = "mine" if mine else "not_mine"
        if peer not in data[target]:
            data[target].append(peer)
            if not mine:
                data["mine"] = [old for old in data["mine"] if old != peer]
                save(root, local, data)  # Refuse new work even if writing the page subsequently fails.
            _publish(root, peer, mine, evidence)
        if answering:
            data["pending"].pop(peer, None)
        else:
            _close_question(root, peer, data, mine)
    save(root, local, data)
    return {"peer": peer, "decision": action}


def decide(root, local, peer, action, evidence="owner"):
    with maintenance_lock(root, wait=10):
        return apply(root, local, peer, state(root, local), action, evidence)


def _revision(task):
    return hashlib.sha256(task["history"][-1]["text"].encode()).hexdigest()


def register(data, peer, task, account):
    data["pending"][peer] = {"id": task["id"], "revision": _revision(task), "account": account}


def answer(root, task, revision, option):
    """Only the exact owner question registered by scan has authority, never a lookalike Task."""
    parts = task["source"][0].split(":")
    if len(parts) != 3:
        raise RemError("Refresh this device question with co rem devices scan.")
    _, local, peer = parts
    data = state(root, local)
    pending = data["pending"].get(peer)
    if (not pending or pending["id"] != task["id"] or pending["revision"] != revision
            or option not in ("是我的", "不是")):
        raise RemError("This device question changed. Run co rem devices scan.")
    apply(root, local, peer, data, "mine" if option == "是我的" else "not-mine",
          "mailbox:" + pending["account"], answering=True)
