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
    return _run_reader_js(reader_functions("todoMarkClosed", "connectionTasks") + """
      const REM = {connections: """ + json.dumps(services) + """, todo_marks: {}};
      console.log(JSON.stringify(connectionTasks().map(row => row.title)));
    """)


def test_fresh_services_and_tasks(tmp_path):
    services = rows(tmp_path)
    assert {r["name"] for r in services} == {
        "Gmail", "Outlook", "Google Calendar", "Outlook Calendar", "Teams", "WeChat",
        "WhatsApp", "Slack", "Asana", "Notion", "Feishu", "Lark", "Jira", "Codex", "Claude Code"}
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


def test_connections_page_renders_scoped_import_stall_and_absolute_command(tmp_path):
    from connectonion.rem.connections import connections
    services = connections(tmp_path, sources={}, stale=[
        {"source": "codex-about-roadmap", "kind": "codex", "last": "2026-12-04T12:00Z", "days": 8, "fix": "session_import"}])
    result = _run_reader_js(reader_functions("connectionsPage", "connectionAction") + """
      const REM = {connections: """ + json.dumps(services) + """};
      const el = (tag, attrs, children = []) => ({tag, ...attrs, children});
      const liveHere = () => false, route = () => ({}), openSettings = () => {};
      const main = {replaceChildren() {}, rows: [], appendChild(row) {if (row.tag === "div") this.rows.push(row.children);}};
      connectionsPage(main);
      console.log(JSON.stringify(main.rows.map(([name, action]) =>
        [name.children[0].text, name.children[1].text, action.tag === "details" ? action.children[1].text : action.text])));
    """)
    assert len(result) == len(services)
    assert ["Codex", "Session files waiting for import", f"co rem --root {shlex.quote(str(tmp_path.resolve()))} sync --source codex-about-roadmap"] in result
    assert ["Gmail", "Not connected", "co auth google"] in result


def test_calendar_grant_is_separate_from_mail_and_refreshable_access_expiry(tmp_path, monkeypatch):
    monkeypatch.setenv("GOOGLE_SCOPES", "gmail.readonly")
    monkeypatch.setenv("GOOGLE_ACCESS_TOKEN", "fixture")
    monkeypatch.setenv("GOOGLE_TOKEN_EXPIRES_AT", "2000-01-01T00:00:00Z")
    assert "Reconnect Gmail" in tasks(rows(tmp_path))
    monkeypatch.setenv("GOOGLE_REFRESH_TOKEN", "fixture")
    assert tasks(rows(tmp_path)) == ["Connect a calendar"]


def test_fresh_task_list_is_reachable_and_owner_only(tmp_path):
    result = _run_reader_js(reader_functions("todoMarkClosed", "railHas", "connectionTasks") + """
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


def session_source(root):
    directory = root / 'transcripts'
    directory.mkdir()
    write_json(state_path(root, 'subscriptions.json'), {'codex': {
        'kind': 'codex', 'root': str(directory), 'enabled': True, 'consented': True,
        'consented_at': '2026-01-01T00:00:00+00:00'}})
    return directory


def test_session_import_progress_without_mapping_needs_no_recovery(tmp_path):
    from connectonion.rem import service, sessions
    service.prepare(tmp_path)
    directory = session_source(tmp_path)
    for i in range(2):
        (directory / f'rollout-{i}.jsonl').write_text('{}\n')
        sessions.import_sessions(tmp_path, consented_only=True)
        assert not any(issue['kind'] == 'codex' for issue in service.stale_sources(tmp_path))
        assert not any('Codex' in title for title in tasks(rows(tmp_path)))


def test_failed_session_import_has_live_sync_and_snapshot_explanation(tmp_path, monkeypatch):
    import pytest
    from connectonion.rem import service, sessions
    service.prepare(tmp_path)
    directory = session_source(tmp_path)
    (directory / 'rollout-one.jsonl').write_text('{}\n')
    def fail(*args, **kwargs):
        raise OSError('unreadable transcript')
    with monkeypatch.context() as patch:
        patch.setattr(sessions, '_import_file', fail)
        with pytest.raises(OSError):
            sessions.import_sessions(tmp_path, consented_only=True)
    services = rows(tmp_path)
    result = _run_reader_js(reader_functions("todoMarkClosed", "todoCircle", "todoDeleteButton", "bindTodoSwipe",
                                            "dressTodoRow", "connectionTasks", "connectionTaskRow",
                                            "connectionAction", "sourceFixButton") + """
        const REM = {connections: """ + json.dumps(services) + """, todo_marks: {}};
        const el = (tag, attrs, children = []) => ({tag, ...attrs, children});
        let live = true;
        const liveHere = () => live;
        const task = connectionTasks().find(task => task.row?.id === 'codex');
        const button = connectionTaskRow(task); live = false;
        console.log(JSON.stringify([button, connectionTaskRow(task)]));
    """)
    live, snapshot = result
    assert any(child.get('text') == 'Sync now' for child in live['children'] if isinstance(child, dict))
    assert 'live reader' in str(snapshot)
    assert 'co rem' not in str(result)
    sessions.import_sessions(tmp_path, consented_only=True)
    assert not any('Codex' in title for title in tasks(rows(tmp_path)))


def test_stalled_import_requires_overdue_unimported_files_and_recovers_through_host(tmp_path, monkeypatch):
    import asyncio
    import os
    from datetime import timedelta
    from connectonion.network.host.rem_http import handle_rem_http
    from connectonion.rem import service
    from connectonion.rem.live_host import reader_token

    service.prepare(tmp_path)
    directory = session_source(tmp_path)
    path = directory / "rollout-pending.jsonl"
    path.write_text("{}\n")
    assert not any(row['kind'] == 'codex' for row in service.stale_sources(tmp_path))
    overdue = (service.now() - timedelta(days=3)).timestamp()
    os.utime(path, (overdue, overdue))
    row = next(row for row in rows(tmp_path) if row['id'] == 'codex')
    assert row['fix'] == 'session_import' and row['source'] == 'codex'

    scope = {"method": "POST", "path": "/rem/source-fix", "client": ("127.0.0.1", 1),
             "headers": [(b"host", b"localhost"), (b"content-type", b"application/json"),
                         (b"cookie", f"co_rem={reader_token(tmp_path)}".encode())]}

    def post(name):
        sent = []
        async def receive():
            return {"type": "http.request", "body": json.dumps({"fix": "session_import", "source": name}).encode()}
        async def send(event):
            sent.append(event)
        asyncio.run(handle_rem_http(scope, receive, send, {"rem_root": tmp_path, "identity_dir": tmp_path}))
        return sent[0]["status"], json.loads(sent[-1]["body"])

    refreshed = []
    monkeypatch.setattr("connectonion.rem.reader.owner_changed", lambda root, builds: refreshed.append(builds))
    assert post("claude-code")[0] == 400  # no consent
    assert post("codex") == (200, {"synced": True})
    assert refreshed == [("live", "full", "remote")]
    assert not any('Codex' in title for title in tasks(rows(tmp_path)))


def test_connection_poll_and_layer_boundary():
    from pathlib import Path
    from connectonion.rem import connections
    import inspect
    script = Path(connections.__file__).with_name('reader_ui') / 'scripts/router_evidence_palette.js'
    assert 'setInterval(refreshVisibleConnections, 60000)' in script.read_text()
    assert 'cli.commands' not in inspect.getsource(connections.other_services)
    assert 'service._' not in inspect.getsource(connections.rem_command)
