"""Settings and To-do present the same current connection evidence."""
import json
import shlex

from connectonion.rem.files import state_path, write_json
from test_rem_reader import _run_reader_js
from test_rem_today import reader_functions


def rows(root):
    from connectonion.rem.connections import connections
    return connections(root)


def tasks(services):
    return _run_reader_js(reader_functions("connectionTasks") + """
      const REM = {connections: """ + json.dumps(services) + """};
      console.log(JSON.stringify(connectionTasks().map(row => row.title)));
    """)


def test_fresh_services_and_tasks(tmp_path):
    services = rows(tmp_path)
    assert {r["name"] for r in services} == {
        "Gmail", "Outlook", "Google Calendar", "Outlook Calendar", "Teams", "WeChat",
        "WhatsApp", "Slack", "Asana", "Notion", "Feishu", "Lark", "Codex", "Claude Code"}
    assert tasks(services) == ["Connect your mailbox", "Connect a calendar"]


def test_expired_outlook_task_closes_when_healthy(tmp_path, monkeypatch):
    monkeypatch.setenv("MICROSOFT_ACCESS_TOKEN", "fixture")
    monkeypatch.setenv("MICROSOFT_SCOPES", "Mail.Read")
    path = state_path(tmp_path, "source_reads.json")
    write_json(path, {"outlook": {"error": "authorization expired", "code": "reauth_required"}})
    services = rows(tmp_path)
    assert next(r for r in services if r["id"] == "outlook")["state"] == "Expired"
    assert "Reconnect Outlook" in tasks(services)
    write_json(path, {"outlook": {"error": "", "ok_at": "2026-12-11"}})
    services = rows(tmp_path)
    assert next(r for r in services if r["id"] == "outlook")["state"] == "Connected"
    assert tasks(services) == ["Connect a calendar"]


def test_settings_order_and_disclosure():
    js = reader_functions("renderSettings")
    assert js.index("connectionSummary()") < js.index('row("Interface language"') < js.index('row("Theme"')
    assert js.index('el("details"') < js.index("modelsSection()")


def test_connections_page_renders_scoped_stall_date_and_command(tmp_path):
    from connectonion.rem.connections import connections
    services = connections(tmp_path, sources={}, stale=[
        {"source": "codex-about-roadmap", "kind": "codex", "last": "2026-12-04T12:00Z", "days": 8}])
    result = _run_reader_js(reader_functions("connectionsPage", "connectionAction") + """
      const REM = {connections: """ + json.dumps(services) + """};
      const el = (tag, attrs, children = []) => ({tag, ...attrs, children});
      const liveHere = () => false, route = () => ({}), openSettings = () => {};
      const main = {replaceChildren() {}, rows: [], appendChild(row) {this.rows.push(row.children);}};
      connectionsPage(main);
      console.log(JSON.stringify(main.rows.map(([name, action]) =>
        [name.children[0].text, name.children[1].text, action.text])));
    """)
    assert len(result) == len(services)
    assert ["Codex", "Stale since 2026-12-04", f"co rem --root {shlex.quote(str(tmp_path.resolve()))} sync --source codex-about-roadmap"] in result
    assert ["Gmail", "Not connected", "co auth google"] in result


def test_calendar_grant_is_separate_from_mail_and_refreshable_access_expiry(tmp_path, monkeypatch):
    monkeypatch.setenv("GOOGLE_SCOPES", "gmail.readonly")
    monkeypatch.setenv("GOOGLE_ACCESS_TOKEN", "fixture")
    monkeypatch.setenv("GOOGLE_TOKEN_EXPIRES_AT", "2000-01-01T00:00:00Z")
    assert "Reconnect Gmail" in tasks(rows(tmp_path))
    monkeypatch.setenv("GOOGLE_REFRESH_TOKEN", "fixture")
    assert tasks(rows(tmp_path)) == ["Connect a calendar"]


def test_fresh_task_list_is_reachable_and_owner_only(tmp_path):
    result = _run_reader_js(reader_functions("railHas", "connectionTasks") + """
      const REM = {connections: """ + json.dumps(rows(tmp_path)) + """};
      const threadEntries = () => [];
      const owner = railHas("open");
      REM.shared = true;
      console.log(JSON.stringify([owner, railHas("open"), connectionTasks()]));
    """)
    assert result == [True, False, []]


def test_owner_host_refreshes_grants_without_a_notebook_rebuild(tmp_path, monkeypatch):
    import asyncio
    from connectonion.network.host.rem_http import handle_rem_http
    from connectonion.rem.live_host import reader_token

    token = reader_token(tmp_path)
    scope = {"method": "GET", "path": "/rem/connections", "client": ("127.0.0.1", 1),
             "headers": [(b"host", b"localhost"), (b"cookie", f"co_rem={token}".encode())]}

    def get():
        sent = []

        async def send(event):
            sent.append(event)

        asyncio.run(handle_rem_http(scope, None, send, {"rem_root": tmp_path, "identity_dir": tmp_path}))
        assert sent[0]["status"] == 200
        return json.loads(sent[1]["body"])

    assert tasks(get()) == ["Connect your mailbox", "Connect a calendar"]
    monkeypatch.setenv("GOOGLE_SCOPES", "gmail.readonly calendar.readonly")
    monkeypatch.setenv("GOOGLE_ACCESS_TOKEN", "fixture")
    assert tasks(get()) == []
