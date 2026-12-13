"""A one-use owner invitation, redeemed inside the existing SEAL handshake over verified SSH."""

import hashlib
import hmac
from pathlib import Path
import re
import secrets
import subprocess
from threading import Timer
import time

from ..network import sealed
from . import device_ownership as ownership, task_questions, task_records
from .device_verify import REMOTE, _read, _send
from .files import RemError, maintenance_lock, read_json, write_json
from .fleet_wire import ADDRESS, canonical

PREFIX = "https://chat.openonion.ai/join#"


def cache():
    return Path.home() / ".co" / "device-invites"


def _path(root, local):
    # An invitation generated for a test notebook cannot enroll in another one.
    namespace = hashlib.sha256(str(root.resolve()).encode()).hexdigest()
    return cache() / f"{local}-{namespace}.json"


def _key(secret):
    # HKDF-SHA256 with empty salt and one output block.
    prk = hmac.digest(bytes(32), bytes.fromhex(secret), "sha256")
    return hmac.digest(prk, b"co-device-join/1\x01", "sha256")


def _id(key):
    return hashlib.sha256(key).hexdigest()[:32]


def issue(root, keys):
    local, secret, expiry = keys["address"], secrets.token_hex(16), int(time.time()) + 900
    key = _key(secret)
    code = f"cod1.{local}.{secret}.{expiry}"
    with maintenance_lock(root, wait=10):
        write_json(_path(root, local), {"id": _id(key), "key": key.hex(), "expiry": expiry, "failures": 0})
    return {"link": PREFIX + code, "code": code, "expires": expiry}


def parse(code):
    parts = code.strip().removeprefix(PREFIX).split(".")
    if (len(parts) != 4 or parts[0] != "cod1" or not ADDRESS.fullmatch(parts[1])
            or not re.fullmatch("[0-9a-f]{32}", parts[2]) or not re.fullmatch("[0-9]{10}", parts[3])):
        raise RemError("Invalid device invitation.")
    if int(parts[3]) <= time.time():
        raise RemError("Expired invitation. Make a new one on the other device.")
    return parts[1], _key(parts[2])


def _proof(key, hello, reply):
    transcript = hashlib.sha256(canonical([hello, reply])).digest()
    return hmac.new(key, hello["to"].encode() + hello["from"].encode() + transcript, "sha256").hexdigest()


def _notice(root, peer, invitation, *, repeated=False):
    source = "device-invite:" + invitation
    title = "Device invitation reused" if repeated else "Device paired by invitation"
    text = f"{peer} tried to reuse your invitation." if repeated else f"{peer} joined using your invitation."
    task = task_questions.new_task(title, text + " Revoke with co rem devices not-mine " + peer,
                                   ("OK",), who="device-invite", source=[source])
    task_records._save(root, task)


def _consume(root, hello, reply, request):
    local, peer = hello["to"], hello["from"]
    path = _path(root, local)
    with maintenance_lock(root, wait=10):
        saved = read_json(path, {})
        if not saved or saved.get("expiry", 0) <= time.time():
            path.unlink(missing_ok=True)
            return False
        if "key" not in saved:
            if saved.get("used") and not saved.get("warned") and saved["id"] == request.get("id"):
                _notice(root, peer, saved["id"], repeated=True)
                write_json(path, {**saved, "warned": True})
            return False
        expected = _proof(bytes.fromhex(saved["key"]), hello, reply)
        proof = request.get("proof")
        if (saved["id"] != request.get("id") or not isinstance(proof, str)
                or not proof.isascii() or not hmac.compare_digest(expected, proof)):
            saved["failures"] += 1
            if saved["failures"] >= 5:
                del saved["key"]
            write_json(path, saved)
            return False
        del saved["key"]
        saved["used"] = True
        write_json(path, saved)
        data = ownership.state(root, local)
        if peer in data["not_mine"]:
            return False
        ownership.apply(root, local, peer, data, "mine", "invite:" + saved["id"])
        _notice(root, peer, saved["id"])
        return True


def accept(root, keys, reader, writer):
    hello = _read(reader)
    reply, channel = sealed.host_accept(hello, keys)
    _send(writer, reply)
    request = channel.open(_read(reader))
    accepted = _consume(root, hello, reply, request)
    _send(writer, channel.seal({"accepted": accepted}))


def redeem(root, keys, code, reader, writer):
    peer, key = parse(code)
    local = keys["address"]
    if peer == local or peer in ownership.state(root, local)["not_mine"]:
        raise RemError("Choose a different device with a non-revoked key.")
    hello, secret = sealed.client_hello(keys, peer)
    _send(writer, hello)
    reply = _read(reader)
    channel = sealed.client_finish(reply, hello, secret)
    _send(writer, channel.seal({"id": _id(key), "proof": _proof(key, hello, reply)}))
    if channel.open(_read(reader)) != {"accepted": True}:
        raise RemError("Invitation refused, used or expired. Request a fresh invitation.")
    return ownership.decide(root, local, peer, "mine", "invite:" + _id(key))


def join(root, keys, code, target):
    parse(code)
    if not REMOTE.fullmatch(target):
        raise RemError("Choose a known SSH host alias or user@host.")
    command = ["ssh", "-T", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes", "-oConnectTimeout=8",
               "--", target, 'PATH="$HOME/.local/bin:$PATH" co rem devices accept-invite']
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as ssh:
        deadline = Timer(60, ssh.kill)
        deadline.daemon = True
        deadline.start()
        try:
            return redeem(root, keys, code, ssh.stdout, ssh.stdin)
        finally:
            ssh.stdin.close()
            ssh.wait()
            deadline.cancel()
