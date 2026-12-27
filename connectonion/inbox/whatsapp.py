"""
Purpose: WhatsApp as an inbox — a linked device sees every chat the number is in, including groups a person created
LLM-Note:
  Dependencies: imports from [json, os, time, uuid, threading, pathlib, inbox/store.py] and lazily from [neonize] | imported by [inbox/__init__.py via provider()] | tested by [tests/unit/test_inbox_whatsapp.py]
  Data flow: run(inbox) → neonize client on the linked session → MessageEv → to_message() → inbox.deliver() | send()/reply → outbox spool → the listener's sender thread → client.send_message()
  State/Effects: reads WHATSAPP_SESSION (default <inbox>/session.db) | the session file is the linked device's key material, not a password: deleting it unlinks the device | one WebSocket dialled outwards, so no port is opened | send() writes and polls two files under <inbox>/outbox/
  Integration: the same nine verbs as every other provider | `chat` is the group JID (…@g.us) for a group and the peer JID for a direct message, so a reply lands where the question was asked | mention gating feeds Channel.mention_only in inbox/settings.py
  Errors: check() returns the missing item and the next action instead of raising | send() fails with "the listener is not running" rather than opening a second connection, because WhatsApp allows one socket per linked device and a second one would drop the first

Why `send()` goes through a spool instead of connecting.  Feishu replies are
plain REST, so any process can send with a token.  WhatsApp has no REST: every
byte rides the one authenticated socket that `listen` holds.  A second process
opening the same session would present the same device identity and take the
connection away from the listener, so `co whatsapp reply` hands the text to the
listener and waits for its answer.  That is why `send` needs `listen` running,
and says so when it is not.
"""

import json
import os
import re
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Optional

from . import ANSWERING, SEEN, ListenerStopped, reactions_enabled
from .formatting import to_whatsapp
from .store import Inbox, Message, default_home, iso_utc
from .whatsapp_contacts import resolve_chat, saved_name
from .whatsapp_media import decrypt, fetch, history_entries, reference

SDK_MISSING = (
    "The WhatsApp library is not installed. Run: pip install 'connectonion[whatsapp]'"
)

# neonize imports python-magic, which is a binding: the library it binds to is
# an OS package, so `pip install 'connectonion[whatsapp]'` completes and the
# import still fails. These are the package names that supply it.
LIBMAGIC_INSTALL = {
    "darwin": "brew install libmagic",
    "linux": "apt install libmagic1  (on Fedora/RHEL: dnf install file-libs)",
    "win32": "pip install python-magic-bin",
}

# WhatsApp's own JID suffixes. The server half says what kind of conversation a
# JID names, and the group one is the only one this treats as a group.
GROUP_SERVER = "g.us"
USER_SERVER = "s.whatsapp.net"

# The kinds whose bytes are worth fetching. Location and contact cards carry no
# file; a sticker does, and a consumer asked "what did they send" needs it.
MEDIA_KINDS = {"image", "video", "audio", "document", "sticker"}
# What each kind is usually saved as. The extension is a convenience for the
# person who opens the folder; the mime recorded on the message is what a
# caller should branch on.
MEDIA_SUFFIX = {"image": ".jpg", "video": ".mp4", "audio": ".ogg", "sticker": ".webp"}
# WhatsApp's own ceiling for media is 2 GB, but an inbox that fills a disk
# stops answering anybody. Past this, the record says the file was too large
# and where it would have gone, which is recoverable; a full disk is not.
MEDIA_MAX_BYTES = 64 * 1024 * 1024

# What `send --image` / `--file` will put on the wire (#1856). WhatsApp shows a
# picture inline only as JPEG, PNG or WebP and compresses anything past 16 MB;
# a document is offered to open as-is. Checked before queueing, so a refusal
# happens here, with the fix named, not as a vague error from the listener.
IMAGE_LIMIT_BYTES = 16 * 1024 * 1024
FILE_LIMIT_BYTES = 100 * 1024 * 1024
_IMAGE_MAGIC = ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png"))

# The first release whose listener sends pictures and files (#1856). An older
# listener reads every request as text and answers only "'text'" (#3001); it
# also predates the upgrade restart, so it never replaces itself.
MEDIA_LISTENER_SINCE = "1.8.9b16"
# A listener older than this sends `--mention` as plain text: nobody is notified (#1862).
MENTION_LISTENER_SINCE = "1.9.9a1"
# Every request kind this listener performs; a request with no kind is text.
REQUEST_KINDS = {None, "lookup", "reaction", "edit", "revoke", "group_create", "group_add",
                 "groups", "image", "document"}

# How long `send` waits for the listener to pick the request up and answer.
SEND_TIMEOUT_SECONDS = 30.0
# A request older than the sender's wait plus this has no sender left: it gave
# up (and said so), or was killed. The listener throws it away rather than
# sending a message somebody was told had failed — and may have sent again.
ABANDONED_AFTER_SECONDS = SEND_TIMEOUT_SECONDS + 5.0
_SEND_POLL = 0.05
# How long a held lock may go without a recorded pid before the listener
# holding it counts as one from before pids were recorded (#3732).
_PID_WAIT_SECONDS = 1.0


def _sdk():
    try:
        import neonize  # noqa: F401
    except ImportError as exc:
        if getattr(exc, "name", None) == "neonize":
            raise RuntimeError(SDK_MISSING) from exc
        # The package is there and importing it failed anyway. Answering with
        # the extra here sends someone to rerun a pip command that already
        # succeeded and cannot help, which costs more than saying nothing.
        raise RuntimeError(_sdk_will_not_load(exc)) from exc
    return neonize


def _sdk_will_not_load(exc: ImportError) -> str:
    """Why an installed neonize would not import, and what to run about it.

    Only libmagic is recognised by name, because it is the one we have actually
    seen and can therefore give a real command for. Anything else keeps its own
    message: an error someone can paste into a search beats a fix we guessed.
    """
    detail = str(exc) or type(exc).__name__
    if "libmagic" in detail:
        fix = LIBMAGIC_INSTALL.get(sys.platform) or "install libmagic with your system package manager"
        return (
            "The WhatsApp library is installed but will not load: it needs libmagic, "
            f"which the whatsapp extra does not install. Next: {fix}"
        )
    return (
        f"The WhatsApp library is installed but will not load: {detail}. "
        "Next: python -c 'import neonize' for the full traceback."
    )


UPGRADE = ("pip install -U 'connectonion[whatsapp]'  (installed with uv: "
           "uv tool install --reinstall 'connectonion[whatsapp]'), then co whatsapp listen --restart")


# neonize.proto.Neonize_pb2.CLIENT_OUTDATED: the ConnectFailure reason for
# WhatsApp's 405. A number here so the handler needs no SDK import; a test
# checks it against the SDK.
CLIENT_OUTDATED = 6


def _neonize_versions() -> tuple:
    """(installed neonize, the version this connectonion pins), either None when unknown."""
    from importlib import metadata

    from packaging.requirements import Requirement

    try:
        installed = metadata.version("neonize")
    except metadata.PackageNotFoundError:
        installed = None
    try:
        requires = metadata.requires("connectonion") or []
    except metadata.PackageNotFoundError:
        return installed, None   # a source checkout: no installed metadata to read
    for line in requires:
        requirement = Requirement(line)
        if requirement.name == "neonize":
            return installed, next(iter(requirement.specifier)).version
    return installed, None


def outdated_message() -> str:
    """What to say when WhatsApp refuses the bundled client (405)."""
    installed, _ = _neonize_versions()
    return (f"WhatsApp rejected this client as outdated (405): the bundled WhatsApp protocol "
            f"(neonize {installed or 'unknown'}) is too old. Upgrade: {UPGRADE}")


def _answer_error(name: str, payload: dict, error: str) -> str:
    """The listener's error, unless it is the bare key a too-old listener gives.

    A listener from before pictures and files reads every request as text and
    fails on the missing key before sending anything, so its whole answer is
    `'text'` (#3001, #3732). The version check before queueing cannot see every
    such listener (one with no recorded pid, or a second one still draining the
    same outbox), so the answer itself is read too: a request with no text that
    comes back as `'text'` was taken by a listener that does not know its kind.
    """
    if error == "'text'" and "text" not in payload:
        return (f"the listener that took this is from before pictures and files and read it as text, "
                f"so nothing was sent. Next: co {name} listen --restart")
    return error


def _sending_failed(exc: Exception) -> str:
    """Why a send did not go out, in words the person can act on.

    whatsmeow says `the store doesn't contain a device JID` when the session has
    no registration — true, and it names an internal structure rather than the
    thing that happened, which is that this device is no longer linked. Only
    that one is translated; anything else keeps its own words, because a message
    somebody can search beats a fix we guessed at.
    """
    detail = str(exc) or type(exc).__name__
    if "device JID" in detail or "not logged in" in detail.lower():
        return ("this device is not linked any more — the phone unlinked it, or the QR was "
                "never scanned. Next: co whatsapp listen and scan the QR again, or "
                "co whatsapp listen --phone <number> for a code to type on the phone")
    return detail


def _jid_str(jid) -> str:
    """A JID as `user@server`, without the device and agent parts.

    The same person arrives as `…:12@s.whatsapp.net` from one of their phones
    and `…:3@…` from another; keyed on the raw JID those are two senders and a
    group conversation splits in two."""
    user = getattr(jid, "User", "") or ""
    server = getattr(jid, "Server", "") or USER_SERVER
    return f"{user}@{server}"


def _digits(phone: str) -> str:
    """A phone number as WhatsApp's user part: digits only, no + or spaces."""
    return "".join(ch for ch in str(phone) if ch.isdigit())


# WhatsApp's own codes for a participant it did not add. Anything else is
# reported with its number rather than guessed at.
_PARTICIPANT_ERRORS = {
    0: "added",
    403: "not added: their privacy settings only allow an invite (send them invite_link)",
    409: "already in the group",
}


def _participant_outcome(code: int) -> str:
    return _PARTICIPANT_ERRORS.get(code, f"not added (WhatsApp code {code})")


def _add_participants():
    """neonize's ADD action, imported when a group is changed, not at import."""
    from neonize.utils.enum import ParticipantChange

    return ParticipantChange.ADD


def _build_jid(chat: str):
    """`user@server` back into the SDK's JID."""
    from neonize.utils.jid import build_jid

    user, _, server = chat.partition("@")
    return build_jid(user, server or USER_SERVER)


def _context_info(message):
    """The `contextInfo` of whichever message variant is set, or None.

    Mentions and the quoted message live there, and every variant that can
    carry them (text, image, video, document, …) has its own copy, so this
    looks at the one field that is actually set rather than naming each type.
    """
    try:
        fields = message.ListFields()
    except AttributeError:
        return None
    for descriptor, value in fields:
        # protobuf 7 removed FieldDescriptor.label (6.x added is_repeated in its
        # place). Reading .label raised AttributeError on the first field of every
        # message, so with the protobuf a fresh install resolves, every message
        # was logged as "event not understood" and none reached the inbox.
        repeated = getattr(descriptor, "is_repeated", None)
        if repeated is None:
            repeated = descriptor.label == descriptor.LABEL_REPEATED
        if repeated:
            continue
        if descriptor.type != descriptor.TYPE_MESSAGE:
            continue
        try:
            if value.HasField("contextInfo"):
                return value.contextInfo
        except (ValueError, AttributeError):
            continue
    return None


# What the variant is called, in the words a person would use. Anything not
# here keeps the protobuf's own name minus the Message suffix, so a variant
# WhatsApp adds tomorrow still arrives as something rather than as nothing.
KINDS = {
    "conversation": "text",
    "extendedTextMessage": "text",
    "imageMessage": "image",
    "videoMessage": "video",
    "ptvMessage": "video",
    "audioMessage": "audio",
    "documentMessage": "document",
    "documentWithCaptionMessage": "document",
    "stickerMessage": "sticker",
    "lottieStickerMessage": "sticker",
    "locationMessage": "location",
    "liveLocationMessage": "location",
    "contactMessage": "contact",
    "contactsArrayMessage": "contact",
    "reactionMessage": "reaction",
    "encReactionMessage": "reaction",
    # Earlier messages of a group, shared when this account was added (#2853).
    "messageHistoryBundle": "history",
}


# Delivery metadata WhatsApp attaches to a message, not something a person
# sent. `messageContextInfo` rides on nearly every group message and
# `senderKeyDistributionMessage` on a sender's first post to a group. Naming
# the kind after them turned 46% of one owner's group text into
# "messagecontextinfo" (#1858).
CARRIERS = {"messageContextInfo", "senderKeyDistributionMessage"}
# The kind of a frame that carries nothing but CARRIERS. Not a message: see
# to_message, and #1837.
PROTOCOL_ONLY = "protocol-only"


def _kind(message) -> str:
    """Which of WhatsApp's 107 message variants this is.

    The same walk `_context_info` does. A message whose body we cannot read is
    delivered with an empty `text` either way; without a kind beside it, that
    is indistinguishable from someone sending nothing, and a consumer can
    neither answer "I can't read images yet" nor correctly ignore it.
    """
    try:
        fields = message.ListFields()
    except AttributeError:
        return "text"
    carried = False
    for descriptor, _ in fields:
        name = getattr(descriptor, "name", "") or ""
        # Plain text is a string field, so the message-typed walk below never
        # sees it; checked first, by name.
        if name == "conversation":
            return "text"
        repeated = getattr(descriptor, "is_repeated", None)
        if repeated is None:
            repeated = descriptor.label == descriptor.LABEL_REPEATED
        if repeated or descriptor.type != descriptor.TYPE_MESSAGE:
            continue
        # getattr, not attribute access: reading a descriptor attribute that a
        # protobuf release had removed is precisely how every message stopped
        # being delivered in 1.8.6a1. A kind we cannot read is worth nothing
        # and must cost nothing.
        if name in CARRIERS:
            carried = True
            continue
        if name in KINDS:
            return KINDS[name]
        if name:
            # "Message" sits in the middle as often as at the end —
            # `pollCreationMessageV3`, `documentWithCaptionMessage` — so it is
            # removed wherever it is rather than stripped as a suffix.
            return name.replace("Message", "").lower() or "text"
    return PROTOCOL_ONLY if carried else "text"


def _mime_of(message, kind: str) -> str:
    """The mime type WhatsApp put on the media, when it put one there."""
    try:
        for descriptor, variant in message.ListFields():
            if getattr(descriptor, "name", "") in KINDS and KINDS[descriptor.name] == kind:
                return str(getattr(variant, "mimetype", "") or "")
    except Exception:  # noqa: BLE001 - a mime we cannot read costs the caller nothing
        pass
    return ""


def _variant_of(message, kind: str):
    """The set field of a Message that carries `kind` (its imageMessage, …), or None."""
    for descriptor, variant in message.ListFields():
        if KINDS.get(getattr(descriptor, "name", "")) == kind:
            return variant
    return None


def _references(message, kind: str) -> Optional[list]:
    """What `co whatsapp download` needs later, kept on the record (#2853)."""
    variant = _variant_of(message, kind) if kind in MEDIA_KINDS else None
    ref = reference(variant, kind) if variant is not None else None
    return [ref] if ref else None


def _file_name_of(message) -> str:
    """The file name a document was sent with: `itinerary.pdf`, or ""."""
    for descriptor, variant in message.ListFields():
        if getattr(descriptor, "name", "") == "documentMessage":
            return str(getattr(variant, "fileName", "") or "")
    return ""


def _media_suffix(kind: str, file_name: str, mime: str) -> str:
    """What a saved file ends in. A document keeps its own extension (#2853):
    saved as `.bin`, a PDF was a file nobody, and no `read_file`, could place."""
    if kind != "document":
        return MEDIA_SUFFIX.get(kind, ".bin")
    import mimetypes

    own = re.sub(r"[^A-Za-z0-9.]", "", Path(file_name).suffix)[:12]
    return own or mimetypes.guess_extension(mime) or ".bin"


# Where a reaction or an edit names the message it changes: not contextInfo,
# which only replies carry, but the variant's own key (#3226).
TARGET_FIELDS = {"reaction": "reactionMessage", "edit": "protocolMessage"}


def _target_reference(message, kind: str, own_ids) -> Optional[dict]:
    """The message a reaction or an edit points at, from its own key; None when it names none."""
    field = TARGET_FIELDS.get(kind)
    key = getattr(getattr(message, field, None), "key", None) if field else None
    target = str(getattr(key, "ID", "") or "")
    if not target:
        return None
    sender = str(getattr(key, "participant", "") or "")
    return {"id": target, "sender": sender, "text": "", "kind": "text",
            "from_me": bool(getattr(key, "fromMe", False)) or (bool(own_ids) and _user_of(sender) in own_ids)}


def _quoted_reference(context, own_ids) -> Optional[dict]:
    """The message a reply is answering, from the contextInfo we already read.

    All of it has been arriving in every reply since the beginning — stanzaID,
    participant and the quoted message itself — and none of it was carried out
    of the parser. Someone quoting the bot's own line and writing "this one is
    wrong" produced a record with the new text and no trace of what "this one"
    was, so a consumer could neither answer the question nor tell that it had
    been addressed.

    `from_me` is the field that decides behaviour. Replying to the bot and
    replying to another person in the same group are different events, and the
    documented trigger policy — direct message, @mention, or reply to us —
    cannot be implemented without separating them.
    """
    if context is None:
        return None
    stanza = str(getattr(context, "stanzaID", "") or "")
    if not stanza:
        return None
    sender = str(getattr(context, "participant", "") or "")
    quoted = getattr(context, "quotedMessage", None)
    text = ""
    if quoted is not None:
        try:
            from neonize.utils.message import extract_text

            text = extract_text(quoted) or ""
        except Exception:
            # A quoted body we cannot read is worth less than the reference to
            # it; the id and the sender are what a consumer needs most.
            text = ""
    return {
        "id": stanza,
        "sender": sender,
        "text": text,
        "kind": _kind(quoted) if quoted is not None else "text",
        "from_me": bool(own_ids) and _user_of(sender) in own_ids,
    }


def _user_of(jid_text: str) -> str:
    """The user half of a JID string, without device or server."""
    return str(jid_text or "").split("@", 1)[0].split(":", 1)[0]


def _publish(path: Path, payload: dict) -> None:
    """Write JSON so that `path` never exists half-written.

    Both ends of the outbox poll for a file by name, and `write_text` creates
    an empty file first: a reader that checks `exists()` in that gap gets zero
    bytes. CI caught it on the answer file — `JSONDecodeError: Expecting value:
    line 1 column 1` — where a loaded runner descheduled the writer between the
    create and the write. Staging beside the destination and renaming makes the
    gap unobservable, because rename within a directory is atomic.
    """
    staged = path.with_name(path.name + ".partial")
    staged.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    staged.replace(path)


def _collect(path: Path) -> Optional[dict]:
    """One published JSON file, consumed; None while it is not there yet.

    A spool is a directory anyone can write to, so "present but not readable"
    is one of its states, not an impossible one. `_publish` means our own
    writer never produces it; treating it as "not yet" rather than as a crash
    is what lets the caller keep waiting for the real thing.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None
    try:
        payload = json.loads(text)
    except ValueError:
        return None
    path.unlink(missing_ok=True)
    return payload


def _await(answer: Path, seconds: float) -> Optional[dict]:
    """The listener's answer, consumed, or None if it did not come in time."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = _collect(answer)
        if result is not None:
            return result
        time.sleep(_SEND_POLL)
    return None


def _abandoned(name: str) -> bool:
    """Whether an outbox request is older than any sender still waits.

    The ticket starts with the milliseconds it was written at. A name without
    one is not a request `send` wrote, and is treated as abandoned too.
    """
    stamp = name.split("-", 1)[0]
    if not stamp.isdigit():
        return True
    return time.time() - int(stamp) / 1000 > ABANDONED_AFTER_SECONDS


class WhatsApp:
    """One WhatsApp number linked as a companion device."""

    name = "whatsapp"
    # Every send rides the listener's socket, so a send with no listener
    # running needs what the listener needs: the command layer checks
    # listen_requirements() for it and exits 3 instead of waiting 30 s.
    via_listener = True

    def __init__(self):
        configured = os.environ.get("WHATSAPP_SESSION", "")
        self.session_path = Path(configured) if configured else default_home("whatsapp") / "session.db"
        self._client = None
        self._fatal_reason = ""   # why this listener can never receive again
        self._own_user = ""       # the phone number, for the log line
        self._own_ids = frozenset()  # every id that means us: the number and the LID

    # ---- setup -------------------------------------------------------------

    def missing(self) -> list:
        """Configuration problems, each with the fix. Empty means complete.

        Always empty, and deliberately: there is nothing to configure ahead of
        time. Feishu wants an app id and a secret before any verb can run, so
        its `missing()` has something to say; WhatsApp's only credential is the
        linked-device key, and that is created by `listen` itself when it shows
        the QR code. Reporting the absent session here would make the first
        `co whatsapp listen` exit 3 telling the operator to run
        `co whatsapp listen`. `check()` reports it instead.
        """
        return []

    def linked(self) -> list:
        """Whether a device is linked, as a problem and its next action.

        The session file exists from the moment `listen` shows its first QR
        code, before any phone has scanned it. A scan that failed or was never
        made leaves exactly that file, so its presence proved nothing and
        `check` reported a device that did not exist. whatsmeow writes one row
        to `whatsmeow_device` when the phone confirms the link; that row is the
        link."""
        how = ("Next: co whatsapp listen — a QR code appears, scan it from the phone "
               "under Settings > Linked devices; not at this screen? co whatsapp listen "
               "--phone <number> prints a code to type on the phone instead. Use a number dedicated to this, "
               "never a personal or an employee's main one.")
        if not self.session_path.exists():
            return [f"No linked WhatsApp session at {self.session_path}. {how}"]
        if not self._device_confirmed():
            # Two stories, one file. whatsmeow clears device, identity_keys and
            # sessions together on logout, so a pairing that never completed and
            # a device the phone unlinked leave byte-identical evidence. Saying
            # "the QR was never scanned" to somebody who watched it work for a
            # week sends them looking for a scan that did happen.
            return [f"No linked device in {self.session_path} — either the QR was never "
                    f"scanned, or this device was logged out from the phone. {how}"]
        return []

    def _device_confirmed(self) -> bool:
        import sqlite3

        try:
            with sqlite3.connect(f"file:{self.session_path}?mode=ro", uri=True) as db:
                return db.execute("select count(*) from whatsmeow_device").fetchone()[0] > 0
        except sqlite3.Error:
            # Not whatsmeow's database at all, or not one yet: not a linked device.
            return False

    def listen_requirements(self) -> list:
        """What `listen` needs beyond the session: the SDK.

        `send` and `reply` do not need it. They write to the outbox spool and
        wait, and the listener — which does have the SDK, or it would not be
        running — puts the bytes on the wire."""
        try:
            _sdk()
        except RuntimeError as exc:
            return [str(exc)]
        return []

    def check(self) -> list:
        """Everything that must be true before `listen` can work. Each entry is
        a problem and its next action; an empty list is a pass."""
        problems = self.listen_requirements()
        if problems:
            return problems
        problems.extend(self.protocol_floor())
        problems.extend(self.linked())
        problems.extend(self.protocol_age())
        return problems

    def protocol_floor(self) -> list:
        """An installed neonize older than the one this co pins, as a problem.

        A listener in its own venv keeps whatever it was installed with, and
        WhatsApp refuses an old enough one at connect (405): neonize 0.4.3
        stopped linking at all in November 2026."""
        from packaging.version import Version

        installed, pinned = _neonize_versions()
        if not installed or not pinned or Version(installed) >= Version(pinned):
            return []
        return [f"neonize {installed} is installed; this co needs {pinned}, and WhatsApp refuses "
                f"older clients. Upgrade: {UPGRADE}"]

    def protocol_age(self) -> list:
        """The bundled WhatsApp protocol implementation, and whether it is old.

        neonize publishes no version for the whatsmeow snapshot compiled into
        its shared library, so this reads it out of the binary. A stale
        snapshot is how a working listener starts failing after WhatsApp
        changes something, and the failure does not name itself."""
        snapshot = self.protocol_snapshot()
        if snapshot is None:
            return []
        age_days = (time.time() - snapshot) / 86400
        if age_days < 180:
            return []
        return [
            f"The bundled WhatsApp protocol implementation is {int(age_days)} days old "
            f"({iso_utc(snapshot)[:10]}). WhatsApp changes it, and an old snapshot fails "
            "in ways that do not name themselves. Next: check for a newer neonize."
        ]

    def protocol_snapshot(self) -> Optional[float]:
        """Unix time of the whatsmeow snapshot inside neonize's shared library,
        or None when it cannot be read. Its Go pseudo-version carries the date:
        `go.mau.fi/whatsmeow@v0.0.0-20260709092057-73fe7355f59f`."""
        import re

        try:
            import neonize
        except ImportError:
            return None
        directory = Path(neonize.__file__).parent
        libraries = sorted(directory.glob("neonize-*.so")) + sorted(directory.glob("neonize-*.dll")) \
            + sorted(directory.glob("neonize-*.dylib"))
        pattern = re.compile(rb"whatsmeow@v[0-9.]+-(\d{14})-")
        for library in libraries:
            try:
                found = pattern.search(library.read_bytes())
            except OSError:
                continue
            if found:
                stamp = found.group(1).decode()
                try:
                    return time.mktime(time.strptime(stamp, "%Y%m%d%H%M%S"))
                except ValueError:
                    return None
        return None

    # ---- inbound -----------------------------------------------------------

    def run(self, inbox: Inbox, *, raw: bool = False, phone: str = "", transcribe: bool = False) -> None:
        """Hold the linked connection and write every message. Blocks.

        Also drains the outbox, because this process owns the only socket.
        With `phone` (digits, country code first), an unlinked device asks for
        an 8-character pairing code instead of showing a QR (#2161)."""
        _sdk()
        from neonize.client import NewClient
        from neonize.events import (ConnectedEv, ConnectFailureEv, DisconnectedEv,
                                    GroupInfoEv, JoinedGroupEv, KeepAliveRestoredEv,
                                    KeepAliveTimeoutEv, LoggedOutEv, MessageEv,
                                    PairStatusEv, StreamReplacedEv, TemporaryBanEv,
                                    UndecryptableMessageEv, ClientOutdatedEv)

        self.session_path.parent.mkdir(parents=True, exist_ok=True)
        client = NewClient(str(self.session_path))
        self._client = client
        stop = threading.Event()

        @client.event(ConnectedEv)
        def _on_connected(_client, _event) -> None:
            self._own_user, self._own_ids = self._read_identity(_client)
            # Both ids in the log: which id a group addresses us by is exactly
            # what you need to know when a mention did not register.
            others = sorted(self._own_ids - {self._own_user})
            also = f" (also {', '.join(others)})" if others else ""
            inbox.log(f"connected as {self._own_user or 'unknown'}{also}")
            inbox.record_connection("connected", account=self._own_user,
                                    ids=sorted(self._own_ids))

        if phone:
            asked = threading.Event()

            @client.event.qr
            def _pair_by_code(_client, _data) -> None:
                # The first QR means the socket is up and the device is not
                # linked; a code is asked for once, and later QRs stay unprinted.
                if not asked.is_set():
                    asked.set()
                    threading.Thread(target=self._pairing_code, args=(inbox, stop, phone),
                                     daemon=True).start()

        @client.event(PairStatusEv)
        def _on_paired(_client, event) -> None:
            inbox.log(f"paired {_jid_str(getattr(event, 'ID', None))}")

        # The socket has more ways to stop working than to work, and none of
        # them used to say anything. A listener whose phone unlinked it keeps
        # its process, prints nothing further, and receives nothing ever again
        # — so "nobody has messaged us" and "we were logged out yesterday"
        # produced identical evidence, which is the state this whole release
        # has been about.

        @client.event(LoggedOutEv)
        def _on_logged_out(_client, event) -> None:
            self._fatal(
                inbox, stop,
                f"logged out by the phone (reason {getattr(event, 'Reason', 'unknown')}). "
                "This device was unlinked under Settings > Linked devices. "
                "Next: co whatsapp listen — scan the QR again, or add --phone <number> "
                "for a code to type on the phone")

        @client.event(StreamReplacedEv)
        def _on_replaced(_client, _event) -> None:
            # WhatsApp allows one socket per linked device, so a second listener
            # on the same session silently takes this one's place.
            self._fatal(
                inbox, stop,
                "another client took this session over: WhatsApp allows one connection per "
                "linked device. Next: stop the other listener, then co whatsapp listen")

        @client.event(TemporaryBanEv)
        def _on_banned(_client, event) -> None:
            self._fatal(
                inbox, stop,
                f"temporarily banned by WhatsApp (code {getattr(event, 'Code', '?')}, "
                f"expires {getattr(event, 'Expire', '?')}). Nothing will arrive until it lifts.")

        @client.event(ConnectFailureEv)
        def _on_connect_failure(_client, event) -> None:
            self._connect_failed(inbox, stop, event)

        @client.event(ClientOutdatedEv)
        def _on_outdated(_client, _event) -> None:
            # Every reconnect would be refused the same way; only an upgrade helps.
            self._fatal(inbox, stop, outdated_message())

        @client.event(DisconnectedEv)
        def _on_disconnected(_client, _event) -> None:
            # Not fatal: the SDK reconnects. Logged because a gap is exactly
            # what a later "did we miss anything" question needs to see.
            inbox.log("disconnected; waiting for the socket to come back")
            inbox.record_connection("disconnected")

        @client.event(KeepAliveTimeoutEv)
        def _on_keepalive_timeout(_client, event) -> None:
            inbox.log(f"keepalive timed out ({getattr(event, 'ErrorCount', '?')} in a row)")

        @client.event(KeepAliveRestoredEv)
        def _on_keepalive_restored(_client, _event) -> None:
            inbox.log("keepalive restored")

        @client.event(MessageEv)
        def _on_message(_client, event) -> None:
            # A raising handler would surface as a Go-side panic and take the
            # whole process down, listener and all. A payload we cannot read is
            # one log line.
            if getattr(event.Info.MessageSource, "IsFromMe", False):
                self.keep_own(inbox, event, _client)
                return
            try:
                message = self.to_message(event)
            except Exception as exc:
                inbox.log(f"event not understood ({type(exc).__name__}: {exc}); skipped")
                return
            if message is None:
                return
            if raw:
                try:
                    message.raw = {"info": str(event.Info), "message": str(event.Message)}
                except Exception as exc:
                    inbox.log(f"raw payload of {message.id} not kept: {exc}")
            if message.kind == "history":
                self.read_history(inbox, message, event)
                return
            # Before `take`, because the queue record is what a consumer reads:
            # a path that arrives after delivery arrives after the answer.
            self.fetch_media(inbox, message, event, _client)
            if transcribe:
                self.transcribe_voice(inbox, message)
            self.take(inbox, message, raw=raw)

        # Things that happen to this account which are not somebody typing. They
        # become records with their own `kind` rather than log lines, because a
        # consumer reading a conversation back needs them — "he deleted that" and
        # "she was added" are part of what was said — and because the ones that
        # were only ever logged were invisible to everything except a person with
        # ssh. Only the ones actually about us raise `mentioned`.

        @client.event(UndecryptableMessageEv)
        def _on_undecryptable(_client, event) -> None:
            # Somebody sent something and we could not read it. This was the
            # worst silence left: the message exists, we know who and when, and
            # a consumer never learned it happened at all. An empty body is at
            # least a record; this was nothing.
            self._note(inbox, event, "undecryptable",
                       f"could not be decrypted ({getattr(event, 'DecryptFailMode', '')})".strip())

        @client.event(JoinedGroupEv)
        def _on_joined(_client, event) -> None:
            # The issue that asked for this called it the moment a consumer most
            # wants to know, and it is right: it is the bot's first sight of a
            # room. Addressed to us by definition — nobody else was added.
            info = getattr(event, "GroupInfo", None)
            chat = _jid_str(getattr(info, "JID", None))
            name = str(getattr(info, "GroupName", None) or getattr(info, "Name", "") or "")
            self.take(inbox, Message(
                id=f"joined-{chat}-{int(time.time())}", chat=chat, sender="", sender_name="",
                text=f"added to {name}".strip(), kind="joined", quoted=None,
                mentioned=True, at=iso_utc(), thread=None))

        @client.event(GroupInfoEv)
        def _on_group_info(_client, event) -> None:
            chat = _jid_str(getattr(event, "JID", None))
            what = "renamed" if str(getattr(event, "Name", "") or "") else "changed"
            self.take(inbox, Message(
                id=f"group-{chat}-{int(time.time())}", chat=chat,
                sender=_jid_str(getattr(event, "Sender", None)), sender_name="",
                text=f"group {what}", kind="group-info", quoted=None,
                mentioned=False, at=iso_utc(), thread=None))

        sender = threading.Thread(target=self._drain_outbox, args=(inbox, stop), daemon=True)
        sender.start()
        try:
            client.connect()
        finally:
            stop.set()
        if self._fatal_reason:
            raise ListenerStopped(self._fatal_reason)

    def _note(self, inbox: Inbox, event, kind: str, text: str) -> None:
        """Record something that carries a MessageInfo but is not a message body.

        Never raises: this runs inside an SDK callback, where an exception is a
        Go-side panic that ends the listener. A note we could not write is a log
        line; it must not cost the connection.
        """
        try:
            source = event.Info.MessageSource
            if source.IsFromMe:
                return
            chat, sender = _jid_str(source.Chat), _jid_str(source.Sender)
            self.take(inbox, Message(
                id=str(event.Info.ID), chat=chat, sender=sender,
                sender_name=self.name_of(sender), text=text, kind=kind, quoted=None,
                # A direct one is for us by existing; in a group, nothing in it
                # says it was addressed to us, so it joins the record quietly.
                mentioned=not source.IsGroup,
                at=_iso(getattr(event.Info, "Timestamp", None)), thread=None))
        except Exception as exc:
            inbox.log(f"{kind} event not recorded ({type(exc).__name__}: {exc})")

    def _connect_failed(self, inbox: Inbox, stop: threading.Event, event) -> None:
        """A refused connect: a log line, or the end of the listener for a 405."""
        reason = getattr(event, "Reason", "?")
        if reason == CLIENT_OUTDATED:
            self._fatal(inbox, stop, outdated_message())
            return
        inbox.log(f"connect failed: {reason} {getattr(event, 'Message', '')}".strip())

    def _pairing_code(self, inbox: Inbox, stop: threading.Event, phone: str) -> None:
        """Print the code the phone types in. A QR rotates every ~20 s and has to be
        seen; this lasts minutes and can be sent as text (#2161).

        Runs on its own thread, outside the SDK callback that started it, so a
        refusal is caught here and ends the listener with WhatsApp's reason.
        """
        try:
            code = self._client.PairPhone(phone, show_push_notification=True)
        except Exception as exc:
            self._fatal(inbox, stop, f"WhatsApp gave no pairing code for {phone}: {exc}. "
                                     "Check the number has a WhatsApp account, or run "
                                     "co whatsapp listen without --phone and scan the QR")
            return
        inbox.log(f"pairing code issued for {phone}")
        print(f"Pairing code: {code}\n"
              f"On the phone with +{phone}: WhatsApp > Settings > Linked devices > Link a device > "
              f"Link with phone number instead, then type the code. It lasts a few minutes.",
              file=sys.stderr, flush=True)

    def _fatal(self, inbox: Inbox, stop: threading.Event, reason: str) -> None:
        """Record why this listener can never receive again, and wind it down.

        Not every disconnection is fatal — the SDK reconnects from most of them,
        and those are log lines. These three are not: being unlinked, having the
        session taken by another client, and being banned all leave a process
        that holds a socket, prints nothing, and will never see another message.
        Staying up in that state is what made "nobody has messaged us"
        indistinguishable from "we were logged out yesterday".

        Never raises: this runs inside an SDK callback, where an exception is a
        Go-side panic. It records the reason, asks the connection to stop, and
        `run` raises on the way out where a caller can act on it.
        """
        inbox.log(f"listener stopped: {reason}")
        inbox.record_connection("stopped", reason=reason)
        self._fatal_reason = reason
        stop.set()
        try:
            self._client.disconnect()
        except Exception as exc:
            inbox.log(f"disconnect after stopping failed: {exc}")

    def name_of(self, jid: str) -> str:
        """What this sender is called, from the contacts whatsmeow already synced.

        `126121882435737@lid` tells nobody who spoke, and every consumer was
        otherwise going to build the same cache — we already maintain one for
        Lark, for the same reason, and it is a recurring source of "who said
        this?".

        Entirely local: `whatsmeow_contacts` holds ~2000 rows after history
        sync, keyed by both `@s.whatsapp.net` and `@lid`, and
        `whatsmeow_lid_map` bridges the two when only one side is present. No
        API call, so a name costs a point lookup on a file we already have open
        rather than a round trip on the path every message takes.

        Read per message rather than cached: names change, and a stale name is
        worse than an opaque id because it reads as authoritative. SQLite point
        lookups at this size are not worth a staleness bug.
        """
        user = _user_of(jid)
        if not user:
            return ""
        users = [user, *self._aliases(user)]
        saved = saved_name(users)
        if saved or not self.session_path.exists():
            return saved
        import sqlite3

        try:
            with sqlite3.connect(f"file:{self.session_path}?mode=ro", uri=True) as db:
                for candidate in users:
                    name = self._name_row(db, candidate)
                    if name:
                        return name
        except sqlite3.Error:
            # Not whatsmeow's database, or mid-write. A missing name is a
            # missing name; it must never cost the message.
            return ""
        return ""

    def caller_identity(self, jid: str) -> str:
        """`whatsapp:+<phone>` for an authenticated sender, or "" when no phone is known (#3340).

        The sender JID comes from the linked-device session, not the message. A
        LID shares no digits with the phone the owner listed, so it is resolved
        through the session's LID map. A LID with no single phone there stays
        unresolved, and the trust check treats it as a stranger."""
        user, _, server = str(jid or "").partition("@")
        user = user.split(":", 1)[0]
        if server == USER_SERVER and user.isdigit():
            return f"whatsapp:+{user}"
        if server == "lid":
            phones = {other for other in self._aliases(user) if other.isdigit()}
            if len(phones) == 1:
                return f"whatsapp:+{phones.pop()}"
        return ""

    @staticmethod
    def chat_identity(chat: str) -> str:
        """`whatsapp:<n>@g.us` for a group chat, "" for a direct one."""
        return f"whatsapp:{chat}" if str(chat).endswith(f"@{GROUP_SERVER}") else ""

    def contact_name(self, jid: str) -> str:
        """The name the owner saved for this id with `contacts add`, or "" (#2964).

        A sender in a migrated group arrives as a LID, which shares no digits
        with the number the contact was saved under; the session's LID map
        joins the two."""
        user = _user_of(jid)
        return saved_name([user, *self._aliases(user)]) if user else ""

    def _aliases(self, user: str) -> list:
        """The other id this account goes by: the number for a LID, the LID for a number."""
        if not self.session_path.exists():
            return []
        import sqlite3

        try:
            with sqlite3.connect(f"file:{self.session_path}?mode=ro", uri=True) as db:
                rows = db.execute("select pn from whatsmeow_lid_map where lid = ? "
                                  "union select lid from whatsmeow_lid_map where pn = ?",
                                  (user, user)).fetchall()
        except sqlite3.Error:
            return []
        return [str(other) for (other,) in rows]

    @staticmethod
    def _name_row(db, user: str) -> str:
        """The best name on a contact row: the one a person would recognise."""
        for (full, first, push, business) in db.execute(
                "select full_name, first_name, push_name, business_name "
                "from whatsmeow_contacts where their_jid like ? limit 1", (f"{user}@%",)):
            for candidate in (full, business, first, push):
                if candidate and str(candidate).strip() and str(candidate) != "None":
                    return str(candidate).strip()
        return ""

    @staticmethod
    def _read_identity(client) -> tuple:
        """Our phone number, and every id that means us.

        WhatsApp is migrating accounts to LID addressing (`…@lid`), and a LID
        shares no digits with the phone number it belongs to — the linked device
        this was found on holds `61410724095@s.whatsapp.net` and
        `132754033377342@lid` for the same account. In a migrated group an
        @mention carries the LID, so reading only `Device.JID` made a real
        mention arrive as `mentioned: False`: the bot sat silent while the
        person who addressed it watched nothing happen, which is the failure
        that costs the most because it looks like nothing went wrong.

        Both ids stay live. Groups migrate at different times and older ones
        still carry the number, so this is a set, not a replacement.
        """
        try:
            me = client.get_me()
        except Exception:
            return "", frozenset()
        phone = _user_of(_jid_str(getattr(me, "JID", None)))
        lid = _user_of(_jid_str(getattr(me, "LID", None)))
        return phone, frozenset(i for i in (phone, lid) if i)

    def to_message(self, event, *, raw: bool = False, own: bool = False) -> Optional[Message]:
        """A MessageEv as a Message, or None for an event that is not someone
        talking to us. `own` builds one for the user's own message instead, for
        `keep_own`; it is never delivered."""
        from neonize.utils.message import extract_text

        source = event.Info.MessageSource
        # Our own messages come back over the same socket. Delivering them would
        # answer ourselves, and the answer would arrive as another message.
        if bool(source.IsFromMe) != own:
            return None

        text = extract_text(event.Message) or ""
        context = _context_info(event.Message)
        kind = _kind(event.Message)
        if kind == PROTOCOL_ONLY and not text:
            # Delivery metadata alone. A sender's first group message comes as
            # this frame and then the text under the same id; recording the
            # frame made the text a "duplicate", and it was lost (#1837).
            return None
        # An edit arrives as a whole message with a flag on the envelope rather
        # than as its own event. A consumer that treats it as new text answers
        # the correction as though it were a fresh question; one that can see it
        # is an edit can go and look at what it replaced.
        if getattr(event, "IsEdit", False):
            kind = "edit"
        quoted = _quoted_reference(context, self._own_ids) or _target_reference(event.Message, kind, self._own_ids)
        chat = _jid_str(source.Chat)
        sender = _jid_str(source.Sender)

        if kind == "reaction":
            # Somebody put an emoji on a message — including the ones this bot
            # puts on its own queue, which come back over the same socket. It is
            # worth recording and is not a question, so it is never addressed to
            # us and a mention_only channel never wakes a consumer for it.
            mentioned = False
        elif source.IsGroup:
            mentioned = self._addressed_in_group(text, context, quoted)
        else:
            # A direct message is addressed to us by existing.
            mentioned = True

        return Message(
            id=str(event.Info.ID),
            chat=chat,
            sender=sender,
            text=text,
            kind=kind,
            quoted=quoted,
            sender_name=self.name_of(sender),
            mentioned=mentioned,
            at=_iso(getattr(event.Info, "Timestamp", None)),
            thread=None,
            raw=None,
        )

    def _addressed_in_group(self, text: str, context, quoted=None) -> bool:
        """Whether a group message is for us. Three ways, the same three every
        other group gateway settled on: a real @mention, a reply to something we
        said, and our own number written in the text.

        Each of the three is checked against every id the account answers to —
        its phone number and its LID — because which one a group uses is the
        group's choice, not ours.

        The reply arm reads `quoted["from_me"]`, the same value the record
        carries, rather than recomputing it. Two copies of "was this addressed
        to us" can disagree, and when they do the record says one thing and the
        behaviour does another — which is precisely the state that made a
        `mentioned: false` on a reply impossible to argue with either way.

        With no known ids — before the connection is up — nothing counts as
        addressed. A group channel with mention_only stays quiet, which is the
        failure that costs nothing."""
        own = self._own_ids
        if not own:
            return False
        if quoted and quoted.get("from_me"):
            return True
        if context is not None:
            for mentioned_jid in getattr(context, "mentionedJID", None) or []:
                if _user_of(mentioned_jid) in own:
                    return True
            # The same signal read straight from the context. A quoted reference
            # needs a stanzaID to be worth carrying, and this does not: a reply
            # whose contextInfo is shaped in some way we did not expect still
            # counts as one, rather than being silently downgraded to "not for
            # us" because one field was missing.
            if _user_of(getattr(context, "participant", "")) in own:
                return True
        return any(one in (text or "") for one in own)

    def fetch_media(self, inbox: Inbox, message: Message, event, client) -> None:
        """Save the bytes of a media message, while its keys are still in hand.

        There is no later. The media keys live in the protobuf envelope and
        `to_message` keeps none of it, so a `download <id>` command issued
        afterwards would have nothing to download from -- and WhatsApp drops the
        bytes from its own servers after a while regardless. The moment the
        event arrives is the only moment the file is reachable, so this runs
        there, and the path goes on the record the consumer reads.

        Never raises: this is called from the MessageEv handler, where an
        exception is a Go-side panic that ends the listener. A failure is
        recorded on the message, because "the photo could not be fetched" is
        something the consumer must be able to say, and a missing file it reads
        as an empty document is worse than an error.
        """
        if message.kind not in MEDIA_KINDS:
            return
        message.attachments = _references(event.Message, message.kind)
        directory = inbox.root / "media"
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", message.id) or "message"
        mime = _mime_of(event.Message, message.kind)
        file_name = _file_name_of(event.Message) if message.kind == "document" else ""
        target = directory / f"{safe}{_media_suffix(message.kind, file_name, mime)}"
        variant = _variant_of(event.Message, message.kind)
        declared = int(getattr(variant, "fileLength", 0) or 0)
        if declared > MEDIA_MAX_BYTES:
            # Not fetched on arrival, so an inbox cannot fill a disk; the keys
            # are on the record, so the owner can still fetch it (#3079).
            message.media = {"skipped": "too large to fetch on arrival", "size": declared,
                             "next": f"co {self.name} download {message.id}"}
            if file_name:
                message.media["name"] = file_name
            inbox.log(f"media of {message.id} is {declared} bytes; not fetched on arrival. "
                      f"Next: co {self.name} download {message.id}")
            return
        try:
            directory.mkdir(parents=True, exist_ok=True)
            client.download_any(event.Message, str(target))
            size = target.stat().st_size if target.is_file() else 0
            if not size:
                raise RuntimeError("the download wrote no bytes")
            if size > MEDIA_MAX_BYTES:
                target.unlink(missing_ok=True)
                raise RuntimeError(f"{size} bytes is over the {MEDIA_MAX_BYTES}-byte limit")
        except Exception as exc:
            target.unlink(missing_ok=True)
            message.media = {"error": f"{type(exc).__name__}: {exc}"}
            inbox.log(f"media of {message.id} not fetched: {exc}")
            return
        message.media = {"path": str(target), "mime": mime, "size": size}
        if file_name:
            message.media["name"] = file_name
        inbox.log(f"media of {message.id} saved to {target} ({size} bytes)")

    def transcribe_voice(self, inbox: Inbox, message: Message) -> None:
        """Put a voice note's words in `text`, so an agent can answer it (#1861).

        Only with `listen --transcribe`, because each one calls a model and
        costs credits. The transcript goes in before `take`, so a consumer
        reads it as it reads typed text, with `transcribed: true` to say it
        was spoken. Never raises: a failure leaves the record as it was, with
        `media.transcript_error`, and the file is still there to listen to.
        """
        path = (message.media or {}).get("path") if message.kind == "audio" else None
        if not path:
            return
        try:
            from ..transcribe import transcribe

            words = (transcribe(path) or "").strip()
            if not words:
                raise RuntimeError("the model heard no words")
        except Exception as exc:
            message.media["transcript_error"] = f"{type(exc).__name__}: {exc}"
            inbox.log(f"voice note {message.id} not transcribed: {exc}")
            return
        message.text = words
        message.transcribed = True
        inbox.log(f"voice note {message.id} transcribed ({len(words)} characters)")

    def read_history(self, inbox: Inbox, message: Message, event) -> None:
        """Expand a group history bundle into the messages it holds (#2853).

        WhatsApp sends it once, about a second after someone adds this account
        to a group with "share recent messages" on. Each message goes into the
        log as `history: true`, with its own sender, time and kind, and nothing
        is queued: an agent can read what was said before it arrived, and
        nobody gets an answer to a question asked last week. The bundle itself
        is recorded the same way, saying how many it held or why they could
        not be read. Media in them keeps what `download` needs.

        Never raises: this runs in the MessageEv handler.
        """
        ref = reference(event.Message.messageHistoryBundle, "history")
        try:
            if ref is None:
                raise RuntimeError("the bundle names no file")
            shared = [self._history_message(entry, message.chat)
                      for entry in history_entries(decrypt(fetch(ref), ref))]
            fresh = inbox.record_history([m for m in shared if m is not None])
            message.text = f"shared {fresh} earlier messages of this group; they are in the log as history"
        except Exception as exc:  # in the Go callback, a raise ends the listener
            message.text = f"shared earlier messages of this group, which could not be read: {exc}"
        inbox.log(f"history bundle {message.id} in {message.chat}: {message.text}")
        message.mentioned, message.history, message.attachments = False, True, [ref] if ref else None
        inbox.record_history([message])

    def _history_message(self, entry: bytes, chat: str) -> Optional[Message]:
        """One shared WebMessageInfo as a history Message; None for another chat's."""
        from neonize.proto.waWeb.WAWebProtobufsWeb_pb2 import WebMessageInfo
        from neonize.utils.message import extract_text

        info = WebMessageInfo.FromString(entry)
        if info.key.remoteJID and _user_of(info.key.remoteJID) != _user_of(chat):
            return None   # a bundle for this group speaks only for this group
        sender = info.participant or info.key.participant or info.key.remoteJID
        kind = _kind(info.message)
        return Message(id=info.key.ID, chat=chat, sender=sender, text=extract_text(info.message) or "",
                       at=_iso(info.messageTimestamp), kind=kind, mentioned=False, history=True,
                       sender_name=self.name_of(sender) or info.pushName,
                       attachments=_references(info.message, kind))

    def keep_own(self, inbox: Inbox, event, client) -> None:
        """Record what the user typed on their own phone, without queueing it.

        Every IsFromMe event used to be dropped, so the bot would never answer
        itself -- and with it went everything the user said in their own chats,
        which is the part a notebook built on the user's words needs most. It is
        appended to own.jsonl, a record file no consumer reads, so nothing
        answers it. The agent's own replies arrive here too; sent.jsonl names
        them, and a reader that wants only the user leaves those ids out.

        Never raises, for the same reason as `fetch_media`: this runs inside the
        MessageEv handler.
        """
        try:
            message = self.to_message(event, own=True)
            if message is None:
                return
            if any(row.get("id") == message.id for row in inbox.own_records()):
                return   # WhatsApp retries; the same message twice is one record
            self.fetch_media(inbox, message, event, client)
            inbox.record_own(message)
        except Exception as exc:
            inbox.log(f"own message not kept ({type(exc).__name__}: {exc})")

    def take(self, inbox: Inbox, message: Message, *, raw: bool = False) -> bool:
        """Put a message in the queue, and mark it as seen where it was asked.

        Delivering and marking belong together: the mark has to follow the same
        "was this new" answer the queue gave, or a message WhatsApp retried gets
        a second receipt for work nobody is doing twice.
        """
        if message.quoted and not message.quoted.get("text") and message.kind in TARGET_FIELDS:
            # A reaction's key names its message, not what it said; the log has that.
            target = inbox.lookup(message.quoted["id"])
            if target is not None:
                message.quoted = {**message.quoted, "text": target.text, "kind": target.kind}
        if not inbox.deliver(message, raw=raw):
            inbox.log(f"duplicate {message.id} dropped")
            return False
        inbox.log(f"received {message.id} chat={message.chat} sender={message.sender}")
        self._mark(inbox, message, SEEN)
        return True

    def _mark(self, inbox: Inbox, message: Message, emoji: str) -> None:
        """React on a queued message, on our own connection, never raising.

        This runs inside the MessageEv handler, where an exception is a Go-side
        panic that ends the listener. A receipt is never worth the process, and
        a mark that did not go out is a log line — the message is already
        safely in the queue by the time we get here.
        """
        if not reactions_enabled() or not message.mentioned:
            return
        try:
            sent = self._react_now(message.chat, message.id, emoji, message.sender)
        except Exception as exc:
            inbox.log(f"{emoji} on {message.id} not sent: {exc}")
            return
        # Logged on success as well as failure, and with the id the platform
        # gave back. Silence here would mean "sent" and "never attempted" look
        # the same in the log, which is the failure mode this whole release has
        # been about — and a receipt nobody can verify is not a receipt.
        inbox.log(f"{emoji} on {message.id} sent as {sent or 'no id'}")

    # ---- outbound ----------------------------------------------------------

    def react(self, chat: str, message_id: str, emoji: str, *, sender: str = "",
              mine: bool = False) -> str:
        """Put our reaction on a message, replacing whichever we left before.
        An empty emoji takes our reaction off.

        Queued like a send, because the caller is usually `reply` in another
        process and the listener owns the only socket. `mine` marks a message
        this account sent: WhatsApp addresses a reaction by who sent the
        message, and in a group that is us, not the chat."""
        return self._queue({"kind": "reaction", "chat": chat, "message_id": message_id,
                            "emoji": emoji, "sender": sender, "mine": mine})

    sends_media = True

    def attachment(self, *, image: Optional[str] = None, file: Optional[str] = None) -> Optional[dict]:
        """What `--image` or `--file` would send, checked; None for a text send.

        Raises ValueError, naming the fix, for anything WhatsApp would refuse or
        mangle, so nothing is queued that the listener would then fail on.
        """
        if image and file:
            raise ValueError("Send one of --image or --file, not both; send twice for two attachments")
        given = image or file
        if not given:
            return None
        path = Path(given).expanduser().resolve()
        if not path.is_file():
            raise ValueError(f"No file at {path}")
        size = path.stat().st_size
        if size == 0:
            raise ValueError(f"{path.name} is empty; nothing to send")
        if image:
            head = path.read_bytes()[:16]
            mime = next((m for magic, m in _IMAGE_MAGIC if head.startswith(magic)), None)
            if mime is None and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
                mime = "image/webp"
            if mime is None:
                raise ValueError(f"{path.name} is not a JPEG, PNG or WebP picture, so WhatsApp will "
                                 "not show it inline. Send it as a document: --file")
            if size > IMAGE_LIMIT_BYTES:
                raise ValueError(f"{path.name} is {size // (1024 * 1024)} MB; WhatsApp shows pictures up "
                                 f"to {IMAGE_LIMIT_BYTES // (1024 * 1024)} MB. Send it as a document: --file")
            return {"kind": "image", "path": str(path), "size": size, "mime": mime, "name": path.name}
        if size > FILE_LIMIT_BYTES:
            raise ValueError(f"{path.name} is {size // (1024 * 1024)} MB; the limit for a document "
                             f"is {FILE_LIMIT_BYTES // (1024 * 1024)} MB")
        import mimetypes
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        return {"kind": "document", "path": str(path), "size": size, "mime": mime, "name": path.name}

    def resolve_chat(self, target: str) -> tuple:
        """(chat id, phone to check first) for a JID, a saved contact name, a phone number or a group's name.

        A group's name is the last thing tried, because only the listener
        knows which groups this account is in (#3419)."""
        try:
            return resolve_chat(target)
        except ValueError as no_contact:
            try:
                groups = self.groups()
            except RuntimeError:
                raise no_contact from None
            return pick_group(groups, target), ""

    def groups(self) -> list:
        """The groups this account is in, live from WhatsApp: chat, name and member count (#3419)."""
        return self._request({"kind": "groups"})["groups"]

    def lookup(self, phones: list) -> list:
        """Whether each number is on WhatsApp, and who it is. Sends nothing to them (#2964)."""
        return self._request({"kind": "lookup", "phones": list(phones)})["results"]

    def mention_ids(self, targets: list) -> list:
        """Chat ids for `--mention`: a number, a chat id or a saved contact name (#1862)."""
        ids = []
        for target in targets:
            chat, _ = self.resolve_chat(target)
            if not chat.endswith(("@s.whatsapp.net", "@lid")):
                raise ValueError(f"{target!r} is not a person, so it cannot be @mentioned. "
                                 "Next: co whatsapp contacts ls")
            ids.append(chat)
        return ids

    def send(self, chat: str, text: str, *, reply_to: Optional[str] = None, fresh: bool = False,
             plain: bool = False, image: Optional[str] = None, file: Optional[str] = None,
             phone: str = "", mentions: Optional[list] = None) -> str:
        """Send text to a chat. Returns the new message id.

        The listener owns the connection, so this hands the request over and
        waits for its answer. `fresh` is `reply --again`; WhatsApp does not
        dedupe on its side, so it changes nothing here and is accepted so every
        provider takes the same arguments.

        The text is read as Markdown unless `plain`, because the thing writing
        it is usually a model and a model writes Markdown. Sending it through
        untranslated is how `**ready**` reaches somebody's phone with the
        asterisks still on it.
        """
        media = self.attachment(image=image, file=file)
        caption = text if plain else to_whatsapp(text)
        if mentions:
            if media:
                raise RuntimeError("--mention goes with text, not with a picture or file yet; nothing was sent")
            self._listener_handles("@mention people", MENTION_LISTENER_SINCE)
            caption = with_mentions(caption, mentions)
            return self._queue({"chat": chat, "text": caption, "reply_to": reply_to, "phone": phone,
                                "mentions": list(mentions)})
        if media:
            self._listener_handles("send pictures or files", MEDIA_LISTENER_SINCE)
            # The listener reads the file from this absolute path (#1856).
            return self._queue({"kind": media["kind"], "chat": chat, "path": media["path"],
                                "name": media["name"], "mime": media["mime"], "caption": caption,
                                "reply_to": reply_to, "phone": phone})
        return self._queue({"chat": chat, "text": caption, "reply_to": reply_to, "phone": phone})

    def _listener_handles(self, what: str, since: str) -> None:
        """Refuse before queueing when the running listener is older than `since`.

        The listener can be a different install from this `co` (its own venv,
        started weeks ago), and it is the one that performs the request."""
        from packaging.version import Version

        inbox = Inbox(self.name)
        pid = inbox.listener_pid()
        # -1 is a lock that is held with no pid written anywhere. A listener of
        # this release writes listen.pid the moment it takes the lock, so that
        # lasts an instant; one that stays is a listener from before listen.pid
        # and listener.json, which is older than any `since` here. It used to be
        # waved through, and it answered a picture with only "'text'" (#3732).
        deadline = time.monotonic() + _PID_WAIT_SECONDS
        while pid is not None and pid < 0 and time.monotonic() < deadline:
            time.sleep(_SEND_POLL)
            pid = inbox.listener_pid()
        if pid is None:
            return
        version = inbox.listener_version(pid) if pid >= 0 else None
        if version and Version(version) >= Version(since):
            return
        running = f"runs {version}" if version else "started before version tracking"
        which = f"pid {pid}" if pid >= 0 else "pid not recorded"
        raise RuntimeError(f"the running listener ({which}) {running}, older than {since}, and cannot "
                           f"{what}; nothing was sent. Next: co {self.name} listen --restart")

    def render(self, text: str) -> str:
        """The exact characters WhatsApp will receive, given Markdown.

        Exposed so a caller can write the same string into `sent.jsonl` that
        went over the wire. It is not idempotent — `*bold*` is Markdown italic
        and would move to `_bold_` on a second pass — so whoever renders must
        then send with `plain=True`.
        """
        return to_whatsapp(text)

    def edit(self, chat: str, message_id: str, text: str, *, plain: bool = False) -> str:
        """Replace the text of a message we sent. Returns the edit's own id.

        WhatsApp only lets an account edit its own messages — `build_edit`
        stamps `fromMe=True` and the server checks it — so this cannot be used
        to rewrite what somebody else said.
        """
        return self._queue({"kind": "edit", "chat": chat, "message_id": message_id,
                            "text": text if plain else to_whatsapp(text)})

    def revoke(self, chat: str, message_id: str, *, sender: str = "") -> str:
        """Delete a message for everyone. Returns the revocation's own id.

        `sender` is who sent the message being deleted, which is what decides
        whether this is "delete mine" or an admin deleting someone else's: an
        empty sender means us. WhatsApp settles the second case on its side and
        answers with an error when the account is not an admin of that group.
        """
        return self._queue({"kind": "revoke", "chat": chat, "message_id": message_id,
                            "sender": sender})

    def create_group(self, subject: str, phones: list) -> dict:
        """Start a group with these people. Returns the chat and, per person, what happened."""
        return self._request({"kind": "group_create", "subject": subject, "phones": list(phones)})

    def add_to_group(self, chat: str, phones: list) -> dict:
        """Add people to a group this account administers. Same shape as create_group."""
        return self._request({"kind": "group_add", "chat": chat, "phones": list(phones)})

    def _queue(self, payload: dict) -> str:
        """Hand one outbound request to the listener; its answer is a message id."""
        return str(self._request(payload).get("id", ""))

    def _request(self, payload: dict) -> dict:
        """Hand one outbound request to the listener and wait for its answer."""
        inbox = Inbox(self.name)
        spool = inbox.root / "outbox"
        spool.mkdir(parents=True, exist_ok=True)
        ticket = f"{int(time.time() * 1000)}-{uuid.uuid4().hex}"
        request = spool / f"{ticket}.json"
        answer = spool / f"{ticket}.result"
        _publish(request, payload)

        try:
            result = _await(answer, SEND_TIMEOUT_SECONDS)
        except BaseException:
            # Ctrl-C or a signal while waiting: the caller is about to be told
            # nothing was sent, so nothing may be.
            request.unlink(missing_ok=True)
            raise
        if result is None:
            # Withdraw, in one atomic step. The listener claims a request by
            # renaming it; exactly one of that rename and this unlink can
            # succeed, so either the request is gone for good before the
            # failure is reported, or the listener already has it and the
            # truthful answer is to wait for what it says. Before this, the
            # request could be picked up between "gave up" and the cleanup
            # and go out after the caller was told it had failed.
            try:
                os.unlink(request)
            except FileNotFoundError:
                result = _await(answer, SEND_TIMEOUT_SECONDS)
                if result is None:
                    answer.unlink(missing_ok=True)
                    raise RuntimeError(
                        f"The listener took the message but has not said in "
                        f"{int(2 * SEND_TIMEOUT_SECONDS)}s whether it went out; it may have. "
                        "Look before sending it again. Next: co whatsapp log"
                    ) from None
            else:
                answer.unlink(missing_ok=True)
                raise RuntimeError(
                    f"No listener answered in {int(SEND_TIMEOUT_SECONDS)}s, so nothing was sent. "
                    "WhatsApp allows one connection per linked device, so sending goes through the "
                    "listener rather than opening a second one. Next: co whatsapp listen"
                )
        if result.get("error"):
            raise RuntimeError(_answer_error(self.name, payload, result["error"]))
        return result

    def _drain_outbox(self, inbox: Inbox, stop: threading.Event) -> None:
        """Send what other processes queued. Runs in the listener."""
        spool = inbox.root / "outbox"
        spool.mkdir(parents=True, exist_ok=True)
        while not stop.is_set():
            for request in sorted(spool.glob("*.json")):
                # Claim before reading, by rename: the sender withdraws by
                # unlinking the same name, and only one of the two can win.
                taken = request.with_suffix(".taken")
                try:
                    os.rename(request, taken)
                except FileNotFoundError:
                    continue  # withdrawn by a sender that gave up
                if _abandoned(request.name):
                    # Its sender stopped waiting long ago and told its caller
                    # it failed. A listener started nine minutes later sent it
                    # anyway, the tester found; it must not.
                    taken.unlink(missing_ok=True)
                    inbox.log(f"outbox request {request.name} abandoned by its sender; not sent")
                    continue
                payload = _collect(taken)
                if payload is None:
                    # Not ours, or not written by `send`. One log line, gone.
                    taken.unlink(missing_ok=True)
                    inbox.log(f"outbox file {request.name} is not a send request; discarded")
                    continue
                answer = request.with_suffix(".result")
                try:
                    outcome = self._perform(payload)
                    # A send answers with an id; a group change answers with
                    # the chat and one line per person.
                    _publish(answer, outcome if isinstance(outcome, dict) else {"id": outcome})
                except Exception as exc:
                    _publish(answer, {"error": str(exc)})
                    inbox.log(f"send to {payload.get('chat')} failed ({payload.get('kind') or 'text'} request {request.name}): {exc}")
            stop.wait(_SEND_POLL)

    def _perform(self, payload: dict) -> str:
        """One queued request, on the listener's own connection.

        A request with no kind is a send: the spool carried nothing but sends
        before reactions existed, and a listener that has not been restarted
        yet may still be draining one."""
        try:
            kind = payload.get("kind")
            if kind not in REQUEST_KINDS:
                raise RuntimeError(f"this listener does not perform {kind!r} requests; it is older than "
                                   f"the co that asked. Next: co {self.name} listen --restart")
            if kind == "lookup":
                return {"results": [self._lookup_now(phone) for phone in payload["phones"]]}
            if kind == "groups":
                return {"groups": self._groups_now()}
            if payload.get("phone"):
                # Given a number, not a WhatsApp id: only an account WhatsApp
                # confirms gets the message, at the id WhatsApp gives for it.
                payload = {**payload, "chat": self._account_of(payload["phone"])}
            if kind == "reaction":
                return self._react_now(payload["chat"], payload["message_id"],
                                       payload["emoji"], payload.get("sender", ""),
                                       mine=payload.get("mine", False))
            if kind == "edit":
                return self._edit_now(payload["chat"], payload["message_id"], payload["text"])
            if kind == "revoke":
                return self._revoke_now(payload["chat"], payload["message_id"],
                                        payload.get("sender", ""))
            if kind == "group_create":
                return self._group_now(payload["phones"], subject=payload["subject"])
            if kind == "group_add":
                return self._group_now(payload["phones"], chat=payload["chat"])
            if kind in ("image", "document"):
                return self._media_now(payload)
            if not isinstance(payload.get("text"), str):
                # A send with nothing to send failed as KeyError('text') and told
                # the person only the key's name (#3859).
                raise ValueError("this send request has no text, so nothing was sent. "
                                 "Next: co whatsapp send <chat> \"<text>\", or --file for a picture or file")
            return self._send_now(payload["chat"], payload["text"], payload.get("reply_to"),
                                  payload.get("mentions"))
        except Exception as exc:
            raise RuntimeError(_sending_failed(exc)) from exc

    def _react_now(self, chat: str, message_id: str, emoji: str, sender: str,
                   *, mine: bool = False) -> str:
        """The actual reaction, on the listener's own connection.

        `sender` is whoever sent the message being reacted to — WhatsApp needs
        it to address the reaction, and in a direct chat it is the chat itself.
        For our own message it is us, which is the account's JID, not the chat.
        """
        if self._client is None:
            raise RuntimeError("not connected")
        to = _build_jid(chat)
        author = self._client.get_me().JID if mine else _build_jid(sender or chat)
        reaction = self._client.build_reaction(to, author, message_id, emoji)
        result = self._client.send_message(to, reaction)
        return str(getattr(result, "ID", "") or "")

    def _group_now(self, phones: list, *, subject: str = "", chat: str = "") -> dict:
        """Create a group, or add to one, and say what happened to each person.

        WhatsApp reports success for the group as a whole while quietly not
        adding a number whose privacy settings forbid it, so the caller would
        report a group the client is not in (#1617). Every number gets its own
        outcome, and "no account" is told apart from "refused".
        """
        if self._client is None:
            raise RuntimeError("not connected")
        digits = [_digits(phone) for phone in phones]
        found = {_digits(r.Query): r for r in self._client.is_on_whatsapp(*[f"+{d}" for d in digits])}
        outcomes, jids = {}, []
        for d in digits:
            hit = found.get(d)
            if hit is None or not hit.IsIn:
                outcomes[d] = "no WhatsApp account"
            else:
                jids.append(hit.JID)
        if subject:
            info = self._client.create_group(subject, jids)
            group, results = info.JID, info.Participants
        else:
            group = _build_jid(chat)
            results = self._client.update_group_participants(group, jids, _add_participants())
        needs_invite = False
        for p in results:
            d = _digits(p.PhoneNumber.User or p.JID.User)
            if d not in digits:
                continue  # the creator's own entry
            outcomes[d] = _participant_outcome(p.Error)
            needs_invite |= p.Error == 403
        for d in digits:
            # Not listed at all is not the same as added — saying "added" here
            # would be the very report #1617 is about.
            outcomes.setdefault(d, "not confirmed: WhatsApp's answer did not list this number")
        result = {"chat": _jid_str(group),
                  "participants": [{"phone": d, "outcome": outcomes[d]} for d in digits]}
        if needs_invite:
            result["invite_link"] = self._client.get_group_invite_link(group)
        return result

    def _groups_now(self) -> list:
        """Every group this account is in, as WhatsApp lists them now.

        The name used to appear only in the "added to …" record of a group
        joined while the listener ran, so an agent asked to send to a group
        by name had to grep raw logs, and could not tell "not in that group"
        from "name never recorded" (#3419)."""
        if self._client is None:
            raise RuntimeError("not connected")
        found = []
        for info in self._client.get_joined_groups():
            name = getattr(getattr(info, "GroupName", None), "Name", "") or ""
            found.append({"chat": _jid_str(info.JID), "name": str(name),
                          "members": len(getattr(info, "Participants", None) or [])})
        return sorted(found, key=lambda g: (g["name"].casefold(), g["chat"]))

    def _account_of(self, phone: str) -> str:
        """The JID WhatsApp gives this number; refuses one with no account."""
        if self._client is None:
            raise RuntimeError("not connected")
        hit = self._client.is_on_whatsapp(f"+{phone}")[0]
        if not hit.IsIn:
            raise RuntimeError(f"+{phone} is not on WhatsApp, so nothing was sent. "
                               f"Next: co whatsapp lookup +{phone}")
        return _jid_str(hit.JID)

    def _lookup_now(self, phone: str) -> dict:
        """One number: on WhatsApp or not, its JID, the names WhatsApp will tell us, and its photo.

        Two queries to WhatsApp's servers, none to the person: `is_on_whatsapp`
        and `get_user_info` are the lookups the phone's own contact sync makes.
        `name` comes from this device's synced contacts and is empty for
        someone who has never written to this number; `business` is the
        verified business name, which WhatsApp shows to anyone."""
        if self._client is None:
            raise RuntimeError("not connected")
        hit = self._client.is_on_whatsapp(f"+{phone}")[0]
        if not hit.IsIn:
            return {"phone": f"+{phone}", "on_whatsapp": False}
        jid = _jid_str(hit.JID)
        info = self._client.get_user_info(hit.JID)[0].UserInfo
        contact = self._client.contact.get_contact(hit.JID)
        name = next((n for n in (contact.FullName, contact.FirstName, contact.PushName) if n), "")
        return {"phone": f"+{phone}", "on_whatsapp": True, "jid": jid, "name": name,
                "business": hit.VerifiedName.Details.verifiedName or contact.BusinessName,
                "about": info.Status, "has_photo": bool(info.PictureID),
                "saved_as": saved_name([_user_of(jid)])}

    def _send_now(self, chat: str, text: str, reply_to: Optional[str] = None,
                  mentions: Optional[list] = None) -> str:
        """The actual send, on the listener's own connection.

        Mentions go in contextInfo.mentionedJID, which is what makes WhatsApp
        notify the person; `@<number>` in the text alone notifies no one when
        the number is a LID or the text was rewritten (#1862)."""
        if self._client is None:
            raise RuntimeError("not connected")
        tags = {}
        if mentions:
            lids = all(m.endswith("@lid") for m in mentions)
            if not lids and any(m.endswith("@lid") for m in mentions):
                raise RuntimeError("cannot mention a phone number and a LID in one message; "
                                   "send two messages")
            tags = {"ghost_mentions": " ".join("@" + _user_of(m) for m in mentions),
                    "mentions_are_lids": lids}
        quoted = self._quoted(reply_to) if reply_to else None
        body = text if quoted is None else self._client.build_reply_message(text, quoted, **tags)
        result = self._client.send_message(_build_jid(chat), body, **(tags if quoted is None else {}))
        return str(getattr(result, "ID", "") or "")

    def _media_now(self, payload: dict) -> str:
        """A picture or a document, on the listener's own connection (#1856).

        An empty caption goes as none: WhatsApp would otherwise show an empty
        caption line under the picture.
        """
        if self._client is None:
            raise RuntimeError("not connected")
        to = _build_jid(payload["chat"])
        caption = payload.get("caption") or None
        quoted = self._quoted(payload["reply_to"]) if payload.get("reply_to") else None
        if payload["kind"] == "image":
            result = self._client.send_image(to, payload["path"], caption=caption, quoted=quoted)
        else:
            result = self._client.send_document(to, payload["path"], caption=caption,
                                                filename=payload.get("name"),
                                                mimetype=payload.get("mime"), quoted=quoted)
        return str(getattr(result, "ID", "") or "")

    def _edit_now(self, chat: str, message_id: str, text: str) -> str:
        """The actual edit, on the listener's own connection."""
        if self._client is None:
            raise RuntimeError("not connected")
        from neonize.proto.waE2E.WAWebProtobufsE2E_pb2 import Message as WAMessage

        result = self._client.edit_message(_build_jid(chat), message_id,
                                           WAMessage(conversation=text))
        return str(getattr(result, "ID", "") or "")

    def _revoke_now(self, chat: str, message_id: str, sender: str) -> str:
        """The actual deletion, on the listener's own connection.

        An empty `sender` means the message is ours, and our own JID is what
        makes `build_revoke` stamp `fromMe`. Reading it off the client rather
        than off the session row matters for an account that has migrated to a
        LID: the two identities share no digits, and the wrong one turns
        "delete mine" into "delete somebody else's", which the server refuses.
        """
        if self._client is None:
            raise RuntimeError("not connected")
        whose = _build_jid(sender) if sender else self._client.get_me().JID
        result = self._client.revoke_message(_build_jid(chat), whose, message_id)
        return str(getattr(result, "ID", "") or "")

    def _quoted(self, message_id: str):
        """The message being answered, shaped as the SDK's quoted message.

        Feishu replies to a message id and the platform works out the rest;
        WhatsApp puts the quote in the outgoing message, so the original has to
        be handed back to it. We do not keep the raw event, and we do not need
        to: a quote is the original's id, who sent it, and its text, and all
        three are in `received.jsonl`. Rebuilding from the record also means a
        reply still quotes correctly after the listener has been restarted.

        None when the original is not in the record any more. An answer that
        reaches the right chat unquoted is worth more to the person waiting than
        an exception, so this degrades rather than fails.
        """
        original = Inbox(self.name).lookup(message_id)
        if original is None:
            return None
        from neonize.proto import Neonize_pb2 as events
        from neonize.proto.waE2E import WAWebProtobufsE2E_pb2 as e2e

        return events.Message(
            Info=events.MessageInfo(
                ID=original.id,
                MessageSource=events.MessageSource(
                    Chat=_build_jid(original.chat),
                    Sender=_build_jid(original.sender),
                    IsGroup=original.chat.endswith(f"@{GROUP_SERVER}"),
                ),
            ),
            Message=e2e.Message(conversation=original.text or ""),
        )


def with_mentions(text: str, mentions: list) -> str:
    """The text with `@<number>` for each mention that it does not already show.

    WhatsApp renders the mention where `@<number>` stands in the text and
    replaces it with the person's name; without it the person is notified
    but nobody else sees who the message is for."""
    missing = [f"@{_user_of(m)}" for m in mentions if f"@{_user_of(m)}" not in text]
    return " ".join(missing + [text]) if missing else text


def pick_group(groups: list, target: str) -> str:
    """The one group `target` names: an exact name, else the only name containing it.

    Refuses rather than guesses, because a message sent to the wrong group
    cannot be taken back; the refusal lists the candidates."""
    want = target.strip().casefold()
    exact = [g for g in groups if g["name"].casefold() == want]
    hits = exact or [g for g in groups if want and want in g["name"].casefold()]
    if len(hits) == 1:
        return hits[0]["chat"]
    if not hits:
        raise ValueError(f"no contact and no group named {target!r}; this account is in "
                         f"{len(groups)} group(s). Next: co whatsapp group ls")
    names = "; ".join(f"{g['name']} ({g['chat']})" for g in hits[:10])
    raise ValueError(f"{target!r} matches {len(hits)} groups: {names}. "
                     "Send to the chat id instead. Next: co whatsapp group ls --search "
                     f"{json.dumps(target, ensure_ascii=False)}")


def _iso(timestamp) -> str:
    """WhatsApp timestamps arrive as protobuf Timestamps, seconds, or
    milliseconds: neonize's live MessageInfo.Timestamp is milliseconds. Read
    as seconds that is the year 57000, which POSIX refuses with ValueError
    and Windows with OSError 22; on Windows every incoming message was
    skipped."""
    seconds = getattr(timestamp, "seconds", None)
    if seconds is None:
        seconds = timestamp
    try:
        seconds = int(seconds)
        return iso_utc(seconds // 1000 if seconds > 10**11 else seconds)
    except (TypeError, ValueError, OSError):
        return iso_utc()
