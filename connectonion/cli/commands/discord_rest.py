"""Bot-only Discord REST operations and terminal output for the management CLI."""

import json
from urllib.parse import quote, unquote

import typer

try:
    from typer._click.globals import get_current_context
except ImportError:
    from click import get_current_context

from ...environment import selected_env_file
from .. import style
from .command_tips import mark_next_step_named, selected_tip, success_tips_enabled


def fail(message, tip="co discord bot", code=1):
    err = style.console(stderr=True)
    err.print(message, style="co.error", markup=False, emoji=False)
    err.print(style.next_line(selected_tip(tip)))
    mark_next_step_named()
    raise typer.Exit(code)


def _refused(response, path):
    status = response.status_code
    if status == 429:
        try:
            retry = float(response.json()["retry_after"])
        except (KeyError, TypeError, ValueError):
            retry = None
        hint = f"Wait {retry:g} seconds before retrying." if retry else "Wait before retrying."
    elif status == 403:
        hint = "Check bot permissions, channel overrides and role order."
        if path.endswith("/members"):
            hint += " Enable Server Members Intent on the Bot page."
    elif status == 401:
        hint = "Check DISCORD_BOT_TOKEN in the selected environment."
    elif status == 404:
        hint = "Check the IDs and whether the bot has access."
    elif status == 400:
        hint = "Check the fields and channel type."
    else:
        hint = "Check the current state before retrying."
    fail(f"Discord HTTP {status}. {hint}", "co discord setup" if status == 401 else "co discord server list")


def request(method, path, *, params=None, body=None, reason=None, token=None):
    import requests
    from ...inbox.discord import API, Discord

    # account() can pick a linked user. Administration always uses the bot.
    bot = Discord()
    if token is not None:
        bot.token = token
    if not bot.token:
        fail(f"Set DISCORD_BOT_TOKEN in {selected_env_file()} to manage servers. "
             "The linked inbox cannot authorize bot commands.", "co discord setup", 3)
    headers = bot._headers()
    if reason:
        headers["X-Audit-Log-Reason"] = quote(reason, safe="")
    try:
        response = requests.request(method, API + path, headers=headers, timeout=15,
                                    allow_redirects=False, params=params, json=body)
    except requests.RequestException as exc:
        fail(f"Discord request failed ({type(exc).__name__}). Check the result before retrying.")
    if not 200 <= response.status_code < 300:
        _refused(response, path)
    if response.status_code == 204:
        return {"ok": True, "method": method, "path": path}
    try:
        data = response.json()
    except ValueError:
        fail("Discord returned invalid JSON. Check the result before retrying.")
    if not isinstance(data, (dict, list)):
        fail("Unexpected Discord response. Check the result before retrying.")
    return data


def _line(row):
    """One readable row, with the exact ID needed for the next command."""
    if "message" in row and isinstance(row["message"], dict):
        return _line(row["message"])
    if "user" in row and isinstance(row["user"], dict):
        user = row["user"]
        fields = [user.get("id"), user.get("username"), row.get("nick"), row.get("reason"),
                  " ".join(row.get("roles", [])), row.get("communication_disabled_until")]
    elif "code" in row:
        fields = [row["code"], (row.get("channel") or {}).get("name"), row.get("uses"), row.get("expires_at")]
    elif "action_type" in row:
        fields = [row.get("id"), f"action {row['action_type']}", f"by {row.get('user_id')}",
                  f"on {row.get('target_id')}", row.get("reason")]
    elif "author" in row:
        fields = [row.get("id"), row.get("timestamp"), row["author"].get("username"),
                  row.get("content") or "[no visible text]"]
    else:
        fields = [row.get("id"), row.get("name"), row.get("username"), row.get("topic"),
                  row.get("scheduled_start_time")]
        if "type" in row:
            fields.append({0: "text", 2: "voice", 4: "category", 5: "announcement", 15: "forum"}
                          .get(row["type"], f"type {row['type']}"))
        if "permissions" in row:
            fields.append(f"permissions {row['permissions']}")
    return "  ".join(str(f) for f in fields if f is not None and f != "")


def _print(text):
    # Server names, nicknames and messages are untrusted terminal input.
    safe = "".join(c if c.isprintable() else " " for c in text)
    style.console().print(safe, markup=False, emoji=False)


def _details(data):
    for name, value in data.items():
        if name == "preview" and value is True:
            style.console().print("Preview · add --yes to apply", style="co.warn")
            continue
        if name in ("user", "author") and isinstance(value, dict):
            value = f"{value.get('username')} ({value.get('id')})"
        if name == "roles" and isinstance(value, list):
            value = f"{len(value)} roles" if value and isinstance(value[0], dict) else ", ".join(value)
        if value is not None and not isinstance(value, (dict, list)):
            _print(f"{name}  {value}")


def display(data, as_json, tip, *, title="", key=None):
    if as_json:
        print(json.dumps(data, ensure_ascii=False))
    else:
        rows = data[key] if key else data
        if isinstance(rows, list):
            style.console().print(f"{title} · {style.count(len(rows))}" if rows else f"No {title.lower()} returned.")
            for row in rows:
                _print(_line(row))
            if isinstance(data, dict) and data.get("has_more"):
                _print("More results available.")
        else:
            _details(rows)
    if success_tips_enabled():
        style.console(stderr=True).print(style.next_line(selected_tip(tip)))


def read(path, title, tip, as_json, *, key=None, **params):
    query = {name: value for name, value in params.items() if value is not None}
    data = request("GET", path, params=query)
    if key and (not isinstance(data, dict) or not isinstance(data.get(key), list)):
        fail(f"Discord returned no {key} field.")
    rows = data[key] if key else data
    if callable(tip):
        tip = tip(rows)
    display(data, as_json, tip, title=title, key=key)


def write(method, path, tip, yes, as_json, body=None, reason=None):
    if not yes:
        data = {"preview": True, "method": method, "path": path, "body": body, "reason": reason}
        ctx = get_current_context()
        command = "co " + ctx.command_path.split(" ", 1)[1]
        tip = f"{command} --help"
        if not as_json:
            action = command + (" --remove" if ctx.params.get("remove") else "")
            style.console().print(f"Preview · {action} as bot · add --yes to apply", style="co.warn")
            data = {"target": unquote(path), **(body or {}), "reason": reason}
            data.pop("allowed_mentions", None)
            for key in ("nick", "communication_disabled_until", "topic"):
                if key in data and data[key] in (None, ""):
                    data[key] = "(clear)"
    else:
        data = request(method, path, body=body, reason=reason)
        if not as_json:
            style.console().print("Discord bot · applied", style="co.ok")
    display(data, as_json, tip)
