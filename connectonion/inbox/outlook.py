"""
Purpose: Outlook as an inbox — `co outlook listen` follows Microsoft Graph's delta query per folder and writes each new email to ~/.co/inbox/outlook
LLM-Note:
  Dependencies: imports from [json, os, time, datetime, inbox/__init__.py (ListenerStopped), inbox/store.py, useful_tools/outlook_folders.py (Mailbox, segment), provider_credentials.py, microsoft_accounts.py (is_stored)] | imported by [inbox/__init__.py via provider()] | tested by [tests/unit/test_inbox_outlook.py]
  Data flow: run(inbox) → for each folder: GET <root>/mailFolders/<id>/messages/delta (first round filtered to receivedDateTime ge the start) → every @odata.nextLink → to_message() → inbox.deliver() → save the @odata.deltaLink → sleep CO_OUTLOOK_EVERY → GET the saved deltaLink
  State/Effects: reads the selected Microsoft record (the same one `co outlook inbox` uses) and CO_OUTLOOK_MAILBOX, CO_OUTLOOK_FOLDERS, CO_OUTLOOK_FROM, CO_OUTLOOK_EVERY, CO_OUTLOOK_SINCE | writes outlook-delta.json in the inbox directory, one entry per account, mailbox and folder: the time to start from, written before the first round, and the delta link, only after a whole round was delivered | only GET requests: it never marks, moves or deletes mail, so a read-only grant is enough
  Integration: message ids are Graph immutable ids (Prefer IdType="ImmutableId"), so an id stays the same when a rule or a person moves the mail, and `co outlook reply <id>` marks the listened message done | a shared mailbox (quotes@…) is read through Mailbox, the same /users/<address> root as `co outlook inbox --mailbox` | Junk Email is read only when CO_OUTLOOK_FROM names who to accept: without that filter it would queue every spam message for an agent to answer
  Errors: check() names what is missing with the next command | transport errors, 429 and 5xx are logged and retried with backoff up to 5 minutes | Graph's 410 (a delta link it has forgotten) or a 400 on a saved link restarts that folder from the last mail delivered | a revoked grant or an unknown folder ends the listener with ListenerStopped, because only a person can fix either | a Junk folder the grant cannot read is logged once and skipped
"""

import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from . import ListenerStopped
from .store import Inbox, Message, iso_utc

# Graph pages a delta round at this many messages; small pages keep one slow
# page from holding a large body list in memory.
PAGE_SIZE = 50
# The body travels as text, so an agent reads words and not HTML.
PREFER = 'IdType="ImmutableId", odata.maxpagesize=50, outlook.body-content-type="text"'
SELECT = ("id,conversationId,from,subject,receivedDateTime,body,bodyPreview,"
          "hasAttachments,isDraft,internetMessageId,webLink")
# Enough for any letter a person writes; a newsletter longer than this is cut
# with a note, and `co outlook read <id>` shows all of it.
MAX_TEXT = 20000
DEFAULT_EVERY = 60.0
MIN_EVERY = 15.0
MAX_BACKOFF = 300.0
JUNK = "junkemail"

NOT_CONNECTED = ("Microsoft account not connected. "
                 "Next: co auth microsoft  (or co auth microsoft --read-only to only read mail)")


def _seconds(value: str) -> float:
    """CO_OUTLOOK_EVERY: 90, 90s, 5m or 1h. Never under 15 s: Graph throttles
    a mailbox, and a feed that polls every second gets nothing sooner."""
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([smh]?)\s*", value or "")
    if not match:
        raise ValueError(f"CO_OUTLOOK_EVERY={value!r} is not a duration like 60, 90s, 5m or 1h")
    number = float(match.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600}[match.group(2)]
    return max(number, MIN_EVERY)


def _since(value: Optional[str]) -> str:
    """CO_OUTLOOK_SINCE as an ISO time, or now. Now by default: a first listen
    on a mailbox with ten years of mail must not queue ten years for an agent."""
    if not value:
        return iso_utc()
    value = value.strip()
    match = re.fullmatch(r"(\d+)([dh])", value)
    if match:
        delta = timedelta(days=int(match.group(1))) if match.group(2) == "d" else timedelta(hours=int(match.group(1)))
        return (datetime.now(timezone.utc) - delta).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"CO_OUTLOOK_SINCE={value!r} is not 7d, 12h or an ISO date") from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _transient(exc: Exception) -> bool:
    """Worth retrying: the network, Graph throttling or Graph's own outage.
    A 400 or another refusal will say the same thing every minute forever.

    `network_error` and `invalid_response` come from renewing the token: the
    network is down, or something answered that is not the sign-in service."""
    code = getattr(exc, "code", None)
    if code is not None:
        status = getattr(exc, "status", None)
        return code in ("provider_unavailable", "network_error", "invalid_response") \
            and (status is None or status == 429 or status >= 500)
    # httpx's transport errors are not OSError; anything else (an ImportError,
    # a KeyError) is a bug that a retry would only hide.
    return isinstance(exc, OSError) or type(exc).__module__.split(".")[0] in ("httpx", "httpcore")


def _addresses(value: str) -> set:
    return {part.strip().casefold() for part in (value or "").split(",") if part.strip()}


class Outlook:
    """The selected Microsoft account's mailbox, or a mailbox it was given read access to."""

    name = "outlook"

    def __init__(self, client=None):
        self._client = client
        self.mailbox = os.environ.get("CO_OUTLOOK_MAILBOX", "").strip() or None
        self.senders = _addresses(os.environ.get("CO_OUTLOOK_FROM", ""))
        folders = [f.strip() for f in os.environ.get("CO_OUTLOOK_FOLDERS", "").split(",") if f.strip()]
        self.folders = folders or ["Inbox"]
        # Junk is where a quote request from a new sender often lands, so it is
        # worth reading — but only when we know whose mail to accept.
        if self.senders and not any(f.casefold() in (JUNK, "junk email", "junk") for f in self.folders):
            self.folders.append(JUNK)

    # ---- setup -------------------------------------------------------------

    def client(self):
        if self._client is None:
            from ..environment import load_environment
            load_environment()
            from ..useful_tools.outlook import Outlook as Graph
            self._client = Graph()
        return self._client

    def missing(self) -> list:
        if self._client is not None:
            return []
        from ..environment import load_environment
        load_environment()
        from ..provider_credentials import resolve_provider_credentials
        record = resolve_provider_credentials("microsoft")
        if not (record.get("ACCESS_TOKEN") or record.get("REFRESH_TOKEN")):
            return [NOT_CONNECTED]
        return []

    def check(self) -> list:
        problems = self.missing()
        if problems:
            return problems
        try:
            if os.environ.get("CO_OUTLOOK_EVERY"):
                _seconds(os.environ["CO_OUTLOOK_EVERY"])
            _since(os.environ.get("CO_OUTLOOK_SINCE"))
            self._resolved()
        except Exception as exc:
            if not isinstance(exc, ValueError):
                return [f"Microsoft Graph could not be reached: {type(exc).__name__}. Next: co outlook check"]
            text = str(exc).replace("\n", " ")
            if "Next:" not in text and "co auth" not in text:
                text += " Next: co outlook folders" + (f" --mailbox {self.mailbox}" if self.mailbox else "")
            problems.append(text)
        return problems

    def acting_as(self) -> str:
        where = self.mailbox or "your own mailbox"
        folders = ", ".join("Junk Email" if f == JUNK else f for f in self.folders)
        return f"{where} · {folders}" + (f" · only from {', '.join(sorted(self.senders))}" if self.senders else "")

    def _box(self):
        from ..useful_tools.outlook_folders import Mailbox
        return Mailbox(self.client(), self.mailbox)

    def _resolved(self) -> list:
        """(path, folder id) for every folder, resolved once. Junk by its
        well-known name, which works in any mailbox language."""
        box = self._box()
        out = []
        for folder in self.folders:
            if folder.casefold() in (JUNK, "junk email", "junk"):
                out.append((JUNK, JUNK))
            else:
                out.append((folder, box.resolve(folder)))
        return out

    # ---- inbound -----------------------------------------------------------

    def run(self, inbox: Inbox, *, raw: bool = False, sleep=time.sleep, rounds: Optional[int] = None) -> None:
        """Poll every folder's delta forever, writing every new email. Blocks.

        `rounds` and `sleep` exist for tests; the CLI passes neither."""
        every = _seconds(os.environ.get("CO_OUTLOOK_EVERY", "")) if os.environ.get("CO_OUTLOOK_EVERY") else DEFAULT_EVERY
        start = _since(os.environ.get("CO_OUTLOOK_SINCE"))
        delay = 1.0
        while True:
            try:
                box = self._box()
                folders = self._resolved()
                break
            except Exception as exc:
                # A wrong address, a missing scope or an unknown folder is the
                # owner's to fix; the network coming back is not.
                self._stop_if_refused(inbox, exc)
                if isinstance(exc, ValueError) and not _transient(exc):
                    self._stop(inbox, str(exc))
                if not _transient(exc):
                    raise
                inbox.log(f"setup: {type(exc).__name__}; retrying in {delay:.0f}s")
                sleep(delay)
                delay = min(delay * 2, MAX_BACKOFF)
        inbox.log(f"listening to {self.acting_as()}")
        state = self._load(inbox)
        keys = {folder_id: self._key(box, folder_id, state) for _, folder_id in folders}
        for key in keys.values():
            # Until mail moves it, a folder's place is when it was first listened
            # to: a restart before the first round must not begin at a later now.
            place = state.setdefault(key, {})
            place["last"] = place.get("last") or start
        self._save(inbox, state)
        skipped = set()
        delay = 1.0
        connected = False
        done = 0
        while rounds is None or done < rounds:
            failed = False
            for path, folder_id in folders:
                if folder_id in skipped:
                    continue
                key = keys[folder_id]
                try:
                    self._round(inbox, box, key, folder_id, state, raw)
                except ListenerStopped:
                    raise
                except Exception as exc:
                    status = getattr(exc, "status", None)
                    code = getattr(exc, "code", "")
                    if folder_id == JUNK and code == "permission_denied":
                        inbox.log("Junk Email is not readable with this grant; skipping it")
                        skipped.add(folder_id)
                        continue
                    if status == 410 or (status == 400 and "link" in state[key]):
                        # Graph forgot this sync state, or refuses the saved
                        # link. Start again from the last mail delivered; dedup
                        # drops anything repeated.
                        inbox.log(f"{path}: delta link no longer accepted; restarting from {state[key]['last']}")
                        state[key] = {"last": state[key]["last"]}
                        self._save(inbox, state)
                        continue
                    self._stop_if_refused(inbox, exc)
                    if isinstance(exc, ValueError) and not _transient(exc) and getattr(exc, "code", None):
                        self._stop(inbox, str(exc))
                    # A plain ValueError here is Graph misbehaving mid-round
                    # (a repeated page, no delta link): worth another round.
                    if not (_transient(exc) or isinstance(exc, ValueError)):
                        raise
                    failed = True
                    inbox.log(f"{path}: {type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}; "
                              f"retrying in {delay:.0f}s")
                    break
            done += 1
            if failed:
                if connected:
                    inbox.record_connection("disconnected", account=self.acting_as())
                    connected = False
                sleep(delay)
                delay = min(delay * 2, MAX_BACKOFF)
                continue
            delay = 1.0
            if not connected:
                inbox.record_connection("connected", account=self.acting_as())
                connected = True
            if rounds is None or done < rounds:
                sleep(every)

    def _round(self, inbox: Inbox, box, key: str, folder_id: str, state: dict, raw: bool) -> None:
        client = self.client()
        saved = state[key]
        link = saved.get("link")
        params = None
        if link:
            path = self._graph_path(client, link)
        else:
            path = f"{box.root}/mailFolders/{_segment(folder_id)}/messages/delta"
            params = {"$select": SELECT, "$filter": f"receivedDateTime ge {saved['last']}"}
        last = saved["last"]
        seen = set()
        while True:
            if path in seen:
                raise ValueError("Microsoft Graph repeated a delta page")
            seen.add(path)
            result = client._request("GET", path, headers={"Prefer": PREFER},
                                     **({"params": params} if params else {}))
            params = None
            for item in result.get("value") or []:
                message = self.to_message(item, raw=raw)
                if message is None:
                    continue
                if inbox.deliver(message, raw=raw):
                    inbox.log(f"received {message.id} from={message.sender}")
                last = max(last, message.at)
            if result.get("@odata.nextLink"):
                path = self._graph_path(client, result["@odata.nextLink"])
                continue
            delta = result.get("@odata.deltaLink")
            if not delta:
                raise ValueError("Microsoft Graph ended a delta round without a delta link")
            # Saved only now, after every page was delivered: a crash mid-round
            # repeats the round, and dedup drops what was already written.
            state[key] = {"link": delta, "last": last}
            self._save(inbox, state)
            return

    @staticmethod
    def _graph_path(client, link: str) -> str:
        base = client.GRAPH_API_URL + "/"
        if not link.startswith(base):
            # The token goes with every request; never to a host Graph did not name.
            raise ListenerStopped("Microsoft Graph returned a paging link outside Graph; stopped.")
        return link[len(base) - 1:]

    def to_message(self, item: dict, *, raw: bool = False) -> Optional[Message]:
        """One Graph message as a Message, or None for a removal, a draft or a
        sender outside CO_OUTLOOK_FROM."""
        if "@removed" in item or item.get("isDraft") or not item.get("id"):
            return None
        sender = ((item.get("from") or {}).get("emailAddress") or {})
        address = (sender.get("address") or "").strip()
        if self.senders and address.casefold() not in self.senders:
            return None
        subject = item.get("subject") or "(no subject)"
        body = ((item.get("body") or {}).get("content") or item.get("bodyPreview") or "").strip()
        # A shared mailbox's message is read and downloaded through that mailbox.
        where = f" --mailbox {self.mailbox}" if self.mailbox else ""
        if len(body) > MAX_TEXT:
            body = body[:MAX_TEXT] + f"\n[cut at {MAX_TEXT} characters; co outlook read {item['id']}{where} shows all of it]"
        text = f"Subject: {subject}\n\n{body}".rstrip()
        if item.get("hasAttachments"):
            text += f"\n\n[attachments: co outlook download {item['id']}{where}]"
        received = item.get("receivedDateTime") or iso_utc()
        return Message(
            id=item["id"],
            chat=item.get("conversationId") or item["id"],
            sender=address,
            sender_name=sender.get("name") or "",
            text=text,
            at=received,
            mentioned=True,
            raw=item if raw else None,
        )

    def _stop_if_refused(self, inbox: Inbox, exc: Exception) -> None:
        code = getattr(exc, "code", "")
        status = getattr(exc, "status", None)
        if code in ("permission_denied", "reauth_required"):
            self._stop(inbox, str(exc))
        if status == 404:
            self._stop(inbox, "Microsoft Graph does not know this mailbox or folder. "
                              "Next: co outlook folders" + (f" --mailbox {self.mailbox}" if self.mailbox else ""))

    @staticmethod
    def _stop(inbox: Inbox, reason: str) -> None:
        inbox.record_connection("stopped", reason=reason.splitlines()[0] if reason else "")
        inbox.log(f"stopped: {reason}")
        raise ListenerStopped(reason)

    # ---- state ------------------------------------------------------------

    def _key(self, box, folder_id: str, state: dict) -> str:
        """Where this account's place in the folder is kept in `state`."""
        from ..microsoft_accounts import is_stored
        shared = f"{box.root}|{folder_id}"
        record = self.client()._credentials
        email = (record.get("EMAIL") or "").casefold()
        if not email:
            return shared
        key = f"{email}|{shared}"
        if shared in state and key not in state:
            # Written when all accounts shared one place. The default account
            # takes it over; an account beside it takes only the time, because
            # a delta link opens the mailbox it was made for.
            state[key] = {"last": state[shared].get("last")} if is_stored(record.path) else state.pop(shared)
        return key

    @staticmethod
    def _state_file(inbox: Inbox):
        return inbox.root / "outlook-delta.json"

    def _load(self, inbox: Inbox) -> dict:
        try:
            return json.loads(self._state_file(inbox).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save(self, inbox: Inbox, state: dict) -> None:
        path = self._state_file(inbox)
        staging = path.with_suffix(".tmp")
        staging.write_text(json.dumps(state, indent=1), encoding="utf-8")
        os.replace(staging, path)

    # ---- outbound ----------------------------------------------------------

    def send(self, chat: str, text: str, *, reply_to: Optional[str] = None, fresh: bool = False,
             plain: bool = False) -> str:
        """Reply in the thread of a received email, so a host.yaml handler can
        answer mail the way it answers a Telegram chat. Returns the email id it
        answered.

        Only a reply, and only from your own mailbox: a new email to `chat`
        would need an address the conversation id does not carry, and a reply
        from a shared mailbox goes out as that mailbox, which is the owner's
        call to make in `co outlook`, not a listener's. `fresh` and `plain`
        are accepted so every provider takes the same arguments."""
        if self.mailbox:
            raise RuntimeError(f"Replies from the shared mailbox {self.mailbox} are not sent by the listener. "
                               "Next: co outlook reply <id> \"text\"")
        if not reply_to:
            raise RuntimeError("Outlook only answers a received email. Next: co outlook reply <id> \"text\"")
        self.client().reply(reply_to, text)
        return reply_to


def _segment(value: str) -> str:
    from ..useful_tools.outlook_folders import segment
    return segment(value)
