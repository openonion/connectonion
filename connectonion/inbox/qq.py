"""
Purpose: A QQ official bot as an inbox — its gateway WebSocket writes files, replies go out through the message API
LLM-Note:
  Dependencies: imports from [asyncio, json, random, time, requests, environment.py (setting), inbox/__init__.py (ListenerStopped, Unreachable), inbox/store.py] and lazily from [websockets] | imported by [inbox/__init__.py via provider()] | tested by [tests/unit/test_inbox_qq.py]
  Data flow: run(inbox) → getAppAccessToken → GET /gateway → hello (op 10) → identify (op 2) or resume (op 6) → dispatch (op 0) → to_message() → inbox.deliver() → remember its sequence number | send() → POST to the group, user, channel or direct message the chat names → the new message's id
  State/Effects: reads QQ_BOT_APP_ID and QQ_BOT_SECRET, the same bot `co qq send` uses | one outbound WebSocket, so no port is opened and no public address is needed | the session id and last sequence live in memory: a dropped socket resumes and QQ sends what was missed; a restart starts a new session
  Integration: a chat is "user:<openid>", "group:<openid>", "channel:<id>" or "dm:<guild id>", because QQ answers each through its own path and an openid does not say which it is | experimental: tested against fakes only, never a live bot
  Errors: check() names the missing key | a refused id or secret, a banned or withdrawn bot, or events the bot may not receive end the listener with ListenerStopped | send() repeats QQ's own words, never a key or token
"""

import asyncio
import json
import random
import time
from datetime import datetime
from typing import Optional

import requests

from ..environment import setting
from . import ListenerStopped, Unreachable
from .store import Inbox, Message, iso_utc

API = "https://api.sgroup.qq.com"
TOKEN_URL = "https://bots.qq.com/app/getAppAccessToken"
PLATFORM = "https://q.qq.com"

# What to listen to: private and group chats, @mentions in guild channels, guild direct messages.
CHATS, CHANNELS, GUILD_DMS = 1 << 25, 1 << 30, 1 << 12
# QQ closes the connection when a bot asks for one kind it may not receive, so ask for less each time.
INTENTS = (CHATS | CHANNELS | GUILD_DMS, CHATS | CHANNELS, CHATS, CHANNELS)

# QQ's close codes (its WebSocket error table). Resume keeps the session; anything else starts a new one.
NOT_ALLOWED = {4013, 4014}
RESUMABLE = {None, 1000, 1001, 1006, 4008, 4009}
STOPPING = {
    4914: f"QQ has withdrawn this bot; it can only reach the sandbox. Look at its state on {PLATFORM}",
    4915: f"QQ has banned this bot. Appeal on {PLATFORM}",
    **{code: f"QQ refused the way co connects (code {code}); reconnecting cannot fix that"
       for code in (4001, 4002, 4010, 4011, 4012)},
}

# How each chat is answered.
PATHS = {"user": "v2/users/{}/messages", "group": "v2/groups/{}/messages",
         "channel": "channels/{}/messages", "dm": "dms/{}/messages"}


class Refused(RuntimeError):
    """QQ answered and said no."""


class Dropped(Exception):
    """The connection ended; `code` is QQ's close code, or None."""

    def __init__(self, code: Optional[int] = None):
        super().__init__(f"code {code}" if code else "no close code")
        self.code = code


class QQ:
    """One official bot, the user's own, from q.qq.com. Never a personal QQ account."""

    name = "qq"
    unwired = {
        "edit": "QQ has no endpoint for it",
        "delete": "QQ has the endpoint for it (DELETE on the message, within two minutes)",
        "react": "QQ has the endpoint for it in guild channels only (PUT reactions)",
    }

    def __init__(self):
        self.app_id = setting("QQ_BOT_APP_ID") or ""
        self.secret = setting("QQ_BOT_SECRET") or ""
        self._token, self._token_until = "", 0.0
        self._session_id, self._seq = "", None
        self._account = ""
        self._intents = 0        # which entry of INTENTS to ask for
        self._acked = True

    # ---- setup -------------------------------------------------------------

    def missing(self) -> list:
        return [f"{name} is not set. Copy it from your bot's development settings on {PLATFORM}. "
                f"Next: co env set {name} <value> --secret"
                for name, value in (("QQ_BOT_APP_ID", self.app_id), ("QQ_BOT_SECRET", self.secret)) if not value]

    def check(self) -> list:
        problems = self.missing()
        if problems:
            return problems
        try:
            self._api("GET", "gateway")
        except Unreachable as exc:
            return [f"Could not reach QQ, so the bot was not checked: {exc}. Check your connection."]
        except Refused as exc:
            return [f"{exc}. Compare both with your bot's development settings on {PLATFORM}. "
                    "Next: co env set QQ_BOT_SECRET <value> --secret (or QQ_BOT_APP_ID)"]
        return []

    # ---- inbound -----------------------------------------------------------

    def run(self, inbox: Inbox, *, raw: bool = False) -> None:
        """Hold the gateway connection and write every message. Blocks."""
        asyncio.run(self._run(inbox, raw=raw))

    async def _run(self, inbox: Inbox, *, raw: bool = False) -> None:
        import websockets

        delay = 1.0
        while True:
            began = time.monotonic()
            why = ""
            try:
                # QQ has its own heartbeat, so the library's is off.
                async with websockets.connect(self._api("GET", "gateway")["url"], open_timeout=15, close_timeout=5,
                                              ping_interval=None, max_size=1_048_576) as socket:
                    await self._session(socket, inbox, raw=raw)
            except BadCredentials as exc:
                self._stop(inbox, str(exc))
            except Dropped as exc:
                self._after_close(inbox, exc.code)
                why = str(exc)
            except (OSError, Unreachable, Refused, asyncio.TimeoutError,
                    websockets.exceptions.WebSocketException) as exc:
                why = type(exc).__name__
            if time.monotonic() - began > 60:
                delay = 1.0          # it worked for a while: this is a new problem
            inbox.log(f"connection ended ({why}); reconnecting in {delay:.0f}s")
            inbox.record_connection("disconnected", account=self._account, reason=why)
            await asyncio.sleep(delay + random.random())
            delay = min(delay * 2, 30.0)

    def _after_close(self, inbox: Inbox, code: Optional[int]) -> None:
        """What QQ's close code means for the next connection."""
        if code in STOPPING:
            self._stop(inbox, STOPPING[code])
        if code in NOT_ALLOWED:
            self._intents += 1
            if self._intents == len(INTENTS):
                self._stop(inbox, "QQ gives this bot no message events. Turn them on in its development settings "
                                  f"on {PLATFORM}")
            inbox.log("this bot may not receive every kind of message; asking for fewer")
        if code == 4004:
            self._token_until = 0.0      # QQ no longer takes this token: get a new one
        if code not in RESUMABLE:
            self._session_id, self._seq = "", None

    async def _session(self, socket, inbox: Inbox, *, raw: bool) -> None:
        """One connection, hello to close. Always ends by raising."""
        from websockets.exceptions import ConnectionClosed

        heart = None
        try:
            async for frame in socket:
                payload = json.loads(frame)
                op = payload.get("op")
                if op == 10:
                    self._acked = True
                    await socket.send(json.dumps(self._hello_back()))
                    every = float(payload["d"]["heartbeat_interval"]) / 1000
                    heart = asyncio.create_task(self._beat(socket, every))
                elif op == 11:
                    self._acked = True
                elif op == 7:
                    raise Dropped()      # QQ asks for a new connection; the session goes on
                elif op == 9:
                    # Refused session. QQ may close with the reason next, so keep reading for it.
                    self._session_id, self._seq = "", None
                    await asyncio.wait_for(socket.recv(), 5)
                    raise Dropped(4006)
                elif op == 0:
                    self._dispatch(payload, inbox, raw=raw)
                    # Only after the write: a message a full disk lost is sent again on resume.
                    self._seq = payload.get("s") or self._seq
        except ConnectionClosed as exc:
            raise Dropped(getattr(exc.rcvd, "code", None)) from None
        finally:
            if heart:
                heart.cancel()
        raise Dropped(getattr(socket, "close_code", None))

    def _hello_back(self) -> dict:
        token = f"QQBot {self._access_token()}"
        if self._session_id:
            return {"op": 6, "d": {"token": token, "session_id": self._session_id, "seq": self._seq}}
        return {"op": 2, "d": {"token": token, "intents": INTENTS[self._intents], "shard": [0, 1]}}

    async def _beat(self, socket, every: float) -> None:
        """QQ's heartbeat. One that went unanswered means the line is dead, so close it."""
        while True:
            await asyncio.sleep(every)
            if not self._acked:
                await socket.close()
                return
            self._acked = False
            await socket.send(json.dumps({"op": 1, "d": self._seq}))

    def _dispatch(self, payload: dict, inbox: Inbox, *, raw: bool) -> None:
        event, data = payload.get("t"), payload.get("d")
        if event in ("READY", "RESUMED"):
            if event == "READY":
                self._session_id = data["session_id"]
                self._account = (data.get("user") or {}).get("username") or self.app_id
            inbox.log(f"connected as {self._account}")
            inbox.record_connection("connected", account=self._account)
            return
        try:
            message = self.to_message(event, data, raw=payload if raw else None)
        except Exception as exc:
            # One event we cannot read is one log line, never a dead listener.
            inbox.log(f"event not understood ({type(exc).__name__}: {exc}); skipped")
            return
        if message is None:
            return
        if inbox.deliver(message, raw=raw):
            inbox.log(f"received {message.id} chat={message.chat} sender={message.sender}")
        else:
            inbox.log(f"duplicate {message.id} dropped")

    def _stop(self, inbox: Inbox, reason: str) -> None:
        inbox.record_connection("stopped", account=self._account, reason=reason)
        inbox.log(f"stopped: {reason}")
        raise ListenerStopped(reason if "Next:" in reason else f"{reason}. Next: co qq check")

    def to_message(self, event: str, data: dict, *, raw: Optional[dict] = None) -> Optional[Message]:
        """One dispatched event as a Message, or None when it is not a person talking to the bot."""
        place = {"C2C_MESSAGE_CREATE": "user", "GROUP_AT_MESSAGE_CREATE": "group", "GROUP_MESSAGE_CREATE": "group",
                 "AT_MESSAGE_CREATE": "channel", "DIRECT_MESSAGE_CREATE": "dm"}.get(event)
        author = (data or {}).get("author") or {}
        if place is None or author.get("bot"):
            return None
        sender = author.get("user_openid") or author.get("member_openid") or author.get("id") or ""
        where = {"user": sender, "group": data.get("group_openid"), "channel": data.get("channel_id"),
                 "dm": data.get("guild_id")}[place]
        files = [_file(item) for item in data.get("attachments") or []]
        kind = files[0]["kind"] if files else "text"
        spoken = next((f["heard"] for f in files if f["heard"]), "")
        typed = str(data.get("content") or "").strip()
        text = typed or spoken or (f"[{kind}]" if files else "")
        if not (sender and where and data.get("id") and text):
            return None
        return Message(
            id=str(data["id"]),
            chat=f"{place}:{where}",
            chat_type="direct" if place in ("user", "dm") else "group",
            sender=str(sender),
            sender_name=str(author.get("member_nickname") or author.get("username") or ""),
            text=text,
            kind=kind,
            transcribed=bool(spoken and not typed),
            quoted=_quoted(data),
            # Every group message only reaches a bot allowed to read them all; then the @ is in mentions.
            mentioned=event != "GROUP_MESSAGE_CREATE" or any(m.get("is_you") for m in data.get("mentions") or []),
            attachments=[{k: v for k, v in f.items() if k != "heard"} for f in files] or None,
            at=iso_utc(datetime.fromisoformat(str(data["timestamp"]).replace("Z", "+00:00")).timestamp()),
            raw=raw,
        )

    # ---- outbound ----------------------------------------------------------

    def send(self, chat: str, text: str, *, reply_to: Optional[str] = None, fresh: bool = False,
             plain: bool = False) -> str:
        """Send text to a chat, answering reply_to when given. Returns the new message's id.

        `fresh` and `plain` are accepted so every provider takes the same
        arguments. The text goes out as plain text, so there is nothing to render."""
        place, _, where = chat.partition(":")
        if place not in PATHS or not where:
            raise RuntimeError(f"{chat!r} is not a QQ chat id (user:…, group:…, channel:… or dm:…). Next: co qq chats")
        body = {"content": text}
        if reply_to:
            body["msg_id"] = reply_to
        if place in ("user", "group"):
            body["msg_type"] = 0
            if reply_to:
                body["msg_seq"] = self._next_answer(reply_to)
        from urllib.parse import quote

        result = self._api("POST", PATHS[place].format(quote(where, safe="")), body)
        return str(result.get("id") or "")

    def _next_answer(self, message_id: str) -> int:
        """Which answer to this message it is: QQ refuses the same number twice.

        Failed ones are not counted, so an answer that did arrive although the
        connection broke is refused the second time instead of posted twice."""
        sent = Inbox(self.name)
        return 1 + sum(1 for record in sent.recent_records(sent.sent, 500)
                       if record.get("reply_to") == message_id and record.get("ok"))

    # ---- HTTP ---------------------------------------------------------------

    def _access_token(self) -> str:
        if time.time() < self._token_until:
            return self._token
        answer = self._request("POST", TOKEN_URL, json={"appId": self.app_id, "clientSecret": self.secret})
        if not answer.get("access_token"):
            raise BadCredentials(f"QQ did not accept QQ_BOT_APP_ID and QQ_BOT_SECRET: {self._said(answer)}")
        self._token = answer["access_token"]
        # QQ gives a new token only in the last minute of the old one's life.
        self._token_until = time.time() + float(answer.get("expires_in") or 0) - 50
        return self._token

    def _api(self, method: str, path: str, body: Optional[dict] = None) -> dict:
        return self._request(method, f"{API}/{path}", json=body,
                             headers={"Authorization": f"QQBot {self._access_token()}"})

    def _request(self, method: str, url: str, **kwargs) -> dict:
        try:
            response = requests.request(method, url, timeout=15, **kwargs)
        except requests.RequestException as exc:
            raise Unreachable(f"QQ request failed ({type(exc).__name__})") from None
        try:
            answer = response.json()
        except ValueError:
            raise Refused(f"QQ returned HTTP {response.status_code} without JSON") from None
        if response.status_code >= 400:
            raise Refused(f"QQ refused: {self._said(answer)} (HTTP {response.status_code})")
        return answer

    def _said(self, answer: dict) -> str:
        words = f"{answer.get('message') or 'no reason given'} (code {answer.get('code', '-')})"
        for secret in (self.secret, self._token):
            if secret:
                words = words.replace(secret, "[redacted]")
        return words


class BadCredentials(Refused):
    """The bot's id or secret is wrong; no reconnect fixes it."""


def _file(item: dict) -> dict:
    """An attachment as {kind, name, url, size, heard}; `heard` is QQ's own transcript of a voice message."""
    major = str(item.get("content_type") or "").split("/")[0]
    kind = {"voice": "audio"}.get(major, major if major in ("image", "video", "audio") else "document")
    return {"kind": kind, "name": item.get("filename") or "", "size": item.get("size"),
            "url": item.get("voice_wav_url") or item.get("url") or "", "heard": item.get("asr_refer_text") or ""}


def _quoted(data: dict) -> Optional[dict]:
    """The message this one answers. QQ gives its text but not who wrote it, so from_me is unknown."""
    parts = data.get("msg_elements") or []
    if data.get("message_type") != 103 or not parts:
        return None
    return {"id": str(parts[0].get("msg_idx") or ""), "sender": "", "text": str(parts[0].get("content") or ""),
            "kind": "text", "from_me": None}
