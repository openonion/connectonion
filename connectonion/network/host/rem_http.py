"""The owner's live co rem on this computer: GET /rem and POST /rem/translate.

`co rem open` opens http://127.0.0.1:<port>/rem?token=<t>. /rem and
/rem/data.json answer from the pages saved outside the notebook (reader.py,
`cached_page`); /rem/version tells the open page when a newer one has landed.
The token is the secret in the Host's identity directory (`rem-reader-token`, mode 600), so
whoever can read it can already read the Host's key and the notebook: the same
owner the signed WIKI_READ path admits, proven by the file system instead of a
browser key. The first request trades it for a SameSite=Strict, HttpOnly
cookie and redirects to the bare /rem, so the token leaves the address bar.

POST /rem/task hands any unfinished row to Codex or Claude and follows it
(run, status, stop, undo, result), and on this computer opens Terminal on its tmux session (watch) or
its finished session in Codex or Claude Code (resume) (#3138); POST /rem/talk is a conversation with the
agent about a row or an archived session (begin, say, read); POST /rem/review
records the owner's verdict on a review in 问题与关联 (reviews.decide); POST /rem/sender
ignores one mail sender from Today and the night's drafts, or undoes it (threads.ignore_sender);
POST /rem/direct-send sets one person's send policy, the owner's own Direct send line (direct_send.set_tier);
POST /rem/policy sets one topic for one counterpart to flow by itself, ask first or never (policy_view.edit);
POST /rem/translate-all starts, follows or stops translating every page (translate.every_page).
POST /rem/investigate runs `co rem investigate PAGE --enrich` (or its quick and rewrite levels) for the
Investigate button, follows it step by step, and undoes it or accepts or discards a rewrite (page_runs).
POST /rem/task-mark records the owner's complete or delete on a To Do question; POST /rem/todo-mark
does the same for Microsoft To Do and connection rows. Both stay in the notebook for later AI rounds.

Only loopback clients, and only a Host header naming loopback (a rebound DNS
name gets nothing), are answered. A translation runs in a worker thread; the
page polls the same POST until it is ready or failed.
"""

import asyncio
import gzip
import hmac
import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, quote, urlsplit

from ..asgi.http import read_body

COOKIE = "co_rem"
LOOPBACK = {"127.0.0.1", "::1"}
LOOPBACK_NAMES = LOOPBACK | {"localhost"}
SECURITY_HEADERS = [[b"cache-control", b"no-store"], [b"x-frame-options", b"DENY"],
                    [b"referrer-policy", b"no-referrer"], [b"x-content-type-options", b"nosniff"]]
# One translation per (notebook, page, language) at a time; the Host runs one worker.
TASKS: dict[tuple, asyncio.Task] = {}
# Last monotonic timestamp an authenticated browser reader hit this Host per notebook root,
# used to avoid opening duplicate tabs when the reader is already open (#3474).
ACTIVE_READER_SEEN: dict[str, float] = {}


async def _reply(send, status: int, body: str, kind: str = "text/plain", headers=(), *, accept_encoding=""):
    content = body.encode("utf-8")
    extra = list(headers)
    if len(content) >= 1024 and accept_encoding:
        extra.append([b"vary", b"Accept-Encoding"])
        if _accepts_gzip(accept_encoding):
            content = gzip.compress(content)
            extra.append([b"content-encoding", b"gzip"])
    await send({"type": "http.response.start", "status": status,
                "headers": [[b"content-type", f"{kind}; charset=utf-8".encode()], *SECURITY_HEADERS, *extra]})
    await send({"type": "http.response.body", "body": content})


def _accepts_gzip(value: str) -> bool:
    for encoding in value.lower().split(","):
        name, *parameters = encoding.strip().split(";")
        if name == "gzip" and not any(re.fullmatch(r"q\s*=\s*0(?:\.0*)?", p.strip()) for p in parameters):
            return True
    return False


def _headers(scope) -> dict:
    return {key.decode("latin-1").lower(): value.decode("latin-1") for key, value in scope.get("headers") or []}


def _local(scope, headers: dict) -> bool:
    client = (scope.get("client") or ("",))[0]
    return client in LOOPBACK and urlsplit("//" + headers.get("host", "")).hostname in LOOPBACK_NAMES


def _allowed_origin(scope, headers: dict) -> bool:
    """Reject cross-origin or cross-port browser requests against loopback (#3453)."""
    if scope["method"] == "GET" and scope["path"] == "/rem" and headers.get("sec-fetch-mode", "").lower() == "navigate":
        return True
    fetch_site = headers.get("sec-fetch-site", "").strip().lower()
    if fetch_site and fetch_site not in ("same-origin", "none"):
        return False
    origin = headers.get("origin", "").strip()
    if origin:
        parsed = urlsplit(origin)
        host = headers.get("host", "").strip().lower()
        if origin.lower() == "null" or parsed.hostname not in LOOPBACK_NAMES:
            return False
        if host and parsed.netloc.lower() != host:
            return False
    return True


def _cookie(header: str) -> str:
    """This reader's cookie from the raw Cookie header. SimpleCookie drops every cookie when any other
    cookie on 127.0.0.1 (any port, any app) holds a space or a JSON value, which made every open tab
    answer 401 ("This page's session has ended") whenever such a cookie existed."""
    for part in header.split(";"):
        name, _, value = part.strip().partition("=")
        if name == COOKIE:
            return value.strip().strip('"')
    return ""


SESSION_ENDED = {
    "en": ("REM · session ended", "This page lost its session with REM.",
           "Open REM again on this computer; this tab picks up where it was.", "Try again"),
    "zh": ("REM · 会话已结束", "这个页面和 REM 的会话断开了。",
           "请在这台电脑上重新打开 REM；这个标签页会接着刚才的位置。", "重新打开"),
}


def _session_ended(headers: dict) -> str:
    """The 401 page: styled, in the reader's language (Accept-Language), with one button that tries again."""
    language = "zh" if headers.get("accept-language", "").lower().startswith("zh") else "en"
    title, lead, what, again = SESSION_ENDED[language]
    return (f'<!doctype html><html lang="{language}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{title}</title><style>'
            ':root{color-scheme:light dark;--ink:#121512;--paper:#fff;--grey:#5f6360}'
            '@media (prefers-color-scheme:dark){:root{--ink:#eef0ed;--paper:#121512;--grey:#a3a7a4}}'
            'body{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--paper);color:var(--ink);'
            'font:15px/1.7 -apple-system,BlinkMacSystemFont,"PingFang SC","Segoe UI",sans-serif}'
            'main{max-width:420px;padding:24px}h1{margin:0 0 8px;font-size:20px;font-weight:600}'
            'p{margin:0 0 20px;color:var(--grey)}button{min-height:44px;padding:0 20px;border:0;border-radius:999px;'
            'background:var(--ink);color:var(--paper);font:inherit;font-weight:600;cursor:pointer}</style></head>'
            f'<body><main><h1>{lead}</h1><p>{what}</p>'
            f'<button type="button" onclick="location.reload()">{again}</button></main></body></html>')


def _graph_3d_url() -> str:
    from ...rem.reader import GRAPH_3D_URL
    return GRAPH_3D_URL


def _same(given: str, token: str) -> bool:
    return bool(given) and hmac.compare_digest(given.encode(), token.encode())


async def handle_rem_http(scope, receive, send, routes):
    headers = _headers(scope)
    root, directory = routes.get("rem_root"), routes.get("identity_dir")
    if not _local(scope, headers) or root is None or directory is None:
        await _reply(send, 404, "not found")
        return
    if scope["method"] == "OPTIONS":
        await _reply(send, 405, "method not allowed")
        return
    if not _allowed_origin(scope, headers):
        await _reply(send, 403, "cross-origin request refused")
        return
    if not root.is_dir():
        await _reply(send, 404, "co rem is not available on this Host: run `co rem init`")
        return
    from ...rem.live_host import reader_token
    token = await asyncio.to_thread(reader_token, directory)
    given = parse_qs(scope.get("query_string", b"").decode("latin-1")).get("token", [""])[0]
    if scope["method"] == "GET" and scope["path"] == "/rem" and _same(given, token):
        # Kept 30 days, so a browser restart or an upgrade's Host restart finds the tab still signed in.
        cookie = f"{COOKIE}={token}; HttpOnly; SameSite=Strict; Path=/rem; Max-Age=2592000"
        await _reply(send, 303, "", headers=[[b"location", b"/rem"], [b"set-cookie", cookie.encode()]])
        return
    if not _same(_cookie(headers.get("cookie", "")), token):
        if scope["path"].startswith("/rem/api/v1/"):
            await _reply(send, 401, json.dumps({"code": "unauthorized", "error": "Owner session required."}), "application/json")
            return
        # D-60: no command here either; the page speaks the browser's language and offers one button.
        await _reply(send, 401, _session_ended(headers), "text/html")
        return
    if scope["path"].startswith("/rem/api/v1/"):
        await _reader_api(scope, send, root)
    elif scope["method"] == "GET" and scope["path"] == "/rem/task-choices":
        from ...rem.task_questions import bot_choices
        cards = await asyncio.to_thread(bot_choices, root)
        await _reply(send, 200, json.dumps({"choices": cards}), "application/json")
    elif scope["method"] == "GET" and scope["path"] in ("/rem", "/rem/data.json"):
        from ...rem.reader import cached_page
        # The saved page at once; a stale one is rebuilt by a detached process
        # and the open page reloads when /rem/version names a newer render.
        ACTIVE_READER_SEEN[str(root)] = time.monotonic()
        name = "live.html" if scope["path"] == "/rem" else "data.json"
        page, _ = await asyncio.to_thread(cached_page, root, name)
        await _reply(send, 200, page, "text/html" if name == "live.html" else "application/json",
                     accept_encoding=headers.get("accept-encoding", ""))
    elif scope["method"] == "GET" and scope["path"] == _graph_3d_url():
        # The 3D graph's engine (#3309), pinned and vendored: only the live reader asks for it, the first time
        # the knowledge graph opens in 3D. Signed in like every other reader path.
        from ...rem.reader import GRAPH_3D
        await _reply(send, 200, await asyncio.to_thread(GRAPH_3D.read_text, encoding="utf-8"), "text/javascript")
    elif scope["method"] == "GET" and scope["path"] == "/rem/version":
        from ...rem.reader import latest
        now_m = time.monotonic()
        last_seen = ACTIVE_READER_SEEN.get(str(root))
        age_s = round(max(0.0, now_m - last_seen), 2) if last_seen is not None else None
        query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
        if query.get("probe", [""])[0] != "1":
            ACTIVE_READER_SEEN[str(root)] = now_m
        payload = {**await asyncio.to_thread(latest, root), "active_reader_age_s": age_s}
        await _reply(send, 200, json.dumps(payload), "application/json")
    elif scope["method"] == "GET" and scope["path"] == "/rem/connections":
        from ...rem.connections import connections
        await _reply(send, 200, json.dumps(await asyncio.to_thread(connections, root)), "application/json")
    elif scope["method"] == "GET" and scope["path"] == "/rem/models":
        # Settings → Models (#3496 PR 2): the same document as `co rem config models --json`, so the
        # sheet reads one shape and the CLI cannot drift from it. Asking every provider is a
        # few hundred milliseconds locally, so it is asked on demand, never during a page build.
        from ...rem.config import read_config
        from ...rem.files import RemError
        from ...rem.inquiry import routing
        from ...rem.models import can_undo, survey
        try:
            payload = await asyncio.to_thread(
                lambda: {**survey(read_config(root), routes=routing(root)), "can_undo": can_undo(root)})
        except (RemError, ValueError) as error:
            await _reply(send, 409, json.dumps({"error": str(error)}), "application/json")
            return
        await _reply(send, 200, json.dumps(payload), "application/json")
    elif scope["method"] == "GET" and scope["path"] == "/rem/query":
        await _query(scope, send, root)
    elif scope["method"] == "GET" and scope["path"] == "/rem/task-file":
        await _task_file(scope, send, root)
    elif scope["method"] == "GET" and scope["path"] == "/rem/attachment":
        await _attachment(scope, send, root)
    elif scope["method"] == "GET" and scope["path"] == "/rem/source":
        await _source(scope, send, root)
    elif scope["method"] == "POST" and scope["path"] == "/rem/translate":
        await _translate(scope, receive, send, root, headers)
    elif scope["method"] == "GET" and scope["path"] == "/rem/thread":
        from ...rem.threads import listing
        await _reply(send, 200, json.dumps(await asyncio.to_thread(listing, root)), "application/json")
    elif scope["method"] == "POST" and scope["path"] in ("/rem/keys/add", "/rem/keys/reveal", "/rem/keys/import", "/rem/keys/env"):
        await _keys(scope, receive, send, root, headers)
    elif scope["method"] == "POST" and scope["path"] == "/rem/source-fix":
        await _source_fix(receive, send, headers, root)
    elif scope["method"] == "POST" and scope["path"] in ("/rem/tag", "/rem/draft", "/rem/thread", "/rem/translation-request", "/rem/translate-all", "/rem/language", "/rem/approve", "/rem/task", "/rem/task-choice", "/rem/task-draft", "/rem/task-answer", "/rem/task-mark", "/rem/todo-mark", "/rem/talk", "/rem/review", "/rem/sender", "/rem/person", "/rem/investigate", "/rem/direct-send", "/rem/policy", "/rem/models", "/rem/bots"):
        await _action(scope, receive, send, root, headers, routes)
    else:
        await _reply(send, 404, "not found")


async def _reader_api(scope, send, root):
    from ...rem.reader_api import APIError, openapi, read

    name = scope["path"].removeprefix("/rem/api/v1/")
    try:
        if scope["method"] != "GET":
            raise APIError(405, "method", "GET required.")
        raw = parse_qs(scope.get("query_string", b"").decode("utf-8", errors="replace"), keep_blank_values=True)
        if any(len(values) != 1 for values in raw.values()):
            raise APIError(400, "invalid", "Duplicate query parameter.")
        params = {key: values[0] for key, values in raw.items()}
        result = openapi() if name == "openapi.json" else await asyncio.to_thread(read, root, name, params, remote=False)
    except APIError as error:
        await _reply(send, error.status, json.dumps({"code": error.code, "error": str(error)}), "application/json")
        return
    await _reply(send, 200, json.dumps(result, ensure_ascii=False), "application/json",
                 accept_encoding=_headers(scope).get("accept-encoding", ""))


async def _query(scope, send, root):
    """Direct SQLite-backed JSON query endpoint on Agent Host (`store.dispatch_query`)."""
    from ...rem import store
    from ...rem.files import RemError

    raw = parse_qs(scope.get("query_string", b"").decode("utf-8", errors="replace"))
    params = {key: values[-1] for key, values in raw.items() if values}
    try:
        result = await asyncio.to_thread(store.dispatch_query, root, params, max_privacy="all")
    except (RemError, ValueError, TypeError) as error:
        await _reply(send, 400, json.dumps({"error": str(error)}), "application/json")
        return
    await _reply(send, 200, json.dumps(result, ensure_ascii=False), "application/json",
                 accept_encoding=_headers(scope).get("accept-encoding", ""))


async def _source(scope, send, root):
    """One cited source's retained excerpt, for a card the snapshot had no room for (#3165).

    The snapshot's excerpts share one budget across the notebook, so long sources may not fit.
    Only what REM itself retained is read (the same readers as the snapshot), by a source id
    of a known kind; never a path the request names."""
    from ...rem.reader_model import SOURCE, cited_context
    query = parse_qs(scope.get("query_string", b"").decode("utf-8"))
    value = query.get("id", [""])[0]
    if query.get("view") == ["wechat"]:
        from ...rem.source_messages import wechat_history
        window = await asyncio.to_thread(wechat_history, root, value, private=True,
                                         cursor=query.get("cursor", [""])[0], side=query.get("side", [""])[0])
        if window is None:
            await _reply(send, 404, 'not found')
            return
        await _reply(send, 200, json.dumps(window, ensure_ascii=False), 'application/json')
        return
    match = SOURCE.search(f"- [1] {value}") if value and len(value) <= 512 and "\n" not in value else None
    if not match or match[2] != value:
        await _reply(send, 404, 'not found')
        return
    found = await asyncio.to_thread(cited_context, root, [{'text': f"- [1] {value}"}], budget=200_000, private=True)
    context = found.get(value)
    if not context:
        await _reply(send, 404, 'not found')
        return
    await _reply(send, 200, json.dumps(context, ensure_ascii=False), 'application/json',
                 accept_encoding=_headers(scope).get("accept-encoding", ""))


async def _task_file(scope, send, root):
    from ...rem import tasks
    from ...rem.files import RemError
    query = parse_qs(scope.get('query_string', b'').decode('utf-8'))
    try:
        path = tasks.task_file(root, query.get('id', [''])[0], query.get('path', [''])[0])
        content = await asyncio.to_thread(path.read_bytes)
    except (RemError, FileNotFoundError, PermissionError):
        await _reply(send, 404, 'not found')
        return
    # HTML/SVG and other active content are downloads, never scripts on the owner's Host origin.
    import mimetypes
    kind = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
    safe = kind.startswith('text/') and kind != 'text/html'
    kind = 'text/plain; charset=utf-8' if safe else 'application/octet-stream'
    await send({'type': 'http.response.start', 'status': 200,
                'headers': [[b'content-type', kind.encode()], *SECURITY_HEADERS,
                            [b'content-security-policy', b"sandbox; default-src 'none'"],
                            *([] if safe else [[b'content-disposition', b'attachment']])]})
    await send({'type': 'http.response.body', 'body': content})


async def _attachment(scope, send, root):
    """Only authenticated loopback readers reach this retained-file endpoint."""
    from ...rem.attachments import attachment_path, attachment_type

    source = parse_qs(scope.get("query_string", b"").decode("utf-8", errors="replace")).get("id", [""])[0]
    if source.startswith("draft:"):
        from ...rem import drafts
        import re
        match = re.fullmatch(r"draft:([a-f0-9]{32}):([a-f0-9]{64}):(.+)", source)
        saved = drafts.read_json(drafts.path(root, match[1]), {}) if match else {}
        file = next((f for f in saved.get("files", []) if f["id"] == match[2] and f["name"] == match[3]), None)
        path = drafts.outgoing_file(root, match[1], file) if file else None
    else:
        path = attachment_path(root, source)
    if path is None:
        await _reply(send, 404, "not found")
        return
    mime, kind = attachment_type(path)
    inline = kind in ("pdf", "image")
    disposition = "inline" if inline else "attachment"
    filename = quote(path.name, safe=" .-_")
    policy = ("default-src 'self' 'unsafe-inline' data: blob:; script-src 'none'; object-src 'self'"
              if inline else "sandbox; default-src 'none'")
    await send({"type": "http.response.start", "status": 200, "headers": [
        [b"content-type", mime.encode()], [b"x-content-type-options", b"nosniff"],
        [b"x-frame-options", b"SAMEORIGIN"], [b"referrer-policy", b"no-referrer"],
        [b"cache-control", b"private, max-age=300"], [b"content-security-policy", policy.encode()],
        [b"content-disposition", f"{disposition}; filename=\"{filename}\"; filename*=UTF-8''{quote(path.name, safe='')}".encode()]]})
    await send({"type": "http.response.body", "body": await asyncio.to_thread(path.read_bytes)})


def _moment_or_none(value) -> bool:
    """A put-off's `until` is absent or one ISO moment (threads.put_off_over reads it)."""
    from datetime import datetime
    if value is None:
        return True
    try:
        return isinstance(value, str) and len(value) <= 40 and bool(datetime.fromisoformat(value.replace("Z", "+00:00")))
    except ValueError:
        return False


def configure_bot_sessions(routes, storage, registry, directory, address):
    from functools import partial
    from pathlib import Path
    from ...rem import bots
    from ...rem.files import write_json
    from ...rem.reader import _cached
    from .session.storage import session_owner
    from .ws_router.agent_io import bot_turn
    root, trust = routes["rem_root"], routes["trust_agent"]
    if binding := _cached(root, "bot-host.json", optional=True):
        write_json(binding, {"directory": str(directory), "trust_directory": str(trust._co_dir), "address": address})

    def ensure_owner(session_id):
        owner = session_owner(storage.get(session_id)) or bots.host_owner(trust._co_dir)
        if not owner or not trust.is_admin(owner):
            return None
        cards = bots.listing(root) if root.is_dir() else []
        if session_id not in {"bot-" + Path(card["record"]).stem for card in cards}:
            return None
        return session_owner(bots.seed(storage, session_id, owner, root))

    def claim(session_id, address):
        """The admin who opens a Bot's chat holds it now (#3726): one conversation for the Host, carried by whichever
        of the owner's devices is talking, so every per-owner check of the Host (mode, workroom, sync) admits it."""
        if not trust.is_admin(address) or not ensure_owner(session_id):
            return None
        held = lambda record: record.model_copy(update={"session": {**record.session,
                                                                   "requester": {"address": address, "level": "admin"}}})
        return session_owner(storage.atomic_update(session_id, held))

    routes.update(bot_turn=partial(bot_turn, routes, storage, registry), ensure_bot_owner=ensure_owner,
                  initial_delivery_host=address,
                  claim_bot_session=claim,
                  bot_storage=storage, bot_registry=registry, bot_trust_dir=trust._co_dir)
    if not root.is_dir():
        return
    # A Bot's one session is its file in the notebook (#3726 D9): this Host reads and writes `bot-<slug>` there.
    storage.bot_root = root
    owner = bots.host_owner(trust._co_dir)
    owner = owner if owner and trust.is_admin(owner) else None
    # An a17/a18 card and the session this Host kept for it become the Bot's file once; then each Bot gets its owner.
    bots.provision(root, defaults=False, storage=storage, owner=owner)


def stop_bot(routes, bot: str, turn_id: str) -> dict:
    """An authenticated owner can interrupt only the exact live Bot IO."""
    from ...rem import bots
    from ...rem.files import RemError
    from .ws_router.agent_io import BotApprovalIO

    if not isinstance(bot, str) or len(bot) > 128 or not bot.startswith("bots/") or not bots.SLUG.fullmatch(bot[5:]):
        raise RemError("Invalid Bot")
    sid = "bot-" + bot[5:]
    registry = routes.get("bot_registry")
    active = registry.get(sid) if registry is not None else None
    # Snapshot one IO. Even if the registry advances, never stop the next turn.
    io = getattr(active, "io", None)
    if (not isinstance(io, BotApprovalIO) or active.status != "running"
            or io.root != routes["rem_root"] or io.session_id != sid or io.turn_id != turn_id):
        raise RemError("Turn unavailable")
    io.request_interrupt()
    return {"requested": True}


def _bot_view(routes, bot: str) -> dict:
    from ...rem import bots
    from ...rem.files import RemError
    if not isinstance(bot, str) or not bot.startswith("bots/") or not bots.SLUG.fullmatch(bot[5:]):
        raise RemError("Invalid Bot")
    session_id = "bot-" + bot[5:]
    root = routes["rem_root"]
    if not routes.get("bot_storage") or not bots.read_bot(root, bot[5:]):
        raise RemError("No such Bot")
    active = routes["bot_registry"].get(session_id)
    from .ws_router.agent_io import BotApprovalIO
    view = bots.session_view(routes["bot_storage"].get(session_id), bool(active and active.status == "running"),
                             root=root, session_id=session_id)
    io = getattr(active, "io", None)
    if view["running"] and isinstance(io, BotApprovalIO) and io.session_id == session_id:
        view["progress"] = io.bot_progress()
        # History can lag until the model finishes. Keep an identical cursor prefix
        # across that handoff, including when storage wins the race with cleanup.
        accepted = io.accepted_message
        if accepted and not any(row.get("client_message_id") == accepted["client_message_id"]
                                for row in view["messages"]):
            view["messages"].append(accepted.copy())
    return view


def bot_file(routes, bot: str, key: str) -> dict:
    from ...rem.bot_files import download
    return download(routes["rem_root"], _bot_view(routes, bot)["messages"], key)


def bot_conversation(routes, bot: str) -> dict:
    from ...rem import todo
    view = _bot_view(routes, bot)
    root = routes["rem_root"]
    replies = {(m["reply_to"], m["text"]) for m in view["messages"] if "reply_to" in m}
    # The owner can see a receipt before the session has persisted the turn.
    events = [event for event in todo.bot_events(root, bot)
              if event["event"] != "answer" or (event["card"], event["text"]) not in replies]
    return {**view, "events": events, "bot": bot}


def local_bot_sender(routes, *, retry=False, client_message_id=None, chat_text=None):
    # Web and older signed chat clients can address a peer without minting
    # their own receipt. Task answers and background jobs never set chat_text.
    if not client_message_id and chat_text and chat_text.lstrip().startswith("@"):
        from uuid import uuid4
        client_message_id = uuid4().hex
    loop = asyncio.get_running_loop()

    async def submit(session_id, prompt, verify, acknowledge, message_id):
        if not routes.get("bot_turn"):
            from ...rem.files import RemError
            raise RemError("Bot sessions require a configured Host admin.")
        ensure = routes.get("ensure_bot_owner")
        if verify and not ensure:
            return False
        owner = ensure(session_id) if (retry or verify) and ensure else None
        if (retry or verify) and ensure and not owner:
            return False
        registry = routes.get("bot_registry")
        if (retry or (verify and message_id)) and registry and (active := registry.get(session_id)) and active.status != "connected":
            if (verify and message_id and active.status == "running" and getattr(active, "owner", None) == owner
                    and verify(routes.get("initial_delivery_host", ""), getattr(routes.get("trust_agent"), "is_admin", None))):
                from ...rem.task_clarification import BusyBeforeAdmission
                raise BusyBeforeAdmission("Turn not admitted")
            return False
        if verify and not verify(routes.get("initial_delivery_host", ""),
                                 getattr(routes.get("trust_agent"), "is_admin", None)):
            return False
        extra = {"client_message_id": message_id} if message_id else {}
        accepted = routes["bot_turn"](session_id, prompt, local=True, **extra)
        if accepted and acknowledge:
            # Commit at the receiving side before replying to the submitter.
            # Default workers can all be waiting for this event loop.
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix="rem-delivery-ack") as writer:
                await loop.run_in_executor(writer, acknowledge)
        return accepted

    def send(session_id, prompt, verify=None, acknowledge=None, *, message_id=None):
        operation = submit(session_id, prompt, verify, acknowledge, message_id or client_message_id)
        return asyncio.run_coroutine_threadsafe(operation, loop).result()
    return send


async def _action(scope, receive, send, root, headers, routes):
    if headers.get("content-type", "").split(";")[0].strip() != "application/json":
        await _reply(send, 415, "application/json required")
        return
    try:
        body = json.loads(await read_body(receive, 4_100_000 if scope["path"] in ("/rem/draft", "/rem/task-draft", "/rem/bots", "/rem/task-choice") else 65536 if scope["path"] in ("/rem/thread", "/rem/approve", "/rem/talk", "/rem/bots", "/rem/review") else 4096) or b"{}")
    except (ValueError, UnicodeDecodeError):
        await _reply(send, 400, json.dumps({"error": "Invalid JSON"}), "application/json")
        return
    if not isinstance(body, dict):
        await _reply(send, 400, json.dumps({"error": "JSON object required"}), "application/json")
        return
    from ...rem.files import RemError
    from ...rem import drafts, threads, translate
    bot_turn = local_bot_sender(routes)
    if scope["path"] == "/rem/bots" and body.get("action") == "conversation" and routes.get("bot_storage") is not None:
        operation = lambda: bot_conversation(routes, body.get("bot"))
    elif scope["path"] == "/rem/bots" and body.get("action") == "stop":
        operation = lambda: stop_bot(routes, body.get("bot"), body.get("turn_id"))
    elif scope["path"] == "/rem/bots" and body.get("action") == "file":
        operation = lambda: bot_file(routes, body.get("bot"), body.get("id"))
    elif scope["path"] == "/rem/bots" and body.get("action") == "profile":
        from ...rem.bots import owner_profile
        operation = lambda: owner_profile(root, body.get("bot"), body.get("edit"), routes=routes)
    elif scope["path"] == "/rem/bots" and body.get("action") in ("compose", "create", "edit_task", "finish", "followup", "reopen", "review", "revise_mail", "mail_status", "transcribe", "outline_task"):
        from ...rem import work
        operation = lambda: work.command(root, body, work.InitialSender(bot_turn),
                                         storage=routes.get("bot_storage"), registry=routes.get("bot_registry"),
                                         host=routes.get("initial_delivery_host", ""))
    elif scope["path"] == "/rem/task-draft":
        from ...rem import todo
        action = body.get("action")
        names = ("card", "idempotency_key") + (("draft_id", "version", "revision") if action != "undo" else ())
        if action not in ("approve", "undo", "edit") or not all(
                isinstance(body.get(k), str) and 0 < len(body[k].encode()) <= 256 for k in names):
            await _reply(send, 400, json.dumps({"error": "Invalid approval"}), "application/json")
            return
        def operation():
            if action == "edit":
                return todo.edit_draft(root, body)
            args = {"idempotency_key": body["idempotency_key"], "device": "Mac"}
            if action == "undo":
                return todo.undo_draft(root, body["card"], **args)
            return todo.approve_draft(root, body["card"], body["draft_id"], body["version"], body["revision"], **args)
    elif scope["path"] == "/rem/task-choice":
        from ...rem import task_questions
        operation = lambda: task_questions.answer_choice(
            root, body, bot_turn=bot_turn if routes.get("bot_turn") else None,
            ensure_owner=routes.get("ensure_bot_owner"))
    elif scope["path"] == "/rem/task-answer":
        from ...rem import task_questions
        if not all(isinstance(body.get(key), str) for key in ("task", "revision", "option")):
            await _reply(send, 400, json.dumps({"error": "Expected task, revision and option"}), "application/json")
            return
        def approval_io(session_id):
            owner = routes["ensure_bot_owner"](session_id)
            active = routes["bot_registry"].get(session_id)
            return active.io if owner and active and active.owner == owner and hasattr(active.io, "decide") else None

        operation = lambda: task_questions.answer(root, body["task"], body["revision"], body["option"],
                                                 bot_turn=bot_turn if routes.get("bot_turn") else None,
                                                 ensure_owner=routes.get("ensure_bot_owner"), approval_io=approval_io)
    elif scope["path"] == "/rem/task-mark":
        from ...rem import task_questions
        if (not all(isinstance(body.get(key), str) for key in ("task", "revision", "state"))
                or body.get("state") not in ("done", "ignored", "deleted", "open")
                or not isinstance(body.get("device"), (str, type(None)))):
            await _reply(send, 400, json.dumps({"error": "Expected task, revision and state done, ignored, deleted or open"}), "application/json")
            return
        operation = lambda: task_questions.mark(root, body["task"], body["revision"], body["state"],
                                               device=body.get("device"))
    elif scope["path"] == "/rem/todo-mark":
        from ...rem import todo_marks
        if (not isinstance(body.get("key"), str) or body.get("state") not in ("done", "deleted", "open")
                or not isinstance(body.get("device"), (str, type(None)))
                or not isinstance(body.get("title"), (str, type(None)))):
            await _reply(send, 400, json.dumps({"error": "Expected a To Do mark key and state done, deleted or open"}), "application/json")
            return
        operation = lambda: todo_marks.set_mark(root, body["key"], body["state"],
                                               device=body.get("device"), title=body.get("title") or "")
    elif scope["path"] == "/rem/task":
        from ...rem import tasks
        action = body.get("action", "status")
        if action == "run":
            # 交给 Codex / 交给 Claude on any pending item: {"key": obligation key, "agent": "codex"|"claude"}.
            if (not isinstance(body.get("key"), str) or "bot" in body and not isinstance(body["bot"], str)
                    or "bot" not in body and body.get("agent", "codex") not in tasks.AGENTS):
                await _reply(send, 400, json.dumps({"error": "Expected the item key and agent codex or claude"}), "application/json")
                return
            if "bot" in body and ("bot_turn" not in routes or routes.get("ensure_bot_owner") and
                                  not routes["ensure_bot_owner"]("bot-" + body["bot"].removeprefix("bots/"))):
                await _reply(send, 403, json.dumps({"error": "This Bot requires a Host admin."}), "application/json")
                return
            operation = (lambda: tasks.dispatch(root, body["key"], bot=body["bot"], bot_turn=bot_turn)) if "bot" in body else (
                lambda: tasks.dispatch(root, body["key"], agent=body.get("agent", "codex")))
        elif action == "status" and isinstance(body.get("key"), str):
            operation = lambda: tasks.status(root, tasks.identity(body["key"]))
        elif action == "clear_failed":
            operation = lambda: tasks.clear_failed(root)
        elif not isinstance(body.get("id"), str) or action not in ("status", "stop", "undo", "result", "watch", "resume", "retry", "prepare_reply"):
            await _reply(send, 400, json.dumps({"error": "Expected task id and action status, stop, undo, result, watch or resume"}), "application/json")
            return
        elif action == "retry":
            operation = lambda: tasks.retry(root, body["id"], bot_turn=bot_turn)
        else:
            operation = lambda: getattr(tasks, action)(root, body['id'])
    elif scope["path"] == "/rem/investigate":
        # The Investigate button (#3105): {"page", "action": run|status|undo|accept|discard, "mode": full|quick|rewrite}.
        from ...rem import page_runs
        action, mode = body.get("action", "status"), body.get("mode", "full")
        if (not isinstance(body.get("page"), str) or action not in ("run", "status", "undo", "accept", "discard")
                or mode not in page_runs.MODES):
            await _reply(send, 400, json.dumps({"error": "Expected a page, action run, status, undo, accept or "
                                                         "discard, and level full, quick or rewrite"}), "application/json")
            return
        operation = (lambda: page_runs.start(root, body["page"], mode)) if action == "run" else (
            lambda: getattr(page_runs, action)(root, body["page"]))
    elif scope["path"] == "/rem/review":
        from ...rem import reviews
        # Exactly the verdicts reviews.decide accepts; it then checks the verdict fits the row's kind.
        if (not isinstance(body.get("id"), str) or not body["id"] or body.get("verdict") not in ("yes", "no", "answer")
                or not isinstance(body.get("response", ""), str)):
            await _reply(send, 400, json.dumps({"error": "Expected the review id and verdict yes, no or answer"}), "application/json")
            return
        # An id the notebook no longer holds is its own answer, not "already decided".
        if not any(row["id"] == body["id"] for row in await asyncio.to_thread(reviews.listing, root)):
            await _reply(send, 404, json.dumps({"error": "No such review"}), "application/json")
            return
        operation = lambda: reviews.decide(root, body["id"], body["verdict"], author="owner", response=body.get("response", ""))
    elif scope["path"] == "/rem/talk":
        operation = _talk(root, body)
        if operation is None:
            await _reply(send, 400, json.dumps({"error": "Expected begin with a key or session, say with an id and text, or read with an id"}), "application/json")
            return
    elif scope["path"] == "/rem/approve":
        from ...rem import approvals
        if (body.get("action", "approve") not in ("approve", "undo", "decline")
                or not isinstance(body.get("ids"), list) or len(body["ids"]) > 500
                or any(not isinstance(key, str) for key in body["ids"])
                or not isinstance(body.get("revisions", {}), dict)
                or not isinstance(body.get("bodies", {}), dict)
                or any(not isinstance(k, str) or not isinstance(v, str) for k, v in body.get("bodies", {}).items())):
            await _reply(send, 400, json.dumps({"error": "Expected selected ids and reply bodies"}), "application/json")
            return
        operation = lambda: (approvals.undo(root, body["ids"]) if body.get("action") == "undo"
                             else approvals.decline(root, body["ids"]) if body.get("action") == "decline"
                             else approvals.approve(root, body["ids"], bodies=body.get("bodies"),
                                                    **({"revisions": body["revisions"]} if "revisions" in body else {})))
    elif scope["path"] == "/rem/thread":
        if (not isinstance(body.get("key"), str) or "\n" not in body["key"]
                or body.get("state") not in ("done", "skipped", "ignored", "open")
                or not isinstance(body.get("device"), (str, type(None)))
                or not isinstance(body.get("keys"), (list, type(None)))
                or any(not isinstance(key, str) for key in body.get("keys") or [])
                or not isinstance(body.get("versions"), (dict, type(None)))
                or any(not isinstance(k, str) or not isinstance(v, str) for k, v in (body.get("versions") or {}).items())
                or not _moment_or_none(body.get("until"))):
            await _reply(send, 400, json.dumps({"error": "Expected thread key and state done, skipped, ignored or open"}), "application/json")
            return
        operation = lambda: threads.set_state(root, body["key"], body["state"], device=body.get("device"), versions=body.get("versions"), keys=body.get("keys"), until=body.get("until"))
    elif scope["path"] == "/rem/tag":
        from ...rem.tags import edit_tag
        if (not isinstance(body.get("record"), str) or not isinstance(body.get("tag"), str)
                or not isinstance(body.get("enabled"), bool) or not isinstance(body.get("line"), (str, type(None)))):
            await _reply(send, 400, json.dumps({"error": "Expected record, tag and enabled"}), "application/json")
            return
        operation = lambda: edit_tag(root, body["record"], body["tag"], body["enabled"], body.get("line"))
    elif scope["path"] == "/rem/sender":
        from ...rem.files import EMAIL
        # 忽略 this sender from Today, or undo it: one address, never a pattern that could stop a whole domain.
        if (not isinstance(body.get("address"), str) or len(body["address"]) > 254
                or not EMAIL.fullmatch(body["address"]) or not isinstance(body.get("ignored"), bool)):
            await _reply(send, 400, json.dumps({"error": "Expected one mail address and ignored true or false"}), "application/json")
            return
        operation = lambda: {"ignored": threads.ignore_sender(root, body["address"], ignored=body["ignored"])}
    elif scope["path"] == "/rem/person":
        from ...rem.files import EMAIL
        # 不是人 / 是人 for one address or chat handle (a WeChat id, #3339), or null to let the rules decide again;
        # never a domain or a pattern.
        from ...rem.files import person_handle
        if (not isinstance(body.get("address"), str) or len(body["address"]) > 254
                or not person_handle(body["address"]) or body.get("person") not in (True, False, None)):
            await _reply(send, 400, json.dumps({"error": "Expected one mail address or chat handle and person true, false or null"}), "application/json")
            return
        operation = lambda: {"marks": threads.mark_person(root, body["address"], person=body["person"])}
    elif scope["path"] == "/rem/direct-send":
        # 以后直接发给他 / 以后先给我看 (#3121): one person's send policy, the owner's own line on their page.
        from ...rem import direct_send
        if (not isinstance(body, dict) or body.get("tier") not in direct_send.TIERS or not isinstance(body.get("page"), str)
                or not body["page"].startswith("people/") or ".." in body["page"] or not isinstance(body.get("reason", ""), str)):
            await _reply(send, 400, json.dumps({"error": "Expected a person's page and tier partner, close, none or never"}), "application/json")
            return
        operation = lambda: direct_send.set_tier(root, body["page"], body["tier"], body.get("reason", ""))
    elif scope["path"] == "/rem/policy":
        # 自动 / 先问我 / 不提 (#3542): the owner's choice for one topic and one counterpart. Trust levels are
        # not set from the page.
        from ...rem import policy_view
        if (not isinstance(body, dict) or not isinstance(body.get("tags", []), list)
                or not policy_view.editable(body.get("page"), body.get("action"), body.get("words", ""), body.get("mode"))):
            await _reply(send, 400, json.dumps({"error": "Expected a person, organisation, agent or device page, a short sentence, and a choice: auto, ask or never"}), "application/json")
            return
        operation = lambda: policy_view.edit(root, body["page"], body["action"], body.get("words") or "", body.get("mode"), body.get("tags"))
    elif scope["path"] == "/rem/models":
        # Settings → Models, the save (#3496 PR 2): {"action": save|runner|preset|undo, ...}.
        # Every value is re-validated by rem.models.apply, which writes through set_config(check=True).
        from ...rem import models
        if body.get("action") not in ("save", "runner", "preset", "undo"):
            await _reply(send, 400, json.dumps({"error": "Expected action save, runner, preset or undo"}), "application/json")
            return
        operation = lambda: models.apply(root, body)
    elif scope["path"] == "/rem/bots":
        from ...rem import bots
        if body.get("action") == "configure":
            operation = lambda: bots.configure(root, body.get("bot"), body.get("harness"),
                                                body.get("provider", ""), body.get("model", ""), body.get("device", ""))
        elif body.get("action") == "provision":
            directory = routes.get("bot_trust_dir")
            operation = lambda: bots.provision_now(root, storage=routes.get("bot_storage"),
                                                   owner=bots.host_owner(directory) if directory else None)
        elif body.get("action") in ("remember", "forget") and isinstance(body.get("bot"), str):
            # The owner edits a Bot's memory from its profile (#3726 D9); the Bot reads it at its next native session.
            slug = body["bot"].removeprefix("bots/")
            operation = (lambda: {"memory": bots.remember(root, slug, body.get("text"), body.get("kind", "rule"))}) \
                if body["action"] == "remember" else (lambda: {"memory": bots.forget(root, slug, body.get("number"))})
        elif body.get("action") in ("session", "say") and isinstance(body.get("bot"), str) and routes.get("bot_turn"):
            # A Bot's page is its session, read and written here on the owner's own Host (#3726 D8).
            session_id = "bot-" + body["bot"].removeprefix("bots/").removesuffix(".md")
            if not routes["ensure_bot_owner"](session_id):
                await _reply(send, 404, json.dumps({"error": "No such Bot"}), "application/json")
                return
            if body["action"] == "say":
                text = body.get("text")
                if not isinstance(text, str) or not text.strip():
                    await _reply(send, 400, json.dumps({"error": "Write a message first"}), "application/json")
                    return
                plain = not any(body.get(key) for key in ("task", "revision", "files"))
                say = local_bot_sender(routes, chat_text=text if plain else None)
                from ...rem import task_questions
                from ...rem.work import with_files
                operation = lambda: task_questions.say(root, session_id, with_files(root, text.strip(), body.get("files")), say,
                                                        body.get("task"), body.get("revision"))
            else:
                registry, storage = routes["bot_registry"], routes["bot_storage"]
                from ...rem.task_questions import session_questions

                def operation():
                    active = registry.get(session_id)
                    view = bots.session_view(storage.get(session_id), active and active.status == "running",
                                             root=root, session_id=session_id)
                    return {**view, "questions": session_questions(root, session_id)}
        else:
            await _reply(send, 400, json.dumps({"error": "Expected provision, configure, session, say, remember or forget"}), "application/json")
            return
    elif scope["path"] == "/rem/language":
        from ...rem.config import request_language
        operation = lambda: request_language(root, body.get("language"))
    elif scope["path"] == "/rem/translate-all":
        # «全部翻译成中文»: start, follow or stop the job `co rem translate` runs (translate.every_page).
        if body.get("action", "status") not in ("start", "status", "stop") or not isinstance(body.get("language", ""), str):
            await _reply(send, 400, json.dumps({"error": "Expected action start, status or stop"}), "application/json")
            return
        operation = lambda: translate.every_page(root, body.get("action", "status"), body.get("language", ""))
    elif scope["path"] == "/rem/translation-request":
        operation = lambda: translate.request(root, body.get("page"), body.get("language"))
    elif scope["path"] == "/rem/draft" and body.get("action") == "save" and isinstance(body.get("edit"), dict):
        operation = lambda: drafts.save_mail(root, body.get("id", ""), body["edit"])
    elif body.get("action") == "prepare" and isinstance(body.get("provider"), str) and isinstance(body.get("thread"), str):
        operation = lambda: drafts.prepare_now(root, body["provider"], body["thread"])
    elif (body.get("action") in ("open", "discard", "send", "redraft") and isinstance(body.get("id"), str)
          and isinstance(body.get("body"), (str, type(None))) and isinstance(body.get("channel"), (str, type(None)))):
        operation = lambda: (drafts.send(root, body["id"], body.get("body"), **({"revision": body["revision"]} if "revision" in body else {})) if body["action"] == "send"
                             else drafts.redraft(root, body["id"], body.get("channel") or "mail") if body["action"] == "redraft"
                             else {"open": drafts.open_provider, "discard": drafts.discard}[body["action"]](root, body["id"]))
    else:
        await _reply(send, 400, json.dumps({"error": "Unknown draft action"}), "application/json")
        return
    # Provider/authentication errors must reach the card instead of leaving an empty tab.
    from ...rem.tasks import UnknownItem
    try:
        result = await asyncio.to_thread(operation)
    # A thread mark the notebook will never take is a 400: the reader gives up on those and waits out a 409 (busy).
    except (UnknownItem, threads.UnknownThread) as error:
        await _reply(send, 400, json.dumps({"error": str(error)}), "application/json")
        return
    except (RemError, ValueError) as error:
        await _reply(send, 409, json.dumps({"error": str(error)}), "application/json")
        return
    from ...rem.reader import owner_changed
    # The owner's own change shows now, not at the reader's next rebuild interval.
    # A task status or result read changes nothing, and neither does a conversation.
    # A page run's status changes nothing until it has ended; then the page it changed shows now.
    if not (scope["path"] == "/rem/task" and body.get("action", "status") in ("status", "result", "watch", "resume")
            or scope["path"] == "/rem/investigate" and (body.get("action", "status") == "run"
                                                        or body.get("action", "status") == "status"
                                                        and (result or {}).get("result") == "running")
            or scope["path"] in ("/rem/talk", "/rem/translate-all")
            # A Bot's chat lives in its Host session, not in the notebook: reading or sending rebuilds no page.
            or scope["path"] == "/rem/bots" and body.get("action") == "profile" and "edit" not in body
            or scope["path"] == "/rem/bots" and body.get("action") in ("conversation", "file", "session", "say", "remember", "forget", "review", "mail_status", "transcribe", "outline_task") and not result.get("answered")):
        if scope["path"] in ("/rem/thread", "/rem/sender", "/rem/language", "/rem/translation-request",
                             "/rem/task-mark", "/rem/todo-mark") or (
                scope["path"] == "/rem/task-answer" and not result.get("bot")):
            await asyncio.to_thread(owner_changed, root, builds=("live",))
        else:
            await asyncio.to_thread(owner_changed, root)
    await _reply(send, 200, json.dumps(result or {"state": "saved"}), "application/json")


async def _source_fix(receive, send, headers, root):
    """Retry a consented session import or launch a predefined connection repair on the owner Host."""
    from ...rem.coverage import open_fix
    from ...rem.files import RemError
    if headers.get("content-type", "").split(";")[0].strip() != "application/json":
        await _reply(send, 415, "application/json required")
        return
    try:
        body = json.loads(await read_body(receive, 1024) or b"{}")
    except (ValueError, UnicodeDecodeError):
        await _reply(send, 400, json.dumps({"error": "Invalid JSON"}), "application/json")
        return
    kind = body.get("fix") if isinstance(body, dict) and isinstance(body.get("fix"), str) else ""
    try:
        if kind == "session_import":
            from ...rem.reader import owner_changed
            from ...rem.sessions import import_sessions
            name = body.get("source")
            if not isinstance(name, str) or not name:
                raise RemError("Session source unavailable")
            await asyncio.to_thread(import_sessions, root, consented_only=True, only_source=name)
            await asyncio.to_thread(owner_changed, root, builds=("live", "full", "remote"))
            result = {"synced": True}
        else:
            result = await asyncio.to_thread(open_fix, kind)
    except RemError as error:
        await _reply(send, 400, json.dumps({"error": str(error)}), "application/json")
        return
    await _reply(send, 200, json.dumps(result), "application/json")


async def _keys(scope, receive, send, root, headers):
    """Keys (#3137). Like every /rem route, only this computer reaches it (``_local``) with the page's cookie, so a
    relayed or remote reader never can. A secret travels only in the reveal's reply and the add's body; neither is
    logged, and the reply is never cached."""
    from ...rem import keys
    from ...rem.files import RemError
    if headers.get("content-type", "").split(";")[0].strip() != "application/json":
        await _reply(send, 415, "application/json required")
        return
    try:
        body = json.loads(await read_body(receive, 4_000_000 if scope["path"] == "/rem/keys/import" else 8192) or b"{}")
    except (ValueError, UnicodeDecodeError):
        await _reply(send, 400, json.dumps({"error": "Invalid JSON"}), "application/json")
        return
    text = lambda name: body.get(name) if isinstance(body, dict) and isinstance(body.get(name), str) else ""  # noqa: E731
    action = scope["path"].rsplit("/", 1)[1]
    operations = {"add": lambda: {"page": keys.add(root, text("service"), text("account"), text("secret"),
                                                   purpose=text("purpose"), link=text("link"), notes=text("notes"))},
                  "reveal": lambda: {"secret": keys.reveal(root, text("page"))},
                  "import": _key_import(keys, root, text("source"), text("csv")),
                  # co's own credentials: names and where the file is, never a value (#3305).
                  "env": lambda: keys.env_names()}
    try:
        result = await asyncio.to_thread(operations[action])
    except RemError as error:
        # The reason (no_gui, denied, timeout, ...) is what the reader turns into what to do (#3305). Not "code":
        # the reader's hostPost already uses that name for the HTTP status.
        reason = {"reason": error.code} if getattr(error, "code", "") else {}
        await _reply(send, 409, json.dumps({"error": str(error), **reason}), "application/json")
        return
    if action not in ("reveal", "env"):
        from ...rem.reader import owner_changed
        await asyncio.to_thread(owner_changed, root)
    await _reply(send, 200, json.dumps(result), "application/json")  # SECURITY_HEADERS carry no-store


def _key_import(keys, root, source: str, csv_text: str):
    """The import one /rem/keys/import body asks for: a browser, the macOS login keychain, or a CSV export."""
    if source == "keychain":
        return lambda: keys.import_keychain(root)
    if source:
        return lambda: keys.import_browser(root, source)
    return lambda: keys.import_csv(root, csv_text)


def _talk(root, body):
    """和 Codex 聊这件事: the operation one /rem/talk body asks for, or None when it is malformed."""
    from ...rem import conversations
    action, text = body.get("action"), lambda name: isinstance(body.get(name), str) and body[name]
    if action == "begin" and body.get("agent", "codex") in ("codex", "claude") and (text("key") or text("session")):
        return lambda: conversations.begin(root, body.get("agent", "codex"), key=body.get("key"), session=body.get("session"))
    if action == "say" and text("id") and text("text"):
        return lambda: conversations.say(root, body["id"], body["text"])
    if action == "read" and text("id"):
        return lambda: conversations.read(root, body["id"])
    return None


async def _translate(scope, receive, send, root, headers):
    # A form post cannot send this type; a cross-site fetch would need a preflight we never grant.
    if headers.get("content-type", "").split(";")[0].strip() != "application/json":
        await _reply(send, 415, "application/json required")
        return
    body = json.loads(await read_body(receive, 4096) or b"{}")
    page, language = body.get("page"), body.get("language")
    from ...rem.config import LANGUAGE
    from ...rem.files import Notebook
    if not isinstance(language, str) or not LANGUAGE.fullmatch(language):
        await _reply(send, 400, json.dumps({"state": "failed", "error": "language must be a tag such as zh or ja"}),
                     "application/json")
        return
    if page not in await asyncio.to_thread(Notebook(root).list):
        await _reply(send, 400, json.dumps({"state": "failed", "error": "no such page"}), "application/json")
        return
    await _reply(send, 200, json.dumps(_progress(root, page, language), ensure_ascii=False), "application/json")


def _progress(root, page: str, language: str) -> dict:
    """Start the translation once; later polls read where it is."""
    from ...rem.translate import cached, translate
    key = (str(root), page, language)
    task = TASKS.get(key)
    if task is None and (text := cached(root, page, language)) is not None:
        return {"state": "ready", "text": text}
    if task is None:
        task = TASKS[key] = asyncio.get_running_loop().create_task(asyncio.to_thread(translate, root, page, language))
    if not task.done():
        return {"state": "running"}
    del TASKS[key]
    if task.exception() is not None:
        return {"state": "failed", "error": str(task.exception())}
    return {"state": "ready", "text": task.result()}


def approval_tick(root, create_agent, storage, result_ttl, extra_tick=None, *, routes=None):
    """Attach durable REM outbox delivery to the Host's existing minute clock."""
    async def tick(at):
        from ...rem.approvals import expire_asks, release
        from ...rem.tasks import host_dispatch

        def dispatch(item):
            return host_dispatch(root, item)

        if root is not None and root.is_dir():
            # An ask nobody answered in a day is a deny (DD-082); checked on the same clock as the outbox.
            await asyncio.to_thread(expire_asks, root, at)
            await asyncio.to_thread(release, root, at=at, dispatch=dispatch)
            if routes and routes.get("bot_turn"):
                from ...rem.task_questions import expire_runtime_asks, retry_chat_answers
                from ...rem.tasks import retry_bot_queue
                from ...rem.work import InitialSender, retry_initial
                try:
                    from ...rem.work_supervisor import after_turn
                    await asyncio.to_thread(after_turn, routes)
                    await asyncio.to_thread(retry_chat_answers, root)
                    if registry := routes.get("bot_registry"):
                        await asyncio.to_thread(expire_runtime_asks, root, registry)
                    sender = local_bot_sender(routes, retry=True)
                    await asyncio.to_thread(retry_bot_queue, root, sender)
                    if routes.get("ensure_bot_owner"):
                        await asyncio.to_thread(retry_initial, root, InitialSender(sender),
                                                host=routes.get("initial_delivery_host", ""),
                                                authorized=getattr(routes.get("trust_agent"), "is_admin", None))
                except Exception:
                    logging.getLogger(__name__).exception("Bot queue retry failed")
        if extra_tick is not None:
            await extra_tick(at)

    return tick
