"""Versioned, signed files for the two-device REM preview."""

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

from nacl.exceptions import CryptoError

from .. import address
from ..handoff.sealing import box, unbox
from ..network.file_stash import STASH_BYTES
from ..network.host.file_inbox import files_dir, received
from ..project import project_co_dir
from .files import RemError, safe_path

ADDRESS = re.compile(r"0x[0-9a-f]{64}")
DIGEST = re.compile(r"[0-9a-f]{64}")
MAX_BYTES = STASH_BYTES
FORMAT = "co-rem-fleet/1"


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def digest(value) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def read_file(path: Path) -> bytes:
    with path.expanduser().open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise RemError("Fleet files are limited to 10 MiB")
    return data


def write_packet(path: Path, pair: dict, keys: dict, kind: str, items: list) -> None:
    packet = {"format": FORMAT, "from": pair["local"], "to": pair["peer"],
              "page": pair["page"], "publisher": pair["publisher"], "kind": kind, "items": items}
    signature = address.sign(keys, canonical(packet)).hex()
    try:
        data = box(keys["signing_key"], pair["peer"], {"packet": packet, "signature": signature}).encode("ascii")
    except (CryptoError, ValueError) as error:
        raise RemError("Unable to encrypt to the paired device's address") from error
    if len(data) > MAX_BYTES:
        if len(items) == 1:
            raise RemError("This encrypted revision exceeds the 10 MiB fleet file limit")
        raise RemError("Fleet file exceeds 10 MiB. Select fewer revisions and retry")
    target = path.expanduser()
    with tempfile.TemporaryDirectory(prefix=".rem-fleet-", dir=target.parent) as directory:
        temporary = Path(directory) / "packet"
        with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, target)


def _received_file(path: Path, peer: str) -> bytes:
    co_dir = project_co_dir()
    inbox = files_dir(co_dir).resolve()
    incoming = path.expanduser()
    absolute = incoming.parent.resolve() / incoming.name
    try:
        relative = absolute.relative_to(inbox).as_posix()
    except ValueError as error:
        raise RemError("Supply the explicit path of a file in this project's co receive inbox") from error
    checked = safe_path(inbox, relative)
    try:
        receipts = received(co_dir)
    except ValueError as error:
        raise RemError("The local co receive receipt log could not be read") from error
    matches = [row for row in receipts if isinstance(row, dict)
               and row.get("path") == relative and row.get("from") == peer]
    if not matches:
        raise RemError("No authenticated co receive receipt for that path from the paired peer")
    data = read_file(checked)
    checksum = hashlib.sha256(data).hexdigest()
    if not any(row.get("sha256") == checksum and row.get("size") == len(data) for row in matches):
        raise RemError("Fleet file does not match its co receive receipt")
    return data


def read_packet(path: Path, pair: dict, keys: dict, kind: str, *, local_file: bool) -> list:
    if local_file and path.expanduser().resolve().is_relative_to(files_dir(project_co_dir()).resolve()):
        raise RemError("Inbox files require their authenticated co receive receipt")
    data = read_file(path) if local_file else _received_file(path, pair["peer"])
    try:
        outer = unbox(keys["signing_key"], pair["peer"], data.decode("ascii"))
    except (CryptoError, ValueError, RecursionError):
        raise RemError("Could not decrypt a fleet file for this recipient from the paired device") from None
    try:
        packet, signature = outer["packet"], bytes.fromhex(outer["signature"])
        expected = {"format": FORMAT, "from": pair["peer"], "to": pair["local"],
                    "page": pair["page"], "publisher": pair["publisher"], "kind": kind}
        if (set(outer) == {"packet", "signature"} and set(packet) == {*expected, "items"}
                and all(packet[key] == value for key, value in expected.items())
                and isinstance(packet["items"], list)
                and address.verify(pair["peer"], canonical(packet), signature)):
            return packet["items"]
    except (ValueError, TypeError, KeyError, RecursionError):
        raise RemError("Invalid signed REM fleet file") from None
    raise RemError("Fleet file signature, pairing, project, or packet type did not match")
