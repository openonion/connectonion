"""Explicit, bounded history reads for a linked Discord inbox. No Gateway or sends."""

import httpx


def _get(user, path, **params):
    try:
        response = user.http.get(path, params=params)
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Discord history request failed ({type(exc).__name__}).") from None
    try:
        user._fail_closed(response)
    except RuntimeError:
        raise RuntimeError("Discord stopped this session. Check the account in the official app.") from None
    if response.status_code != 200:
        raise RuntimeError(f"Discord refused history (HTTP {response.status_code}). No automatic retries.")
    try:
        return response.json()
    except ValueError:
        raise RuntimeError("Discord history response was not JSON.") from None


def _snowflake(value):
    return isinstance(value, str) and value.isascii() and value.isdigit() and 0 < len(value) <= 20 and 0 < int(value) < 2**64


def _channels(user, chat, count):
    rows = _get(user, "/users/@me/channels")
    if not isinstance(rows, list):
        raise RuntimeError("Discord returned an invalid conversation list.")
    direct = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("type") != 1 or row.get("guild_id") is not None:
            continue
        if any(peer.get("bot") or peer.get("system") for peer in row.get("recipients") or []):
            continue
        channel = row.get("id")
        if _snowflake(channel) and (not chat or channel == chat):
            last = row.get("last_message_id")
            direct[channel] = int(last) if _snowflake(last) else 0
    if chat and not direct:
        raise RuntimeError("That ID is not an existing one-to-one DM for the linked account.")
    return sorted(direct, key=direct.get, reverse=True)[:count]


def _page(user, channel, size, cursor):
    params = {"limit": size}
    if cursor:
        params["before"] = cursor
    rows = _get(user, f"/channels/{channel}/messages", **params)
    if not isinstance(rows, list) or len(rows) > size:
        raise RuntimeError("Discord returned an invalid history page.")
    for row in rows:
        if (not isinstance(row, dict) or row.get("channel_id") != channel or row.get("guild_id") is not None
                or not _snowflake(row.get("id")) or (cursor and int(row["id"]) >= int(cursor))
                or not isinstance(row.get("author"), dict) or not _snowflake(row["author"].get("id"))):
            raise RuntimeError("Unexpected DM history record or cursor. Stopped before saving.")
    return rows


def _conversation(user, channel, limit, before, received, sent):
    seen = 0
    cursor = before
    while seen < limit:
        size = min(100, limit - seen)
        rows = _page(user, channel, size, cursor)
        if not rows:
            break
        seen += len(rows)
        cursor = min((row["id"] for row in rows), key=int)
        for row in rows:
            message = user.to_message(row, include_self=True)
            if message is None:
                continue
            message.history = True
            message.chat_type = "direct"
            message.mentioned = False
            target = sent if message.sender == user._me_id else received
            target[message.id] = message
        if len(rows) < size:
            break
    return {"chat": channel, "scanned": seen, "before": cursor if seen == limit else None}


def backfill(user, destination, *, chat=None, chats=1, limit=50, before=None):
    """Fetch all requested pages before touching either history file."""
    if user.missing():
        raise RuntimeError("The linked Discord session is missing or stopped.")
    me = _get(user, "/users/@me")
    if not isinstance(me, dict) or me.get("bot") or not _snowflake(me.get("id")):
        raise RuntimeError("Cannot verify the personal Discord identity.")
    if user._me_id and me["id"] != user._me_id:
        raise RuntimeError("Discord account changed. Check the linked identity.")
    user._me_id = me["id"]
    received, sent = {}, {}
    summaries = [_conversation(user, channel, limit, before, received, sent)
                 for channel in _channels(user, chat, chats)]
    incoming, outgoing = destination.record_conversation_history(
        sorted(received.values(), key=lambda m: int(m.id)), sorted(sent.values(), key=lambda m: int(m.id)))
    return {"received": incoming, "sent": outgoing, "chats": summaries,
            "scanned": sum(row["scanned"] for row in summaries)}
