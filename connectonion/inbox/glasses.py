"""Smart glasses as an inbox (#4348): a question and one photo arrive as one message, and the reply is spoken in the ear.

The other half is a small app that runs inside Mentra's own phone app: cli/commands/experiments/glasses_app. `co glasses pair`
writes it, with a secret that only it and this listener know.
"""

import base64
import hmac
import json
import re
import time
from typing import Optional
from urllib.parse import urlparse

from .speaker import HOME, Speaker
from .speaker_signature import Refused
from .store import Inbox, Message, default_home, iso_utc

NOTE = ("Heard near the glasses: usually the wearer, but anyone close by can be heard. The photo may show people who did not "
        "agree to it: do not identify them. It is deleted once the answer is given; copy it only if the wearer asks to keep it.")
DAY = 86400


class Glasses(Speaker):
    """Mentra Live, through an app the user pairs. The phone asks again until an answer comes, so there is time to think.
    Each request is short, because a phone may drop one that stays silent for longer."""

    name, port, patience, longest, largest = "glasses", 8767, 8, 1500, 8 * 1024 * 1024
    words = {"cut": " And there is more."}

    def paired(self) -> dict:
        """{"token", "address"} as co glasses pair saved them, or {}."""
        path = default_home(self.name) / "paired.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def missing(self) -> list:
        return [] if self.paired() else ["No glasses are paired. Next: co glasses pair --help"]

    check = missing

    @property
    def host(self) -> str:
        """The address the phone uses at home, or this computer only when an https address stands in front."""
        address = urlparse(self.paired()["address"])
        return address.hostname if address.scheme == "http" else "127.0.0.1"

    def setting(self, name: str) -> str:
        address = urlparse(self.paired()["address"]) if name == "PORT" and self.paired() else None
        return str(address.port) if address and address.scheme == "http" else ""

    def acting_as(self) -> str:
        return f"the ear of your glasses, on http://{self.host}:{self.setting('PORT') or self.port}"

    def advice(self) -> list:
        return []

    def answer(self, inbox: Inbox, headers, body: bytes) -> dict:
        given = (headers.get("Authorization") or "").encode()
        if not hmac.compare_digest(given, f"Bearer {self.paired().get('token')}".encode()):
            raise Refused("it does not carry the secret of the paired app")
        try:
            data = json.loads(body)
            key, question, photo = data["id"], data.get("question"), data.get("photo")
            if not re.fullmatch(r"[0-9a-f-]{36}", key) or not isinstance(question or "", str):
                raise ValueError
            picture = base64.b64decode(photo, validate=True) if photo else b""
        except (KeyError, TypeError, ValueError):
            raise Refused("it is not a question from the paired app") from None
        if picture and not picture.startswith(b"\xff\xd8\xff"):
            raise Refused("its picture is no JPEG")
        if question:
            inbox.deliver(self._message(key, question, picture))
        answer = self._wait(key)
        if answer is not None:
            self._photo(key).unlink(missing_ok=True)
        return {"say": None if answer is None else self.spoken(answer)}

    def _photo(self, key: str):
        return default_home(self.name) / "photos" / f"{key}.jpg"

    def _message(self, key: str, question: str, picture: bytes) -> Message:
        path, media = self._photo(key), None
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        for old in path.parent.glob("*.jpg"):  # questions nobody answered
            if time.time() - old.stat().st_mtime > DAY:
                old.unlink()
        if picture:
            path.write_bytes(picture)
            media = {"path": str(path), "mime": "image/jpeg", "size": len(picture)}
        return Message(id=key, chat=HOME, sender="near-the-glasses", text=question, at=iso_utc(), kind="image" if picture else "text",
                       media=media, event={"note": NOTE})

    def send(self, chat: str, text: str, *, reply_to: Optional[str] = None, fresh: bool = False, plain: bool = False) -> str:
        if not self.spoken(text):
            raise RuntimeError("Nothing in this answer can be spoken. Next: write it in plain words")
        return super().send(chat, text, reply_to=reply_to)
