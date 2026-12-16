"""One live check over an existing, authenticated SSH connection. No trust writes."""

from datetime import datetime, timedelta, timezone
import hashlib
import json
import re
import subprocess
from threading import Timer

from ..network import sealed
from .device_discovery import _latest_cards
from .files import RemError
from .fleet_wire import ADDRESS

REMOTE = re.compile(r"(?:[\w.-]+@)?[a-zA-Z0-9][a-zA-Z0-9.-]*")


def check_cards(mailbox, local, peer, *, now=None):
    if not ADDRESS.fullmatch(peer) or peer == local:
        raise RemError("Choose a different device's full 0x address.")
    account = mailbox.account_id()
    now = now or datetime.now(timezone.utc)
    cards, _ = _latest_cards(mailbox, account, now)
    # Daily scans can run on either side of the previous day’s slot.
    for key in (local, peer):
        if key not in cards or now - cards[key]["seen"] >= timedelta(hours=36):
            raise RemError("Both devices need fresh signed cards in the same account. Run co rem devices scan on both.")
    return account


def _read(stream):
    line = stream.readline(8193)
    if not line or len(line) > 8192:
        raise RemError("Missing or oversized device reply. Check SSH and co versions on both devices.")
    return json.loads(line)


def _send(stream, frame):
    print(json.dumps(frame), file=stream, flush=True)


def _proof(account, hello, reply, role):
    # Bind the account comparison to this channel without sending the Google ID.
    material = f"co-device-check/1:{role}:{account}:{hello['ephemeral']}:{reply['ephemeral']}"
    return hashlib.sha256(material.encode()).hexdigest()


def _answer(keys, peer, account, reader, writer):
    hello = _read(reader)
    if hello.get("from") != peer:
        raise RemError("Unexpected calling device.")
    reply, channel = sealed.host_accept(hello, keys)
    _send(writer, reply)
    if channel.open(_read(reader)) != {"ping": _proof(account, hello, reply, "ping")}:
        raise RemError("Device verification modes or accounts differ.")
    _send(writer, channel.seal({"pong": _proof(account, hello, reply, "pong")}))


def _ping(keys, peer, account, reader, writer):
    hello, secret = sealed.client_hello(keys, peer)
    _send(writer, hello)
    reply = _read(reader)
    channel = sealed.client_finish(reply, hello, secret)
    _send(writer, channel.seal({"ping": _proof(account, hello, reply, "ping")}))
    if channel.open(_read(reader)) != {"pong": _proof(account, hello, reply, "pong")}:
        raise RemError("The remote account check failed.")


def respond(*args):
    _answer(*args)
    _ping(*args)


def exchange(*args):
    _ping(*args)
    _answer(*args)


def verify(keys, peer, account, target, remote_co="co"):
    if remote_co != "co" and not re.fullmatch(r"/[a-zA-Z0-9_./-]+/co", remote_co):
        raise RemError("Use an absolute path to the remote co executable.")
    if not REMOTE.fullmatch(target) or not ADDRESS.fullmatch(keys["address"]):
        raise RemError("Use a known SSH host alias or user@host and a valid local identity.")
    command = ["ssh", "-T", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
               "-oConnectTimeout=8", "--", target,
               'PATH="$HOME/.local/bin:$PATH" ' + remote_co + ' rem devices respond ' + keys["address"]]
    if account is None:
        command[-1] += " --ssh-only"
    elif account.startswith("microsoft:"):
        command[-1] += " --outlook"
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as ssh:
        deadline = Timer(60, ssh.kill)
        deadline.daemon = True
        deadline.start()
        exchange(keys, peer, account, ssh.stdout, ssh.stdin)
        ssh.stdin.close()
        ssh.wait()
        deadline.cancel()
    if ssh.returncode:
        raise RemError("Remote device check failed.")
    return {"local": keys["address"], "peer": peer, "sealed_ping": True,
            "same_google_account": True if account and account.startswith("google:") else None,
            "same_microsoft_account": True if account and account.startswith("microsoft:") else None}
