"""Ask the local network who is there, with multicast DNS (RFC 6762, Apple calls it Bonjour). Used by co lan (#4316)."""

import ipaddress
import select
import socket
import struct
import sys
import time
from itertools import product

from .api import ExperimentError

GROUP = ("224.0.0.251", 5353)
A, PTR, TXT, SRV = 1, 12, 16, 33  # the record types: address, pointer, text, service
EVERY_TYPE = ("_services", "_dns-sd", "_udp", "local")
LISTEN = 4  # seconds; most devices answer within one
ALLOW_ON_MAC = ("macOS did not allow this look at the local network. Next: open System Settings > Privacy & Security > "
                "Local Network, allow the app that ran this command, and run it again. In Terminal no permission is needed")


def near(address: str, networks: dict) -> bool:
    return any(ipaddress.ip_address(address) in network for network in networks.values())


def _question(name: tuple, kind: int) -> bytes:
    labels = b"".join(bytes([len(part)]) + part for part in (label.encode() for label in name))
    return b"\0\0\0\0\0\1\0\0\0\0\0\0" + labels + b"\0" + struct.pack("!2H", kind, 1)


def _name(packet: bytes, at: int) -> tuple:
    """The name at a position as its labels, and where the next field starts. A label can hold dots and spaces."""
    labels, after, start = [], None, at
    while packet[at]:
        if packet[at] >= 0xC0:  # the rest of the name was written earlier in the packet
            back = struct.unpack_from("!H", packet, at)[0] & 0x3FFF
            if back >= start:
                raise ValueError("a name that points into itself")
            after, at, start = after or at + 2, back, back
            continue
        if packet[at] > 63:
            raise ValueError("a label holds at most 63 bytes")
        size = packet[at] + 1
        labels.append(packet[at + 1:at + size].decode("utf-8", "replace"))
        at += size
    return tuple(labels), after or at + 1


def _texts(data: bytes) -> tuple:
    """A TXT record's key=value pairs, with the keys in lower case."""
    pairs, at = [], 0
    while at < len(data):
        key, _, value = data[at + 1:at + 1 + data[at]].decode("utf-8", "replace").partition("=")
        pairs.append((key.lower(), value))
        at += 1 + data[at]
    return tuple(pairs)


def _value(packet: bytes, at: int, kind: int, size: int):
    if kind == A:
        return str(ipaddress.IPv4Address(packet[at:at + size]))
    if kind == PTR:
        return _name(packet, at)[0]
    if kind == SRV:
        return struct.unpack_from("!H", packet, at + 4)[0], _name(packet, at + 6)[0]  # (port, host)
    return _texts(packet[at:at + size])


def _records(packet: bytes) -> set:
    """Every (name, type, value) a packet announces. A time to live of 0 means goodbye, so it is left out."""
    questions, *counts = struct.unpack_from("!4H", packet, 4)
    at, records = 12, set()
    for _ in range(questions):
        at = _name(packet, at)[1] + 4
    for _ in range(sum(counts)):
        name, at = _name(packet, at)
        kind, _, ttl, size = struct.unpack_from("!HHIH", packet, at)
        at += 10
        if ttl and name and kind in (A, PTR, SRV, TXT):
            records.add((name, kind, _value(packet, at, kind, size)))
        at += size
    return records


def _follow_up(records: set) -> set:
    """What to ask next: who offers each announced type, then the port and address of each one."""
    types = {value for name, kind, value in records if (name, kind) == (EVERY_TYPE, PTR)}
    offers = {value for name, kind, value in records if kind == PTR and name[0].startswith("_") and name != EVERY_TYPE}
    hosts = {value[1] for _, kind, value in records if kind == SRV}
    known = {(name, kind) for name, kind, _ in records}
    wanted = {(offer, kind) for offer in offers for kind in (SRV, TXT)} | {(host, A) for host in hosts}
    return {(EVERY_TYPE, PTR)} | {(one, PTR) for one in types} | (wanted - known)


def _open(address: str) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(address))
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
    sock.bind((address, 0))
    return sock


def ask(networks: dict, first: set) -> set:
    """Every record heard in LISTEN seconds, from these networks: {this computer's address: the network}.

    first holds (name, type) questions to ask once, next to the one every device should answer. macOS can refuse the
    first question while its own window waits for the user, so a refusal counts only when no question got out."""
    records, refused, sent = set(), None, False
    sockets = [_open(address) for address in networks]
    for _ in range(LISTEN):
        for sock, (name, kind) in product(sockets, _follow_up(records) | (set() if sent else first)):
            try:
                sock.sendto(_question(name, kind), GROUP)
                sent = True
            except OSError as error:
                refused = error
        records |= _answers(sockets, networks)
    for sock in sockets:
        sock.close()
    if not sent:
        raise ExperimentError(ALLOW_ON_MAC if sys.platform == "darwin" else
                              f"This computer could not ask its network: {refused}. Next: check its connection")
    return records


def _answers(sockets: list, networks: dict) -> set:
    """What arrives within one second, from this computer's own networks only."""
    records, end = set(), time.monotonic() + 1
    while (left := end - time.monotonic()) > 0:
        for sock in select.select(sockets, [], [], left)[0]:
            packet, (sender, _) = sock.recvfrom(9000)
            try:
                records |= _records(packet) if near(sender, networks) else set()
            except (ValueError, IndexError, struct.error):
                continue  # one device's broken packet must not hide the others
    return records
