"""RCON (#4277): the remote console in every Minecraft Java Edition server. One command in, its words out."""

import re
import socket
import struct

import typer

from .api import ExperimentError, at_home, key


GONE = "The Minecraft server closed the connection or stopped answering. Next: co minecraft status"


class Rcon:
    """One RCON connection: little-endian length, id and type, then the text and two zero bytes."""

    def __init__(self):
        self.address = key("MINECRAFT_RCON")
        host, _, port = self.address.rpartition(":")
        if not host or not port.isdigit():
            raise ExperimentError("MINECRAFT_RCON must be an address and a port. Next: co env set MINECRAFT_RCON localhost:25575")
        password, self.sent = key("MINECRAFT_RCON_PASSWORD"), 1
        if not at_home(host.strip("[]")):
            typer.echo("Warning: RCON is not encrypted, and this server is outside your home network. Use a VPN or an "
                       "SSH tunnel, or others on the way can read the password.", err=True)
        try:
            self.socket = socket.create_connection((host.strip("[]"), int(port)), timeout=30)
        except OSError:
            raise ExperimentError(f"No Minecraft server answers at {self.address}. Check that it is running with "
                                  "enable-rcon=true and that this is its rcon.port. Next: co minecraft --help") from None
        self.stream = self.socket.makefile("rb")
        self._send(1, 3, password)
        if self._read()[0] != 1:
            raise ExperimentError("The server refused the RCON password. It is rcon.password in server.properties. "
                                  "Next: co env set MINECRAFT_RCON_PASSWORD <password> --secret")

    def _send(self, number: int, kind: int, text: str) -> None:
        try:
            self.socket.sendall(struct.pack("<iii", len(text.encode()) + 10, number, kind) + text.encode() + b"\0\0")
        except OSError:
            raise ExperimentError(GONE) from None

    def _read(self) -> tuple:
        try:
            size = self.stream.read(4)
            body = self.stream.read(struct.unpack("<i", size)[0]) if len(size) == 4 else b""
        except OSError:
            body = b""
        if len(body) < 10:
            raise ExperimentError(GONE)
        return struct.unpack("<i", body[:4])[0], body[8:-2].decode("utf-8", "replace")

    def ask(self, command: str) -> str:
        """The whole answer. A long one comes in several packets and nothing marks the last, so an empty command
        follows, and its answer is the end. It waits for the first packet: the server reads one command at a time."""
        self.sent += 2
        self._send(self.sent, 2, command)
        number, whole = self._read()
        while number != self.sent:
            number, whole = self._read()
        self._send(self.sent + 1, 2, "")
        while (part := self._read())[0] == self.sent:
            whole += part[1]
        return re.sub(r"§.|\x1b\[[\d;]*m", "", whole).strip()

    def tell(self, command: str, *fine: str) -> str:
        """An answer that starts with one of these words; RCON reports a failure in words only."""
        answer = self.ask(command)
        if answer.startswith(fine):
            return answer
        old = " Copying needs Java Edition 1.21.5 or later." if command.startswith("clone") else ""
        raise ExperimentError(f"The Minecraft server answered: {answer[:300]}\nIt was asked: {command}.{old} "
                              "Next: co minecraft build --help")
