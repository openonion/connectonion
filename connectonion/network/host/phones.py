"""
Purpose: The owner's phones: which ones are paired, what waits for the owner, and whether a phone's yes is real
LLM-Note:
  Dependencies: imports from [hashlib, json, os, threading, time, cryptography (P-256), rem.pairing (one-time code), approvals (the record)] | imported by [network/host/server.py, network/host/ws_router/phone.py, cli/commands/phone_commands.py] | tested by [tests/unit/test_phone_approvals.py]
  Data flow: `co trust phone` mints a code → the phone sends it with its approval key → pair() saves one entry in <co_dir>/phones.json → questions() lists what running sessions of the owner wait for → answer() checks the phone's signature against that exact question → WebSocketIO.answer_request
  State/Effects: <co_dir>/phones.json (0600) and one line per answer in <co_dir>/approvals.jsonl | questions are not stored: they are the pending requests of live sessions
  Security: a phone is not an admin. It can read and answer the owner's open questions and nothing else

A yes is a signature by a key that the phone's security chip only uses after the
owner's face or finger. It covers one question, by its id and the SHA-256 of the
text the phone was sent, so it is worth nothing for a changed text or a later
question. A no needs no signature: it lets nothing happen.
"""

import hashlib
import json
import os
import threading
import time
from pathlib import Path

from ... import approvals

FILE = "phones.json"
# Above this the phone can't show the whole question, and nobody should sign
# what they were not shown.
MAX_BODY = 64 * 1024
APPROVE, DENY = "approve", "deny"


class PhoneError(Exception):
    """`code` is for the app, the text for a person."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


# ----------------------------------------------------------------- what is signed

def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def pair_message(host: str, phone: str, code: str, approval_key: str) -> bytes:
    return "\n".join(["openonion-auth/pair/v1", host, phone, _sha(code), approval_key]).encode()


def answer_message(host: str, phone: str, question_id: str, body: str, answer: str) -> bytes:
    """Plain lines, so no two languages can disagree about how JSON is written."""
    return "\n".join(["openonion-auth/answer/v1", host, phone, question_id, _sha(body), _sha(answer)]).encode()


def verify(approval_key: str, message: bytes, signature) -> bool:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.hashes import SHA256

    if not isinstance(signature, str):
        return False
    try:
        key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), bytes.fromhex(approval_key))
        key.verify(bytes.fromhex(signature), message, ec.ECDSA(SHA256()))
        return True
    except (InvalidSignature, ValueError):
        return False


def check_code(approval_key: str) -> str:
    """Six characters shown on both sides, so the owner sees that it is this phone."""
    digest = hashlib.sha256(bytes.fromhex(approval_key)).hexdigest().upper()
    return f"{digest[:3]} {digest[3:6]}"


# ----------------------------------------------------------------- the paired phones

def pairing_root(co_dir) -> Path:
    return Path(co_dir) / "phones"


def load(co_dir) -> dict:
    path = Path(co_dir) / FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _save(co_dir, phones: dict) -> None:
    path = Path(co_dir) / FILE
    temporary = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as file:
        json.dump(phones, file, indent=2, ensure_ascii=False)
    os.replace(temporary, path)


def remove(co_dir, address: str) -> bool:
    phones = load(co_dir)
    if address not in phones:
        return False
    del phones[address]
    _save(co_dir, phones)
    return True


# ----------------------------------------------------------------- one question

def describe(event: dict, session_id: str, agent: str) -> str:
    """The text the phone is sent, shows and signs. The same event always gives the same text."""
    body = {"v": 1, "id": event["id"], "asked_at": int(event.get("ts") or 0), "agent": agent, "session": session_id}
    if event["type"] == "ask_user":
        body.update(kind="choice", question=event.get("question") or "",
                    options=[str(option) for option in event.get("options") or []],
                    multiple=bool(event.get("multi_select")))
        # A form, a password field above all, is filled in where it was asked.
        if event.get("fields"):
            body.update(kind="elsewhere", options=[])
    else:
        body.update(kind="approval", question=event.get("description") or "", tool=event.get("tool") or "",
                    arguments=event.get("arguments") or {})
    text = json.dumps(body, ensure_ascii=False, sort_keys=True, default=str)
    if len(text.encode("utf-8")) > MAX_BODY:
        text = json.dumps({"v": 1, "id": body["id"], "asked_at": body["asked_at"], "agent": agent,
                           "session": session_id, "kind": "elsewhere", "question": "", "tool": body.get("tool", "")},
                          ensure_ascii=False, sort_keys=True)
    return text


class Phones:
    """What the Host's owner can see and answer from a paired phone."""

    def __init__(self, co_dir, registry, trust_agent, address: str, name: str, *, push=None):
        self.co_dir, self.registry, self.trust = Path(co_dir), registry, trust_agent
        self.address, self.name, self._push = address, name, push
        self._lock = threading.Lock()

    def paired(self, phone: str) -> dict | None:
        return load(self.co_dir).get(phone)

    def pair(self, phone: str, data: dict) -> dict:
        from ...rem.pairing import redeem

        code, key, name = data.get("code"), data.get("approval_key"), data.get("name")
        if not all(isinstance(value, str) and value for value in (code, key, name)):
            raise PhoneError("invalid", "The phone sent an incomplete pairing request.")
        # Checked first: a face that didn't match must not use up the code.
        if not verify(key, pair_message(self.address, phone, code, key), data.get("signature")):
            raise PhoneError("signature", "The phone's approval key did not sign this pairing.")
        with self._lock:
            if not redeem(pairing_root(self.co_dir), code):
                raise PhoneError("code", "This code was used or has expired. Run `co trust phone` for a new one.")
            phones = load(self.co_dir)
            phones[phone] = {"name": name[:64], "approval_key": key, "paired_at": int(time.time())}
            _save(self.co_dir, phones)
        return {"host": self.address, "name": self.name, "check": check_code(key)}

    def set_push(self, phone: str, platform, token) -> None:
        if platform not in ("apns", "apns-sandbox", "fcm") or not isinstance(token, str) or not 1 <= len(token) <= 4096:
            raise PhoneError("invalid", "Unknown push address.")
        with self._lock:
            phones = load(self.co_dir)
            if phone in phones:
                phones[phone]["push"] = {"platform": platform, "token": token}
                _save(self.co_dir, phones)

    def leave(self, phone: str) -> None:
        with self._lock:
            remove(self.co_dir, phone)

    # -- questions

    def _open(self) -> list[tuple]:
        """(session, event) for every question that a turn of the owner is blocked on."""
        found = []
        for session_id in self.registry.list_active():
            active = self.registry.get(session_id)
            waiting = getattr(active.io, "waiting_for", None) if active else None
            event = waiting() if waiting else None
            if event and active.owner and self.trust.is_admin(active.owner):
                found.append((active, event))
        return sorted(found, key=lambda pair: pair[1].get("ts") or 0)

    def questions(self) -> list[dict]:
        return [{"id": event["id"], "body": describe(event, active.session_id, self.name)}
                for active, event in self._open()]

    def answer(self, phone: str, data: dict) -> None:
        entry = self.paired(phone)
        if entry is None:
            raise PhoneError("unpaired", "This phone is not paired with this computer.")
        question, answer = data.get("question"), data.get("answer")
        if not isinstance(question, str) or not isinstance(answer, str) or not answer:
            raise PhoneError("invalid", "The phone sent an incomplete answer.")
        for active, event in self._open():
            if event["id"] == question:
                break
        else:
            raise PhoneError("stale", "This question was already answered or is no longer open.")
        body = describe(event, active.session_id, self.name)
        kind = json.loads(body)["kind"]
        if kind == "elsewhere" or (kind == "approval" and answer not in (APPROVE, DENY)):
            raise PhoneError("invalid", "This question can't be answered on the phone.")
        refusing = kind == "approval" and answer == DENY
        if not refusing and not verify(
                entry["approval_key"], answer_message(self.address, phone, question, body, answer),
                data.get("signature")):
            raise PhoneError("signature", "The signature doesn't belong to this question.")
        if kind == "approval":
            response = {"type": "APPROVAL_RESPONSE", "request_id": question, "approved": not refusing, "scope": "once"}
        else:
            response = {"type": "ASK_USER_RESPONSE", "request_id": question, "answer": answer}
        if active.io.answer_request(response):
            raise PhoneError("stale", "This question was already answered or is no longer open.")
        approvals.append(self.co_dir, {
            "path": "phone", "who": approvals.identity(phone), "session": active.session_id,
            "tool": event.get("tool") or "ask_user", "args": approvals.short(event.get("arguments") or event.get("question")),
            "decision": "declined" if refusing else "approved", "outcome": answer if kind == "choice" else None,
            "via": entry["name"],
        })

    def asked(self, session_id: str) -> None:
        """A turn stopped to ask: wake the phones. Called on the agent's thread, which must not wait."""
        active = self.registry.get(session_id)
        if self._push is None or not active or not active.owner or not self.trust.is_admin(active.owner):
            return
        targets = [entry["push"] for entry in load(self.co_dir).values() if entry.get("push")]
        if targets:
            threading.Thread(target=self._push, args=(targets,), name="phone-push", daemon=True).start()
