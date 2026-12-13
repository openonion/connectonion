"""One Gmail collector across two computers. The maintenance lock fences both sync and transfer."""

from . import fleet_wire as wire
from .files import RemError, maintenance_lock, read_json, state_path, write_json

STATE = "gmail-collector.json"


def mailbox_id(provider, subject, tenant=""):
    if not subject or (provider == "outlook" and not tenant):
        raise RemError("Missing stable account or tenant ID.")
    return wire.digest([provider, tenant, subject])


def account(client):
    from .gmail_device_cards import google_account_id

    return google_account_id(client)


def identity():
    from ..network.connect import _this_callers_identity

    return _this_callers_identity() or {}


def trusted(root, local, peer):
    from .device_ownership import is_mine

    if not is_mine(root, local, peer):
        raise RemError("Verify ownership of the other computer before sharing Gmail progress.")


def _state(root):
    value = read_json(state_path(root, STATE), {})
    if not isinstance(value, dict) or (
        not value and (state_path(root, STATE).exists() or state_path(root, "collector-bound").exists())
    ):
        raise RemError("Invalid Gmail collector state. Collection paused.")
    return value


def _check_account(row, client):
    if mailbox_id("gmail", account(client)) != row["mailbox"]:
        raise RemError("Gmail account changed. Reconnect the original account before collecting.")


def _idle(root):
    current = read_json(state_path(root, "round.json"), {})
    if current.get("pending") or (current.get("batch") and not current["batch"].get("done")):
        raise RemError("Finish the current batch or run co rem next --discard before moving collection.")


def bind(root, keys, peer, collector):
    from .service import mail_client

    local = keys["address"]
    if not wire.ADDRESS.fullmatch(peer) or peer == local or collector not in (local, peer):
        raise RemError("Name two different devices and choose one of them as collector.")
    with maintenance_lock(root):
        _idle(root)
        if _state(root):
            raise RemError("Already configured. Transfer collection to change the collector.")
        trusted(root, local, peer)
        mailbox = mailbox_id("gmail", account(mail_client("gmail")))
        # Both sides pause. Only the non-collector can issue the first grant.
        row = dict(
            local=local,
            peer=peer,
            publisher=collector,
            mailbox=mailbox,
            page="gmail/" + mailbox,
            epoch=-1,
            active=False,
            cache={},
        )
        write_json(state_path(root, "collector-bound"), mailbox)
        write_json(state_path(root, STATE), row)
        return status(root)


def _checked(root, keys):
    row = _state(root)
    if not row or keys.get("address") != row["local"]:
        raise RemError("Run from the project that enrolled this Gmail collector.")
    trusted(root, row["local"], row["peer"])
    return row


def status(root):
    row = _state(root)
    if not row:
        return {"configured": False}
    progress = read_json(state_path(root, "progress.json"), {}).get("gmail", {})
    return {
        "configured": True,
        "collector": row["publisher"] if row["epoch"] < 0 else row["local"] if row["active"] else row["peer"],
        "active": row["active"],
        "epoch": row["epoch"],
        "mailbox": row["mailbox"],
        "state": "collecting" if row["active"] else "paused until a signed grant arrives",
        "through": progress.get("scanned_until"),
        "pending": sum(map(len, progress.get("pending", {}).values())),
    }


def check_storage(root, peer):
    """Pending headers and summaries can contain anything in a private mailbox."""
    from ..network.trust import flow, nodes

    index = nodes.compile(root)
    node, verified = nodes.resolve(index, peer)
    policy = index["nodes"].get(node, {})
    audience, doubts = flow.audience(index, [peer])
    if (
        not verified
        or doubts
        or set(audience) - {node, nodes.OWNER}
        or policy.get("store_level") != "sensitive"
        or policy.get("level") == "blocked"
        or policy.get("never")
        or policy.get("ask")
        or nodes.red_lines(root)
    ):
        raise RemError(
            "Gmail transfer requires a private device approved for sensitive storage with no disclosure restrictions."
        )


def transfer(root, keys, output):
    with maintenance_lock(root):
        _idle(root)
        row = _checked(root, keys)
        if row["active"] or row["epoch"] == -1 and row["publisher"] == row["peer"]:
            epoch = row["epoch"] + 1
            grant = {"epoch": epoch}
            if epoch:
                grant.update(
                    progress=read_json(state_path(root, "progress.json"), {}).get("gmail", {}), cache=row["cache"]
                )
                check_storage(root, row["peer"])
            row.update(active=False, epoch=epoch, grant=grant)
            # Durable pause BEFORE the signed file can become visible. A lost file is reissued.
            write_json(state_path(root, STATE), row)
        elif row.get("grant", {}).get("epoch"):
            check_storage(root, row["peer"])
        if "grant" not in row:
            raise RemError("Waiting for the other device to grant collection.")
        wire.write_packet(output, row, keys, "gmail-collector", [row["grant"]])
        return status(root)


def accept(root, keys, path):
    from .service import mail_client

    with maintenance_lock(root):
        _idle(root)
        row = _checked(root, keys)
        _check_account(row, mail_client("gmail"))
        from ..network.host.file_inbox import files_dir
        from ..project import project_co_dir

        inbox = files_dir(project_co_dir()).resolve()
        local_file = not path.expanduser().resolve().is_relative_to(inbox)
        grants = wire.read_packet(path, row, keys, "gmail-collector", local_file=local_file)
        if len(grants) != 1 or not isinstance(grants[0], dict) or type(grants[0].get("epoch")) is not int:
            raise RemError("Invalid Gmail grant.")
        grant = grants[0]
        if row["active"] or grant["epoch"] != row["epoch"] + 1:
            raise RemError("Stale or unexpected Gmail collector grant.")
        if grant["epoch"]:
            if not isinstance(grant.get("progress"), dict) or not isinstance(grant.get("cache"), dict):
                raise RemError("Incomplete Gmail handoff.")
            file = state_path(root, "progress.json")
            write_json(file, {**read_json(file, {}), "gmail": grant["progress"]})
            row["cache"] = grant["cache"]
        row.pop("grant", None)
        row.update(active=True, epoch=grant["epoch"])
        write_json(state_path(root, STATE), row)
        return status(root)


def sources(root, selected):
    row = _state(root)
    if not row:
        return selected
    if row["active"] and identity().get("address") == row["local"]:
        return selected
    return {k: v for k, v in selected.items() if v.get("kind", k) != "gmail"}


def fence(root, kind, epoch, client=None):
    row = _state(root) if kind == "gmail" else {}
    if not row:
        if epoch is not None:
            raise RemError("Gmail coordination lost. Collection paused.")
        return None
    if not row["active"] or identity().get("address") != row["local"] or epoch not in (None, row["epoch"]):
        raise RemError("Gmail collection is assigned elsewhere or waiting for a grant.")
    if client is not None:
        _check_account(row, client)
    return row["epoch"]


def _key(row, items):
    return wire.digest(["extract/v1", row["mailbox"], items])


def cached(root, items, kind):
    row = _state(root) if kind == "gmail" else {}
    return row.get("cache", {}).get(_key(row, items)) if row else None


def remember(root, items, kind, notes):
    row = _state(root) if kind == "gmail" else {}
    if row and row["active"]:
        # Only the last unfinished batch needs to travel with the confirmed cursor.
        row["cache"] = {_key(row, items): notes}
        write_json(state_path(root, STATE), row)
