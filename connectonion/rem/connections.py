"""Owner-facing connection evidence. Inspection never contacts a provider."""
import shlex
from pathlib import Path

from ..environment import global_config_dir
from ..inbox.whatsapp import WhatsApp
from ..provider_credentials import resolve_provider_credentials, token_expiry
from ..secret_store import stored_names
from . import service
from .coverage import fix_command
from .files import read_json, state_path


def oauth_state(record, scopes):
    granted = record.scopes.intersection(scopes)
    if not granted or not (record.get("ACCESS_TOKEN") or record.get("REFRESH_TOKEN")):
        return "Not connected"
    expiry = token_expiry(record.get("TOKEN_EXPIRES_AT"))
    if expiry and expiry <= service.now() and not record.get("REFRESH_TOKEN"):
        return "Expired"
    return "Connected"


def account_rows(root, *, inventory=False):
    reads = read_json(state_path(root, "source_reads.json"), {})
    calendar = read_json(state_path(root, "calendar.json"), {})
    google = resolve_provider_credentials("google")
    microsoft = resolve_provider_credentials("microsoft")
    rows = []
    for key, name, group, record, scopes, fix in (
        ("gmail", "Gmail", "mail", google, {"gmail.readonly", "gmail.modify", "https://mail.google.com/"}, "gmail_auth"),
        ("outlook", "Outlook", "mail", microsoft, {"Mail.Read", "Mail.ReadWrite", "Mail.ReadBasic"}, "outlook_auth"),
        ("google-calendar", "Google Calendar", "calendar", google, {"calendar", "calendar.readonly"}, "gmail_auth"),
        ("outlook-calendar", "Outlook Calendar", "calendar", microsoft, {"Calendars.Read", "Calendars.ReadWrite"}, "outlook_auth"),
        ("teams", "Teams", "", microsoft, {"Chat.Read", "Chat.ReadWrite", "ChannelMessage.Read.All"}, "outlook_auth"),
    ):
        state = oauth_state(record, scopes)
        has_grant = state != "Not connected"
        failure = reads.get(key, {})
        calendar_error = calendar.get("errors", {}).get(record.provider, {}) if group == "calendar" else {}
        if failure.get("code") == "reauth_required" or calendar_error.get("reason") == "auth" or expired_read(failure):
            state = "Expired"
        elif failure.get("error") or calendar_error:
            state = "Read failed"
        last = failure.get("ok_at") or (failure.get("at") if not failure.get("error") else None)
        rows.append(dict(id=key, name=name, state=state, group=group, fix=fix, command=fix_command(fix),
                         **({"credential": "oauth"} if inventory and has_grant else {}),
                         **({"last_read": last} if last else {})))
    return rows


def rem_command(root):
    return "co rem" if service.is_default_owner_root(root) else f"co rem --root {shlex.quote(str(root.resolve()))}"


def local_rows(root, sources):
    rows = []
    rem = rem_command(root)
    for key, name, fix, command in (
        ("wechat", "WeChat", "key_capture", fix_command("key_capture")),
        ("whatsapp", "WhatsApp", "whatsapp_link", fix_command("whatsapp_link")),
        ("codex", "Codex", "", f"{rem} sources add codex"),
        ("claude-code", "Claude Code", "", f"{rem} sources add claude-code"),
    ):
        if key in ("codex", "claude-code"):
            ready = any(s.get("enabled") and s.get("consented") and Path(s["root"]).is_dir()
                        for s in sources.values() if s.get("kind") == key)
            if ready:
                command = f"{rem} sync --source {key}"
        elif key == "wechat":
            ready = (global_config_dir() / "wechat" / "keys.json").is_file()
        else:
            ready = not WhatsApp().linked()
        state = "Connected" if key == "whatsapp" else "Source available"
        rows.append(dict(id=key, name=name, state=state if ready else "Not connected", fix=fix, command=command))
    return rows


def expired_read(receipt):
    message = str(receipt.get("error", "")).lower()
    return any(word in message for word in ("expired", "invalid_grant", "revoked"))


def connections(root, *, sources=None, stale=None):
    sources = service.subscriptions(root) if sources is None else sources
    stale = service.stale_sources(root) if stale is None else stale
    rows = account_rows(root) + local_rows(root, sources)
    for row in rows:
        key = row["id"]
        session = key in service.KINDS
        issue = next((s for s in stale if s.get("kind") == key and
                      (not session or s.get("fix") == "session_import")), None)
        if issue and row["state"] != "Expired":
            source = sources.get(issue["source"], {})
            since = issue.get("last") or source.get("consented_at") or source.get("since") or ""
            if session:
                row.update(fix="session_import", source=issue["source"],
                           command=f"{rem_command(root)} sync --source {shlex.quote(issue['source'])}")
                state = "Read failed" if issue.get("error") else "Stale"
            else:
                state = "Expired" if expired_read(issue) else "Stale"
            row.update(state=state, since=since[:10], days=issue["days"])
        source = sources.get(key, {})
        row["removed"] = bool(source.get("unsubscribed")) and not issue
        row["expected"] = bool(source.get("consented") and source.get("enabled"))
    rows += other_services()
    for row in rows:
        broken = row["state"] in ("Expired", "Stale", "Read failed")
        if row["id"] not in service.KINDS:
            broken |= row.get("expected", False) and row["state"] == "Not connected"
        if broken and not row.get("removed"):
            row["task"] = "Sync {service}" if row["fix"] == "session_import" else "Reconnect {service}"
    for group, title in (("mail", "Connect your mailbox"), ("calendar", "Connect a calendar")):
        choices = [row for row in rows if row.get("group") == group and not row.get("removed")]
        if choices and all(row["state"] == "Not connected" and not row["expected"] for row in choices):
            choices[0]["task"] = title
            choices[0]["setup"] = group
    return rows


def other_services():
    from ..environment import process_environment, read_env_file, selected_env_file, configured_secret
    required = {"slack": ["SLACK_BOT_TOKEN"], "asana": ["ASANA_ACCESS_TOKEN"],
                "notion": ["NOTION_API_KEY"], "feishu": ["FEISHU_APP_ID", "FEISHU_APP_SECRET"],
                "lark": ["LARK_APP_ID", "LARK_APP_SECRET"],
                "jira": ["JIRA_URL", "JIRA_EMAIL", "JIRA_API_TOKEN"]}
    sources = (process_environment(), read_env_file(selected_env_file()))
    encrypted = set(stored_names(global_config_dir()))
    notion = resolve_provider_credentials("notion")
    rows = []
    for key, keys in required.items():
        saved = all(k.lower() in encrypted or any(configured_secret(src.get(k)) for src in sources) for k in keys)
        if key == "notion":
            saved = saved or notion.get("ACCESS_TOKEN") or notion.get("REFRESH_TOKEN")
        fix = key + "_auth"
        rows.append(dict(id=key, name=key.title(), state="Credentials saved" if saved else "Not connected",
                         command=fix_command(fix), fix=fix))
    return rows


def live_services(listed):
    """Services REM reads live when a task asks, never on a schedule, for `co rem sources`. They were missing
    there although 1.9.9a1 added them, so nothing said they existed or how to connect one (#3864)."""
    onenote = dict(id="onenote", state=oauth_state(resolve_provider_credentials("microsoft"),
                                                 {"Notes.Read", "Notes.ReadWrite", "Notes.Read.All"}),
                   command=fix_command("outlook_auth"))
    return {row["id"]: {"read": "live, when a task asks", "state": row["state"],
                        **({"next": row["command"]} if row["state"] == "Not connected" else {})}
            for row in [onenote, *other_services()]
            if row["id"] in ("onenote", "notion", "jira") and row["id"] not in listed}

def owner_inventory(root: Path) -> list[dict]:
    """Only display metadata may leave the Host via authenticated owner settings."""
    rows = account_rows(root, inventory=True) + local_rows(root, service.subscriptions(root)) + other_services()
    result = []
    for row in rows:
        item = {key: row[key] for key in ("id", "name", "state")}
        if row.get("credential") == "oauth":
            item["credential"] = "oauth"
        elif row["state"] == "Credentials saved":
            item["credential"] = "service"
        result.append(item)
    return result
