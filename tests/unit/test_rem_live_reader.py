"""The live reader on this computer: owner-only by the token beside the Host's key,
loopback-only, and able to ask co ai for a translation it then polls."""

import asyncio
import base64
import gzip
import json
import re
import socket
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import connectonion
from connectonion.network.host import rem_http
from connectonion.network.host.http_router import handle_http
from connectonion.rem import live_host, reader
from connectonion.rem.config import prepare

PAGE = "# Alice Chen\n\n## Facts\n- Role: founder [1]\n\n## Sources\n- [1] gmail:abc — intro\n"


@pytest.fixture
def host(tmp_path):
    root, identity = tmp_path / "rem", tmp_path / "co"
    prepare(root)
    identity.mkdir()
    (root / "people" / "alice-chen.md").write_text(PAGE)
    rem_http.TASKS.clear()
    return SimpleNamespace(root=root, routes={"rem_root": root, "identity_dir": identity},
                           token=live_host.reader_token(identity))


def call(routes, method, path, *, query=b"", cookie="", body=b"", client="127.0.0.1",
         host_header="127.0.0.1:8123", content_type="application/json", language=""):
    headers = [[b"host", host_header.encode()], [b"content-type", content_type.encode()]]
    if cookie:
        headers.append([b"cookie", cookie.encode()])
    if language:
        headers.append([b"accept-language", language.encode()])
    scope = {"type": "http", "method": method, "path": path, "query_string": query,
             "headers": headers, "client": (client, 50000)}
    sent = []

    async def receive():
        return {"body": body, "more_body": False}

    async def send(message):
        sent.append(message)

    async def run():
        await handle_http(scope, receive, send, route_handlers=routes, storage=Mock(), trust="careful", start_time=0)
    asyncio.run(run())
    head = dict((k.decode(), v.decode()) for k, v in sent[0]["headers"])
    return sent[0]["status"], head, sent[1]["body"].decode()


def test_the_token_is_traded_for_a_strict_cookie_and_leaves_the_address_bar(host):
    status, head, _ = call(host.routes, "GET", "/rem", query=b"token=" + host.token.encode())
    assert status == 303 and head["location"] == "/rem"
    assert "HttpOnly" in head["set-cookie"] and "SameSite=Strict" in head["set-cookie"]
    status, head, page = call(host.routes, "GET", "/rem", cookie=f"co_rem={host.token}")
    assert status == 200 and head["x-frame-options"] == "DENY"
    assert '"live": true' in page and "Alice Chen" in page


@pytest.mark.parametrize("kwargs", [
    {},                                                   # no token at all
    {"query": b"token=wrong"},
    {"cookie": "co_rem=wrong"},
])
def test_without_the_owner_token_nothing_is_read(host, kwargs):
    status, _, body = call(host.routes, "GET", "/rem", **kwargs)
    # D-60: the Host's own 401 page names no command; it is a styled page in the browser's language with one button.
    assert status == 401 and "Alice" not in body and "co rem" not in body
    assert body.startswith("<!doctype html>") and "<style>" in body and "Try again</button>" in body


def test_the_session_ended_page_speaks_chinese_with_one_reopen_button(host):
    """Mac review of rc31: every tab died on upgrade into a bare English line in monospace on white."""
    status, head, body = call(host.routes, "GET", "/rem", cookie="co_rem=wrong", language="zh-CN,zh;q=0.9")
    assert status == 401 and head["content-type"].startswith("text/html")
    assert '<html lang="zh">' in body and "会话断开了" in body and body.count("<button") == 1 and "重新打开</button>" in body


@pytest.mark.parametrize("others", [
    'prefs={"theme":"dark"}',          # a JSON value from another app on 127.0.0.1
    'note=hello world',                # a space
    'label="unterminated',             # an unbalanced quote
])
def test_another_apps_cookie_on_localhost_never_signs_the_reader_out(host, others):
    """SimpleCookie dropped every cookie when any other cookie on 127.0.0.1 (any port) was malformed, so the
    reader's own cookie went missing and the open tab answered 401."""
    status, _, page = call(host.routes, "GET", "/rem", cookie=f"{others}; co_rem={host.token}")
    assert status == 200 and "Alice Chen" in page


def test_the_reader_cookie_outlives_a_browser_restart_and_a_host_restart(host):
    _, head, _ = call(host.routes, "GET", "/rem", query=b"token=" + host.token.encode())
    assert "Max-Age=2592000" in head["set-cookie"]
    # A new Host on the same notebook reads the same token file, so the old tab's cookie still works.
    status, _, page = call(dict(host.routes), "GET", "/rem", cookie=f"co_rem={host.token}")
    assert status == 200 and "Alice Chen" in page


def test_the_3d_engine_comes_from_the_host_and_no_page_carries_it(host):
    """#3309 review: the 1.4 MB three.js build is not inlined. The signed-in live reader fetches it from the
    Host the first time the knowledge graph opens in 3D; the snapshot, which has no Host, draws the 2D map."""
    status, head, body = call(host.routes, "GET", reader.GRAPH_3D_URL, cookie=f"co_rem={host.token}")
    assert status == 200 and head["content-type"].startswith("text/javascript")
    assert body.startswith("// Version 1.80.2 3d-force-graph")
    assert call(host.routes, "GET", reader.GRAPH_3D_URL)[0] == 401, "signed in like every other reader path"
    engine = reader.GRAPH_3D.read_text(encoding="utf-8")[:400]
    live, snapshot = reader.render(host.root, live=True), reader.render(host.root, local=True)
    assert engine not in live and engine not in snapshot
    assert f'"graph_3d": "{reader.GRAPH_3D_URL}"' in live
    assert '"graph_3d": ""' in snapshot


@pytest.mark.parametrize("kwargs", [
    {"client": "192.168.1.20"},                           # another machine on the LAN
    {"host_header": "evil.example:8123"},                 # a rebound DNS name
])
def test_only_loopback_is_answered_even_with_the_token(host, kwargs):
    status, _, body = call(host.routes, "GET", "/rem", cookie=f"co_rem={host.token}", **kwargs)
    assert status == 404 and "Alice" not in body


def test_a_host_without_a_notebook_says_so(host):
    host.routes["rem_root"] = host.root / "missing"
    status, _, body = call(host.routes, "GET", "/rem", cookie=f"co_rem={host.token}")
    assert status == 404 and "co rem init" in body


def test_translate_validates_before_any_model_call(host, monkeypatch):
    monkeypatch.setattr("connectonion.rem.translate.translate", lambda *a: pytest.fail("model called"))
    cookie = f"co_rem={host.token}"
    ask = lambda payload, **kw: call(host.routes, "POST", "/rem/translate", cookie=cookie,
                                     body=json.dumps(payload).encode(), **kw)
    assert ask({"page": "people/alice-chen.md", "language": "zh"}, content_type="text/plain")[0] == 415
    assert ask({"page": "people/alice-chen.md", "language": "../x"})[0] == 400
    assert ask({"page": "config.yaml", "language": "zh"})[0] == 400
    assert ask({"page": "../secret.md", "language": "zh"})[0] == 400
    status, _, _ = call(host.routes, "POST", "/rem/translate", body=b'{"page":"people/alice-chen.md","language":"zh"}')
    assert status == 401


def test_translate_runs_once_and_is_polled_until_ready(host, monkeypatch):
    calls = []

    def fake(root, page, language):
        calls.append((page, language))
        return "# Alice Chen\n\n中文\n"
    monkeypatch.setattr("connectonion.rem.translate.translate", fake)
    body = json.dumps({"page": "people/alice-chen.md", "language": "zh"}).encode()
    cookie = f"co_rem={host.token}"

    async def poll():
        loop_calls = []
        for _ in range(50):
            scope = {"type": "http", "method": "POST", "path": "/rem/translate", "query_string": b"",
                     "client": ("127.0.0.1", 1), "headers": [[b"host", b"localhost:8123"],
                                                             [b"content-type", b"application/json"],
                                                             [b"cookie", cookie.encode()]]}
            sent = []

            async def receive():
                return {"body": body, "more_body": False}

            async def send(message):
                sent.append(message)
            await rem_http.handle_rem_http(scope, receive, send, host.routes)
            answer = json.loads(sent[1]["body"])
            loop_calls.append(answer["state"])
            if answer["state"] != "running":
                return loop_calls, answer
            await asyncio.sleep(0.01)
    states, answer = asyncio.run(poll())
    assert states[0] == "running" and answer == {"state": "ready", "text": "# Alice Chen\n\n中文\n"}
    assert calls == [("people/alice-chen.md", "zh")] and rem_http.TASKS == {}


def test_a_failed_translation_is_reported_then_can_be_asked_again(host, monkeypatch):
    from connectonion.rem.files import RemError

    def fail(root, page, language):
        raise RemError("Codex is not signed in; run `codex login` and translate again")
    monkeypatch.setattr("connectonion.rem.translate.translate", fail)

    async def twice():
        first = rem_http._progress(host.root, "people/alice-chen.md", "zh")
        while (answer := rem_http._progress(host.root, "people/alice-chen.md", "zh"))["state"] == "running":
            await asyncio.sleep(0.01)
        return first, answer, rem_http._progress(host.root, "people/alice-chen.md", "zh")
    first, failed, again = asyncio.run(twice())
    assert first["state"] == "running" and "codex login" in failed["error"] and again["state"] == "running"


def test_the_reader_token_is_private_and_stable(tmp_path):
    token = live_host.reader_token(tmp_path)
    assert len(token) >= 32 and live_host.reader_token(tmp_path) == token
    if live_host.os.name != "nt":
        assert (tmp_path / "rem-reader-token").stat().st_mode & 0o777 == 0o600


def test_bare_open_starts_the_local_reader(tmp_path, monkeypatch):
    monkeypatch.setattr(live_host, "ensure_local", lambda address, **k: ("http://127.0.0.1:9/rem?token=t", None))
    opened = []
    monkeypatch.setattr(reader.webbrowser, "open", opened.append)
    result = reader.local_or_snapshot(tmp_path, "owner", launch=True)
    assert opened == ["http://127.0.0.1:9/rem?token=t"] and result["page"] == "http://127.0.0.1:9/rem"


def test_bare_open_falls_back_to_the_snapshot_and_says_why(tmp_path, monkeypatch):
    prepare(tmp_path)
    monkeypatch.setattr(live_host, "ensure_local", lambda address, **k: (None, "co ai exited during startup"))
    result = reader.local_or_snapshot(tmp_path, "owner", launch=False)
    # The snapshot the owner asked to see still opens: a fallback, not a failure.
    assert result["link"].startswith("file://") and "live_startup_failed" not in result
    assert "co ai exited during startup" in result["live"]
    unowned = reader.local_or_snapshot(tmp_path, None, launch=False)
    assert unowned["link"].startswith("file://") and "default notebook" in unowned["live"]


def test_ensure_local_uses_a_running_host_and_never_starts_a_second(tmp_path, monkeypatch):
    monkeypatch.setattr("connectonion.project.selected_identity_dir", lambda: tmp_path)
    live_host.write_json(tmp_path / "rem-live-host.json", {"address": "owner", "pid": 1, "port": 9123})
    monkeypatch.setattr(live_host, "answers", lambda port, address: port == 9123)
    monkeypatch.setattr(live_host, "ensure_online", lambda address, **k: pytest.fail("started a Host"))
    url, failure = live_host.ensure_local("owner")
    assert failure is None and url == f"http://127.0.0.1:9123/rem?token={live_host.reader_token(tmp_path)}"


def test_ensure_local_starts_co_ai_when_nothing_answers(tmp_path, monkeypatch):
    monkeypatch.setattr("connectonion.project.selected_identity_dir", lambda: tmp_path)
    started = []

    def online(address, **k):
        started.append(address)
        live_host.write_json(tmp_path / "rem-live-host.json", {"address": address, "pid": 1, "port": 9124})
    monkeypatch.setattr(live_host, "ensure_online", online)
    monkeypatch.setattr(live_host, "answers", lambda port, address: bool(started) and port == 9124)
    url, failure = live_host.ensure_local("owner")
    assert started == ["owner"] and url.startswith("http://127.0.0.1:9124/rem?token=")


def test_a_host_on_an_unknown_port_is_named_not_duplicated(tmp_path, monkeypatch):
    monkeypatch.setattr("connectonion.project.selected_identity_dir", lambda: tmp_path)
    monkeypatch.setattr(live_host, "ensure_online", lambda address, **k: None)
    monkeypatch.setattr(live_host, "answers", lambda port, address: False)
    url, failure = live_host.ensure_local("owner")
    assert url is None and "co rem open --live" in failure


def test_the_rem_path_is_reserved_from_publisher_routes():
    from connectonion.network.host.http_routes import _RESERVED_PREFIXES
    assert "/rem" in _RESERVED_PREFIXES


def test_remote_read_uses_only_the_owners_cached_page(host, cache, clock, monkeypatch):
    from connectonion.network.host.ws_router.rem import handle_rem_read

    owner_text = "An owner-only detail [sensitive]"
    person = host.root / "people/alice-chen.md"
    person.write_text(f"# Alice Chen\n\n## Insight\n- {owner_text}\n- Public note\n")
    reader.refresh(host.root, ("file",))
    assert owner_text in reader._read(reader._cached(host.root, "file.html"))
    sent = []
    trust = SimpleNamespace(is_admin=lambda address: address == "owner")
    routes = {**host.routes, "trust_agent": trust}

    async def send(message):
        sent.append(message)

    def read(address):
        conn = {"authenticated": True, "signed_commands": True, "agent_address": address}
        asyncio.run(handle_rem_read({"request_id": "request"}, send, conn, routes))
        return sent[-1]

    assert not read("guest")["ok"] and not cache
    assert "preparing" in read("owner")["error"]
    assert cache == [host.root]
    # The remote reader's pages are answered from the full snapshot, so a remote read keeps it current too (#3699).
    reader.refresh(host.root, ("remote", "shared", "full"))
    cache.clear()

    def no_inline_render(*args, **kwargs):
        pytest.fail("a remote read rendered the notebook on the request path")

    monkeypatch.setattr(reader, "snapshot", no_inline_render)
    response = read("owner")
    # WIKI_READ is owner-only: he sees his page with sensitive text removed before transmission (#3725).
    assert response["ok"] and "Public note" in response["html"] and "An owner-only detail" not in response["html"]
    assert "An owner-only detail" not in reader.cached_page(host.root, reader.SHARED_PAGE)[0]
    assert not read("guest")["ok"] and not cache
    clock[0] += reader.STALE_SCHEDULE_SECONDS + 1
    assert read("owner")["html"] == response["html"] and cache == [host.root]


def test_remote_snapshot_compresses_large_details_without_dropping_content(host):
    # Both the non-ASCII text and a literal script delimiter must survive the round trip.
    full = reader.snapshot(host.root, local=False)
    extra = "原始证据 </script>\n" * 1_300_000
    full["records"][0]["text"] += extra
    document = reader._page(full, live=False, compact=True)
    packed = json.loads(document.split('id="rem-detail" type="application/json">', 1)[1].split("</script>", 1)[0])
    detail = json.loads(gzip.decompress(base64.b64decode(packed["data"])))
    assert packed["encoding"] == "gzip+base64"
    assert len(document.encode("utf-8")) < 16 * 1024 * 1024
    assert detail["records"][0]["text"].endswith(extra)


def test_live_reader_reuses_its_page_until_notebook_or_template_changes(host, cache, clock, monkeypatch, tmp_path):
    # Since 2026-11-09 a change is served as the last page at once and rebuilt
    # behind it (reader.refresh is what the detached build runs), at most once
    # per REBUILD_INTERVAL. An edit REM did not make, in place, is found by the
    # background full check after FULL_CHECK_SECONDS; the open itself never walks.
    from connectonion.rem.files import Notebook, state_path
    builds, original = [], reader.snapshot

    def counted(root, **options):
        builds.append(options)
        return original(root, **options)
    monkeypatch.setattr(reader, 'snapshot', counted)
    template = tmp_path / 'reader-template.html'
    template.write_text('Example template /*__REM_DATA__*/null')
    monkeypatch.setattr(reader, 'TEMPLATE', template)
    get = lambda: call(host.routes, 'GET', '/rem', cookie=f'co_rem={host.token}')[2]
    page = get()
    assert get() == page and builds == [{'local': True, 'today': True}]
    reader.refresh(host.root)                       # only the deferred details are missing
    assert builds[1:] == [{'local': True}]           # the current shell is reused
    page = get()
    changes = [
        ('Alice Chen-Vale', lambda: (host.root / 'people/alice-chen.md').write_text(PAGE.replace('Alice Chen', 'Alice Chen-Vale'))),
        ('Alice Chen-Vale', lambda: state_path(host.root, 'map.json').write_text('{"owner": {}}')),
        ('Nora', lambda: (host.root / 'people/nora.md').write_text('# Nora')),          # added by hand
        ('Alice Chen-Vale', lambda: (host.root / 'people/nora.md').unlink()),           # removed by hand
        ('Alice Chen-Vale', lambda: Notebook(host.root).write('people/fern-holt.md', '# Fern Holt\n')),
        ('Updated template', lambda: template.write_text('Updated template /*__REM_DATA__*/null')),
    ]
    for shown, change in changes:
        change()
        clock[0] += reader.REBUILD_INTERVAL + 1
        cache.clear()
        builds.clear()
        # The last page, a rebuild behind it; marked when the key shows it behind (a hand edit only the walk finds is not).
        assert get().replace(reader.UPDATING, "") == page and cache == [host.root] and builds == []
        reader.refresh(host.root)
        assert builds == [{'local': True, 'today': True}, {'local': True}]
        page = get()
        assert shown in page and get() == page
    assert 'Nora' not in page
    # Authentication still runs for every request, including a cache hit.
    assert call(host.routes, 'GET', '/rem')[0] == 401


def test_live_reader_second_request_reuses_the_actual_snapshot(host, cache, monkeypatch):
    from connectonion.rem.store import refresh
    refresh(host.root)
    builds, original = [], reader.snapshot

    def counted(root, **options):
        builds.append(root)
        return original(root, **options)

    monkeypatch.setattr(reader, 'snapshot', counted)
    get = lambda: call(host.routes, 'GET', '/rem', cookie=f'co_rem={host.token}')[2]
    assert get() == get()
    assert builds == [host.root]


def test_lazy_notebook_data_is_authenticated_cached_and_invalidated(host, cache, clock, monkeypatch):
    calls, original = [], reader.snapshot

    def detail(root, **options):
        calls.append((root, options))
        data = original(root, **options)
        if 'today' not in options:
            data['conversations'] = {'example': {}}
        return data
    monkeypatch.setattr(reader, 'snapshot', detail)
    assert call(host.routes, 'GET', '/rem/data.json')[0] == 401
    assert call(host.routes, 'GET', '/rem/data.json', cookie=f'co_rem={host.token}',
                client='192.168.1.20')[0] == 404
    get = lambda: call(host.routes, 'GET', '/rem/data.json', cookie=f'co_rem={host.token}')
    status, headers, body = get()
    assert status == 200 and headers['content-type'].startswith('application/json')
    data = json.loads(body)
    assert data['conversations'] == {'example': {}} and 'Alice Chen' in json.dumps(data['records'])
    assert get()[2] == body and len(calls) == 1
    (host.root / 'people/alice-chen.md').write_text(PAGE + '\nChanged.')   # in place, not by REM
    cache.clear()
    assert get()[2] == body and cache == []          # the open never walks the notebook to see it
    clock[0] += reader.REBUILD_INTERVAL + 1
    assert get()[2] == body and cache == [host.root]  # the background full check is due
    reader.refresh(host.root, ['full'])
    assert len(calls) == 2 and 'Changed.' in get()[2]
    assert all(options == {'local': True} for _, options in calls)


def test_task_refresh_is_owner_only_and_reads_the_receipt(host):
    from connectonion.rem import tasks
    from connectonion.rem.files import write_json
    from pathlib import Path
    receipt = tasks.reserve(host.root, {'key': 'people/fern.md\nReview the pilot.',
        'keys': ['people/fern.md\nReview the pilot.'], 'record': 'people/fern.md',
        'title': 'Fern Vale', 'text': 'Review the pilot.', 'task': {'prompt': 'Review it.'}})
    write_json(Path(receipt['receipt']), {**receipt, 'result': 'failed', 'exit_code': 1})
    body = json.dumps({'id': receipt['id']}).encode()
    assert call(host.routes, 'POST', '/rem/task', body=body)[0] == 401
    status, _, text = call(host.routes, 'POST', '/rem/task', cookie=f'co_rem={host.token}', body=body)
    assert status == 200 and json.loads(text)['result'] == 'failed'
    assert call(host.routes, 'POST', '/rem/task', cookie=f'co_rem={host.token}', body=b'{}')[0] == 400


def test_task_stop_and_undo_go_through_the_owner_endpoint(host, monkeypatch):
    from connectonion.rem import tasks
    calls = []
    monkeypatch.setattr(tasks, 'stop', lambda root, task_id: calls.append(('stop', task_id)) or {'result': 'stopped'})
    monkeypatch.setattr(tasks, 'undo', lambda root, task_id: calls.append(('undo', task_id)) or {'status': 'cancelled'})
    task_id = 'a' * 32
    for action, expected in (('stop', {'result': 'stopped'}), ('undo', {'status': 'cancelled'})):
        body = json.dumps({'id': task_id, 'action': action}).encode()
        assert call(host.routes, 'POST', '/rem/task', body=body)[0] == 401
        status, _, text = call(host.routes, 'POST', '/rem/task', cookie=f'co_rem={host.token}', body=body)
        assert status == 200 and json.loads(text) == expected
    assert calls == [('stop', task_id), ('undo', task_id)]
    body = json.dumps({'id': task_id, 'action': 'push'}).encode()
    assert call(host.routes, 'POST', '/rem/task', cookie=f'co_rem={host.token}', body=body)[0] == 400


def test_a_hand_to_codex_or_claude_button_dispatches_any_pending_item(host, monkeypatch):
    from connectonion.rem import tasks
    calls = []
    monkeypatch.setattr(tasks, 'dispatch', lambda root, key, agent='codex': calls.append((key, agent)) or {'agent': agent, 'result': 'starting'})
    key = 'people/fern.md\nReview the pilot.'
    for agent in ('codex', 'claude'):
        body = json.dumps({'key': key, 'action': 'run', 'agent': agent}).encode()
        assert call(host.routes, 'POST', '/rem/task', body=body)[0] == 401
        status, _, text = call(host.routes, 'POST', '/rem/task', cookie=f'co_rem={host.token}', body=body)
        assert status == 200 and json.loads(text) == {'agent': agent, 'result': 'starting'}
    assert calls == [(key, 'codex'), (key, 'claude')]
    for bad in ({'key': key, 'action': 'run', 'agent': 'gemini'}, {'action': 'run', 'agent': 'claude'}):
        assert call(host.routes, 'POST', '/rem/task', cookie=f'co_rem={host.token}', body=json.dumps(bad).encode())[0] == 400


def test_a_key_no_unfinished_row_has_is_a_400_in_plain_words(host):
    body = json.dumps({'key': 'people/nobody.md\nNothing.', 'action': 'run', 'agent': 'codex'}).encode()
    status, _, text = call(host.routes, 'POST', '/rem/task', cookie=f'co_rem={host.token}', body=body)
    assert status == 400 and 'no longer open' in json.loads(text)['error']


def test_see_result_reads_what_the_agent_wrote(host):
    from connectonion.rem import tasks
    from connectonion.rem.files import write_json
    from pathlib import Path
    receipt = tasks.reserve(host.root, {'key': 'people/fern.md\nReview the pilot.',
        'keys': ['people/fern.md\nReview the pilot.'], 'record': 'people/fern.md',
        'title': 'Fern Vale', 'text': 'Review the pilot.', 'task': {'prompt': 'Review it.'}})
    body = json.dumps({'id': receipt['id'], 'action': 'result'}).encode()
    assert call(host.routes, 'POST', '/rem/task', cookie=f'co_rem={host.token}', body=body)[0] == 409  # still queued
    Path(receipt['deliverable']).write_text('# Pilot review\nFern can sign on Friday.\n')
    write_json(Path(receipt['receipt']), {**receipt, 'result': 'completed', 'exit_code': 0})
    status, _, text = call(host.routes, 'POST', '/rem/task', cookie=f'co_rem={host.token}', body=body)
    assert status == 200 and 'Fern can sign on Friday.' in json.loads(text)['text']


def test_talk_routes_are_owner_only_and_reach_the_conversation(host, monkeypatch):
    from connectonion.rem import conversations
    calls = []
    monkeypatch.setattr(conversations, 'begin', lambda root, agent, key=None, session=None:
                        calls.append(('begin', agent, key, session)) or {'id': 'a' * 32, 'state': 'working'})
    monkeypatch.setattr(conversations, 'say', lambda root, talk_id, text: calls.append(('say', talk_id, text)) or {'state': 'working'})
    monkeypatch.setattr(conversations, 'read', lambda root, talk_id: calls.append(('read', talk_id)) or {'state': 'idle'})
    for body in ({'action': 'begin', 'agent': 'claude', 'key': 'people/fern.md\nReview the pilot.'},
                 {'action': 'begin', 'session': 'sessions/fern.md'},
                 {'action': 'say', 'id': 'a' * 32, 'text': 'Draft it.'}, {'action': 'read', 'id': 'a' * 32}):
        raw = json.dumps(body).encode()
        assert call(host.routes, 'POST', '/rem/talk', body=raw)[0] == 401
        assert call(host.routes, 'POST', '/rem/talk', cookie=f'co_rem={host.token}', body=raw)[0] == 200
    assert calls == [('begin', 'claude', 'people/fern.md\nReview the pilot.', None), ('begin', 'codex', None, 'sessions/fern.md'),
                     ('say', 'a' * 32, 'Draft it.'), ('read', 'a' * 32)]
    for bad in ({'action': 'begin', 'agent': 'gemini', 'key': 'k'}, {'action': 'say', 'id': 'a' * 32}, {'action': 'push'}):
        assert call(host.routes, 'POST', '/rem/talk', cookie=f'co_rem={host.token}', body=json.dumps(bad).encode())[0] == 400


def test_a_snapshot_links_to_this_computers_live_reader_only_with_an_identity(host, monkeypatch):
    from connectonion import address
    identity = host.routes["identity_dir"]
    monkeypatch.setattr("connectonion.project.selected_identity_dir", lambda: identity)
    assert live_host.live_link() == ""                        # no key here: no live reader to link to
    address.save(address.generate(), identity)
    assert live_host.live_link() == f"http://127.0.0.1:8000/rem?token={host.token}"
    live_host.write_json(identity / "rem-live-host.json", {"port": 9125})
    assert live_host.live_link() == f"http://127.0.0.1:9125/rem?token={host.token}"


@pytest.fixture
def clock(monkeypatch):
    """The reader's own clock, moved by the test: [seconds since the epoch]."""
    now = [1_794_000_000.0]
    monkeypatch.setattr(reader, "_now", lambda: now[0], raising=False)
    return now


@pytest.fixture
def cache(tmp_path, monkeypatch, clock):
    """The reader's saved pages land in this test's own temporary folder."""
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path / "tmp"))
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    spawned = []
    monkeypatch.setattr(reader, "_spawn_refresh", lambda root, builds: spawned.append(root) or True, raising=False)
    return spawned


def test_live_reader_serves_the_last_page_while_a_newer_one_builds(host, cache, clock):
    from connectonion.rem.files import Notebook
    cookie = f"co_rem={host.token}"
    get = lambda: call(host.routes, "GET", "/rem", cookie=cookie)[2]
    first = get()
    assert "Alice Chen" in first
    version = call(host.routes, "GET", "/rem/version", cookie=cookie)
    assert version[0] == 200 and json.loads(version[2])["as_of"] in first
    clock[0] += reader.REBUILD_INTERVAL
    Notebook(host.root).write("people/bruno-vale.md", "# Bruno Vale\n")
    cache.clear()
    assert get() == reader._updating(first) and cache == [host.root]   # instantly the last page, a rebuild behind it
    reader.refresh(host.root)
    Notebook(host.root).write("people/bruno-vale.md", "# Bruno Vale, again\n")
    cache.clear()
    assert get() != first and cache == []            # rebuilt a moment ago: the next waits
    reader.refresh(host.root)
    fresh = get()
    assert "Bruno Vale" in fresh
    # The open page learns a newer render has landed from this tiny, owner-only answer.
    assert json.loads(call(host.routes, "GET", "/rem/version", cookie=cookie)[2])["as_of"] in fresh
    assert call(host.routes, "GET", "/rem/version")[0] == 401


@pytest.mark.parametrize("failure", [None, live_host.STARTING])
def test_a_dead_saved_host_does_not_hold_back_the_saved_page(host, cache, monkeypatch, failure):
    identity = host.routes["identity_dir"]
    monkeypatch.setattr("connectonion.project.selected_identity_dir", lambda: identity)
    reader.open_snapshot(host.root, launch=False)                  # a page was saved before
    live_host.write_json(identity / "rem-live-host.json", {
        "address": "owner", "pid": 2 ** 22 + 7, "port": 9125, "command": "-m connectonion.cli.main ai"})
    starts = []
    url = "http://127.0.0.1:9126/rem?token=owner-token"

    def ensure_local(address):
        starts.append(address)
        return (None, failure) if failure else (url, None)
    monkeypatch.setattr(live_host, "ensure_local", ensure_local)
    result = reader.local_or_snapshot(host.root, "owner", launch=False)
    assert starts == ["owner"], "try the CLI-served reader even when an old snapshot exists"
    if failure:
        assert result["link"].startswith("file://") and result["live"] == live_host.STARTING
        assert "Alice Chen" in Path(result["page"]).read_text(encoding="utf-8")
    else:
        assert result["link"] == url and "live" not in result


def test_a_second_live_request_on_a_large_notebook_lists_no_directory(host, cache, monkeypatch):
    import glob
    import os
    import time
    for folder in range(200):
        directory = host.root / ".state" / "mail" / f"{folder:03}"
        directory.mkdir(parents=True)
        for item in range(100):
            (directory / f"{item}.json").write_text("{}")
    get = lambda: call(host.routes, "GET", "/rem", cookie=f"co_rem={host.token}")
    get()
    reader.refresh(host.root)                      # the details it left to the background
    first = get()[2]

    def listed(*args, **kwargs):
        raise AssertionError("an unchanged notebook was listed again")
    for name in ("walk", "scandir", "listdir"):
        monkeypatch.setattr(os, name, listed)
    if hasattr(glob, "_StringGlobber"):  # 3.13+: pathlib's rglob bound os.scandir at import;
        monkeypatch.setattr(glob._StringGlobber, "scandir", staticmethod(listed))  # earlier calls os.scandir
    cache.clear()
    started = time.monotonic()
    status, _, second = get()
    assert time.monotonic() - started < 1.0
    assert status == 200 and second == first and cache == []


def test_rebuilds_wait_out_the_interval_unless_the_owner_acted_in_the_reader(host, cache, clock):
    """A night run keeps writing and a rebuild costs ~100 s of CPU on a real notebook."""
    from connectonion.rem.files import Notebook
    cookie = f"co_rem={host.token}"
    get = lambda: call(host.routes, "GET", "/rem", cookie=cookie)[2]
    get()
    reader.refresh(host.root)
    cache.clear()
    for minute in range(1, reader.REBUILD_INTERVAL // 60):          # the night run, writing
        clock[0] += 60
        Notebook(host.root).write("people/nora-pike.md", f"# Nora Pike\n\nPass {minute}.\n")
        get()
        assert call(host.routes, "GET", "/rem/version", cookie=cookie)[0] == 200
    assert cache == []                                              # nothing rebuilt yet
    clock[0] += 61
    get()
    assert cache == [host.root]                                     # the interval is over
    reader.refresh(host.root)
    cache.clear()
    clock[0] += 60
    payload = json.dumps({"key": "people/alice-chen.md\nA promise", "state": "done"}).encode()
    assert call(host.routes, "POST", "/rem/thread", cookie=cookie, body=payload)[0] == 200
    assert cache == [host.root]                                     # the owner's own action: now



@pytest.mark.parametrize("until, status", [("2026-11-20T00:00:00.000Z", 200), (None, 200), ("next week", 400), (20261120, 400), ("2026-11-20" + "0" * 40, 400)])
def test_a_put_off_carries_one_moment_or_none(host, until, status):
    """#3072: Not now says when it comes back; the Host takes an ISO moment for it and nothing else."""
    from connectonion.rem.files import Notebook
    Notebook(host.root).write("people/alice-chen.md", "# Alice Chen\n\n## Open threads\n- A promise\n")
    payload = {"key": "people/alice-chen.md\nA promise", "state": "skipped", "until": until}
    code, _, text = call(host.routes, "POST", "/rem/thread", cookie=f"co_rem={host.token}", body=json.dumps(payload).encode())
    assert code == status, text
    if until and status == 200:
        assert json.loads(text)["until"] == "2026-11-20T00:00:00+00:00"


def _review(root, kind="link"):
    from connectonion.rem import reviews
    (root / "people" / "noor-alvi.md").write_text("# Noor Alvi\n")
    subjects = ["people/alice-chen.md", "people/noor-alvi.md"] if kind == "link" else ["people/alice-chen.md"]
    return reviews.propose(root, kind, subjects, "Is Alice Chen the same person as Noor Alvi?", "Same phone in two signatures.")


def test_a_review_is_decided_from_the_page_by_the_owner_only(host, cache, clock):
    """问题与关联 decides in place: no terminal, no copied command (D-60)."""
    from connectonion.rem import reviews
    row = _review(host.root)
    body = json.dumps({"id": row["id"], "verdict": "yes", "response": "Same phone."}).encode()
    assert call(host.routes, "POST", "/rem/review", body=body)[0] == 401
    assert reviews.listing(host.root)[0]["status"] == "pending"
    call(host.routes, "GET", "/rem", cookie=f"co_rem={host.token}")
    reader.refresh(host.root)
    cache.clear()
    status, _, text = call(host.routes, "POST", "/rem/review", cookie=f"co_rem={host.token}", body=body)
    assert status == 200
    decided = json.loads(text)
    assert decided["id"] == row["id"] and decided["status"] == "accepted" and decided["author"] == "owner"
    saved = reviews.listing(host.root)[0]
    assert saved["status"] == "accepted" and saved["response"] == "Same phone." and saved["author"] == "owner"
    assert cache == [host.root]                                     # the page rebuilds now


def test_a_question_is_answered_with_the_owners_words(host):
    from connectonion.rem import reviews
    row = _review(host.root, kind="question")
    body = json.dumps({"id": row["id"], "verdict": "answer", "response": "Yes, she changed her name."}).encode()
    status, _, text = call(host.routes, "POST", "/rem/review", cookie=f"co_rem={host.token}", body=body)
    assert status == 200 and json.loads(text)["status"] == "answered"
    assert reviews.listing(host.root)[0]["response"] == "Yes, she changed her name."


@pytest.mark.parametrize("bad", [{"verdict": "yes"}, {"id": "", "verdict": "yes"}, {"id": 7, "verdict": "no"},
                                 {"id": "ID", "verdict": "maybe"}, {"id": "ID", "verdict": "unsure"},
                                 {"id": "ID", "verdict": None}, {"id": "ID"},
                                 {"id": "ID", "verdict": "yes", "response": ["Same phone."]}])
def test_a_review_without_an_id_or_with_a_verdict_decide_refuses_is_a_400(host, bad):
    from connectonion.rem import reviews
    row = _review(host.root)
    body = json.dumps({key: row["id"] if value == "ID" else value for key, value in bad.items()}).encode()
    status, _, text = call(host.routes, "POST", "/rem/review", cookie=f"co_rem={host.token}", body=body)
    assert status == 400 and json.loads(text)["error"]
    assert reviews.listing(host.root)[0]["status"] == "pending"


def test_an_unknown_review_is_a_404_not_already_decided(host):
    _review(host.root)
    body = json.dumps({"id": "f" * 32, "verdict": "yes"}).encode()
    status, _, text = call(host.routes, "POST", "/rem/review", cookie=f"co_rem={host.token}", body=body)
    assert status == 404 and "already been decided" not in json.loads(text)["error"]


def test_a_long_answer_is_recorded_whole(host):
    from connectonion.rem import reviews
    row = _review(host.root, kind="question")
    answer = "她在两个团队都做过产品负责人。" * 120                     # ~5 KB of UTF-8, past the 4 KB action limit
    body = json.dumps({"id": row["id"], "verdict": "answer", "response": answer}, ensure_ascii=False).encode()
    assert call(host.routes, "POST", "/rem/review", cookie=f"co_rem={host.token}", body=body)[0] == 200
    assert reviews.listing(host.root)[0]["response"] == answer


def test_a_review_already_decided_says_so_instead_of_deciding_twice(host):
    row = _review(host.root)
    cookie = f"co_rem={host.token}"
    body = json.dumps({"id": row["id"], "verdict": "no"}).encode()
    assert call(host.routes, "POST", "/rem/review", cookie=cookie, body=body)[0] == 200
    status, _, text = call(host.routes, "POST", "/rem/review", cookie=cookie,
                           body=json.dumps({"id": row["id"], "verdict": "yes"}).encode())
    assert status == 409 and "already been decided" in json.loads(text)["error"]


def test_a_status_read_is_not_an_owner_change(host, cache, clock):
    from connectonion.rem import tasks
    receipt = tasks.reserve(host.root, {'key': 'people/fern.md\nReview the pilot.',
        'keys': ['people/fern.md\nReview the pilot.'], 'record': 'people/fern.md',
        'title': 'Fern Vale', 'text': 'Review the pilot.', 'task': {'prompt': 'Review it.'}})
    call(host.routes, "GET", "/rem", cookie=f"co_rem={host.token}")
    reader.refresh(host.root)
    cache.clear()
    body = json.dumps({'id': receipt['id']}).encode()
    assert call(host.routes, 'POST', '/rem/task', cookie=f'co_rem={host.token}', body=body)[0] == 200
    assert cache == []


def test_version_names_a_failed_rebuild(host, cache, clock):
    cookie = f"co_rem={host.token}"
    call(host.routes, "GET", "/rem", cookie=cookie)
    assert json.loads(call(host.routes, "GET", "/rem/version", cookie=cookie)[2]).get("failed") is None
    reader._keep_failure(host.root)
    failed = json.loads(call(host.routes, "GET", "/rem/version", cookie=cookie)[2])["failed"]
    assert failed["log"].endswith("build.log") and failed["at"]


def test_a_host_that_died_soon_after_open_started_it_names_its_log(host, cache, monkeypatch):
    identity = host.routes["identity_dir"]
    monkeypatch.setattr("connectonion.project.selected_identity_dir", lambda: identity)
    reader.open_snapshot(host.root, launch=False)
    live_host.write_json(identity / "rem-live-host.json", {                 # a Host ran here before
        "address": "owner", "pid": 2 ** 22 + 7, "port": 9125, "command": "-m connectonion.cli.main ai"})
    monkeypatch.setattr(live_host, "local_reader", lambda address: None)
    monkeypatch.setattr(reader, "host_online", lambda *a, **k: False)
    monkeypatch.setattr(live_host, "_launch", lambda *a, **k: SimpleNamespace(
        pid=2 ** 22 + 9, poll=lambda: 1,
        args=["python", "-m", "connectonion.cli.main", "ai", "--port", "9127"]))
    result = reader.local_or_snapshot(host.root, "owner", launch=False)
    assert result["link"].startswith("file://")
    assert "rem-live-host.log" in result["live"] and "exited during startup" in result["live"]



def test_the_hosts_minute_tick_only_rebuilds_a_quiet_page_at_its_age_limit(host, cache, clock, monkeypatch):
    """approvals.release takes the lock each minute and rewrites its owner file."""
    from connectonion.rem import approvals
    cookie = f"co_rem={host.token}"
    renders, original = [], reader.snapshot
    monkeypatch.setattr(reader, "snapshot", lambda root, **o: renders.append(1) or original(root, **o))
    monkeypatch.setattr(reader, "_spawn_refresh", lambda root, builds: reader.refresh(root, builds) or True)
    approvals.release(host.root)                             # the first time moves the pages into notebook.db
    call(host.routes, "GET", "/rem", cookie=cookie)
    reader.refresh(host.root)
    clock[0] += reader.REBUILD_INTERVAL + 1
    call(host.routes, "GET", "/rem/version", cookie=cookie)   # the first walk records the tree
    renders.clear()
    for minute in range(11, 60):                             # the rest of the hour since the build
        clock[0] += 60
        approvals.release(host.root)                         # the Host's minute clock
        call(host.routes, "GET", "/rem/version", cookie=cookie)
        if minute < 30:
            assert renders == []
    assert len(renders) == 1


def test_the_hand_to_claude_button_reaches_dispatch_with_claude(host, monkeypatch):
    """The real button builds the request; the real Host route and tasks.dispatch take it."""
    from connectonion.rem import night, tasks
    from connectonion.rem.config import read_config
    from connectonion.rem.files import Notebook, read_json
    from tests.unit.test_rem_reader import HAND, TEMPLATE, _run_reader_js
    book = Notebook(host.root)
    book.stub_project('projects/pilot.md', 'Mara pilot', [])
    book.write('projects/pilot.md', book.read('projects/pilot.md').replace(
        '## Open threads\n', '## Open threads\n- You owe Mara a pilot review.\n'))
    night.prepare(host.root, read_config(host.root))
    row = night.listing(host.root)[0]
    page = TEMPLATE.read_text()
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0)
                          for name in HAND) + '\nfunction hostLost() {}\nfunction hostFound() {}'  # #3139's bar, not under test
    sent = _run_reader_js('const AGENT_NAMES = { codex: "Codex", claude: "Claude" }, ACTIVE_TASK = ["queued", "starting", "running"], OPEN_TALKS = new Map(), HAND_FAILED = new Map(), PENDING_HANDOFFS = new Map();\n' + functions + r'''
      const el = (tag, attrs = {}, children = []) => ({tag, ...attrs, children: children.filter(Boolean),
        append(...items) { this.children.push(...items); }, replaceChildren(...items) { this.children = items; }});
      const doneKey = entry => entry.key, location = {protocol: 'http:'}, setTimeout = () => {}, requests = [];
      const REM = {live: true, today_queue: [''' + json.dumps({'key': row['keys'][0], 'keys': row['keys']}) + r''']};
      globalThis.fetch = async (url, options) => { requests.push({url, ...options});
        return {ok: true, status: 200, json: async () => ({result: 'starting', agent: 'claude'})}; };
      const line = handOff({key: REM.today_queue[0].key}).children[0];
      line.children.find(child => child['data-agent'] === 'claude').onclick().then(() =>
        console.log(JSON.stringify({request: requests[0], shown: line.children.map(child => child.text).filter(text => text && text !== '·')})));
    ''')
    assert sent['request']['url'] == '/rem/task' and sent['shown'] == ['Claude is working · 0:00', 'Stop', 'Take back from Claude']  # elapsed clock (#3147)
    started = []
    monkeypatch.setattr(tasks, 'start', lambda root, task_id, agent=None: started.append(agent) or
                        {'id': task_id, 'agent': agent, 'result': 'starting'})
    status, _, text = call(host.routes, 'POST', '/rem/task', cookie=f'co_rem={host.token}',
                           body=sent['request']['body'].encode())
    assert status == 200 and json.loads(text)['agent'] == 'claude' and started == ['claude']
    receipt = read_json(tasks.directory(host.root, json.loads(text)['id']) / 'receipt.json', {})
    assert receipt['agent'] == 'claude' and receipt['result'] == 'queued'


def test_a_host_this_open_just_started_is_called_starting_not_someone_elses(tmp_path, monkeypatch):
    """Seen on a real laptop: the relay saw the new Host before its port answered, and
    the open blamed "a co ai not on a port co rem knows" for REM's own Host."""
    monkeypatch.setattr("connectonion.project.selected_identity_dir", lambda: tmp_path)

    def online(address, **k):  # starts ours, then the relay sees it
        live_host.write_json(tmp_path / "rem-live-host.json",
                             {"address": address, "pid": 4242, "port": 9128, "command": "-m connectonion.cli.main ai"})
    monkeypatch.setattr(live_host, "ensure_online", online)
    monkeypatch.setattr(live_host, "answers", lambda port, address: False)   # its port is not up yet
    monkeypatch.setattr(live_host, "_alive", lambda saved: saved.get("pid") == 4242)
    monkeypatch.setattr(live_host, "LOCAL_WAIT", 0.05, raising=False)
    url, failure = live_host.ensure_local("owner")
    assert url is None and failure == live_host.STARTING
    assert "port co rem knows" not in failure and "`" not in failure and "co rem open" not in failure
    prepare(tmp_path / "rem")
    monkeypatch.setattr(live_host, "ensure_local", lambda address, **k: (None, live_host.STARTING))
    note = reader.local_or_snapshot(tmp_path / "rem", "owner", launch=False)["live"]
    assert note == live_host.STARTING                               # said plainly, not as "unavailable"


def test_ask_codex_to_look_starts_a_private_project_investigation_through_the_task_route(host, monkeypatch):
    """让 Codex 查 (#2909): the private project's page is the key of the same /rem/task run; nothing else is."""
    from connectonion.rem import tasks
    from connectonion.rem.files import Notebook
    book = Notebook(host.root)
    book.stub_project('projects/private-notes-ab12.md', 'Private notes', [])
    book.stub_project('projects/harbour-ab12.md', 'Harbour Studio', [])
    started = []
    monkeypatch.setattr(tasks, 'start', lambda root, task_id, agent=None: started.append(agent) or
                        {'id': task_id, 'agent': agent, 'result': 'starting'})
    body = json.dumps({'action': 'run', 'key': 'projects/private-notes-ab12.md', 'agent': 'codex'}).encode()
    assert call(host.routes, 'POST', '/rem/task', body=body)[0] == 401
    status, _, text = call(host.routes, 'POST', '/rem/task', cookie=f'co_rem={host.token}', body=body)
    assert status == 200 and started == ['codex']
    receipt = tasks.receipt_for(host.root, 'projects/private-notes-ab12.md')
    assert receipt['record'] == 'projects/private-notes-ab12.md' and receipt['by'] == 'owner'
    assert 'projects/private-notes-ab12.md' in receipt['prompt'] and 'Private notes' in receipt['text']
    # Only a private project page this notebook holds: anything else is the same plain 400.
    for key in ('projects/harbour-ab12.md', 'projects/private-gone-ab12.md', 'people/alice-chen.md', '../projects/private-notes-ab12.md'):
        raw = json.dumps({'action': 'run', 'key': key, 'agent': 'claude'}).encode()
        status, _, text = call(host.routes, 'POST', '/rem/task', cookie=f'co_rem={host.token}', body=raw)
        assert status == 400 and json.loads(text)['error'], key
    assert started == ['codex']


def test_a_private_projects_investigation_rides_on_its_page_in_the_live_reader(host, monkeypatch):
    from connectonion.rem import tasks
    from connectonion.rem.files import Notebook
    monkeypatch.setattr('connectonion.rem.service.mail_available', lambda kind: False)
    Notebook(host.root).stub_project('projects/private-notes-ab12.md', 'Private notes', [])
    receipt = tasks.reserve(host.root, tasks.investigation(host.root, 'projects/private-notes-ab12.md'))
    live = {r['path']: r for r in reader.snapshot(host.root, local=True)['records']}
    shared = {r['path']: r for r in reader.snapshot(host.root)['records']}
    assert live['projects/private-notes-ab12.md']['task']['id'] == receipt['id']
    assert 'task' not in shared['projects/private-notes-ab12.md']


def test_details_stay_json_while_a_newer_render_builds(host, cache, clock):
    """The "Updating…" banner is HTML: put after the details JSON it broke every
    deferred page (Org, Projects, All records) with "Unexpected non-whitespace
    character after JSON" (1.9.6rc2)."""
    from connectonion.rem.files import Notebook
    cookie = f"co_rem={host.token}"
    call(host.routes, "GET", "/rem", cookie=cookie)
    reader.refresh(host.root)
    Notebook(host.root).write("people/bruno-vale.md", "# Bruno Vale\n")   # the key moves; a build runs
    clock[0] += reader.REBUILD_INTERVAL + 1                             # and one is due
    status, head, body = call(host.routes, "GET", "/rem/data.json", cookie=cookie)
    assert status == 200 and head["content-type"].startswith("application/json")
    assert json.loads(body)["records"]                                  # parses, banner or not
    assert 'id="rem-updating"' in call(host.routes, "GET", "/rem", cookie=cookie)[2]


def test_a_host_older_than_the_installed_package_does_not_say_updating_for_ever(host, cache, monkeypatch):
    """The reader's Host was started under 1.9.5 and the package was upgraded
    under it. Its page key carried the version in its memory; the build (a new
    Python) saved pages under the installed one. The two never met, so every
    page said "Updating…" and every request started a build with nothing to do."""
    import connectonion
    cookie = f"co_rem={host.token}"
    call(host.routes, "GET", "/rem", cookie=cookie)
    reader.refresh(host.root)                                    # what the detached build saves
    monkeypatch.setattr(connectonion, "__version__", "0.0.1")    # this process is the old Host
    cache.clear()
    for _ in range(2):
        assert 'id="rem-updating"' not in call(host.routes, "GET", "/rem", cookie=cookie)[2]
    assert cache == []


@pytest.fixture
def old_host_here(host, monkeypatch):
    """The Host co rem started before an upgrade, recorded in this identity folder:
    a stub answering /info as 0.0.1, with the reader's Host command."""
    monkeypatch.setattr("connectonion.project.selected_identity_dir", lambda: host.routes["identity_dir"])
    stub = Path(__file__).resolve().parents[1] / "rem_host_stub.py"
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    args = [sys.executable, str(stub), "owner", "0.0.1", "ai", "--port", str(port), "--no-listen", "--no-launch"]
    process = subprocess.Popen(args, stdin=subprocess.DEVNULL)
    deadline = time.monotonic() + 20
    while not live_host._info(port):
        assert process.poll() is None and time.monotonic() < deadline, "the stub Host did not answer"
    live_host.write_json(host.routes["identity_dir"] / "rem-live-host.json", {
        "address": "owner", "install": live_host._install(), "pid": process.pid, "port": port, "command": " ".join(args[1:])})
    yield process, port
    process.kill()
    process.wait()


def test_the_page_build_replaces_the_old_host_once_its_pages_are_saved(host, cache, old_host_here, monkeypatch):
    from tests.rem_host_stub import serving
    process, port = old_host_here
    started = []

    def spawn(directory, port_wanted=None):   # the installed version comes up on the port asked for
        started.append(bool(reader.saved(host.root, "live")))
        running.enter_context(serving("owner", connectonion.__version__, port=port_wanted))
        return SimpleNamespace(pid=4242, poll=lambda: None, args=["python", "-m", "connectonion.cli.main",
                                                                  "ai", "--port", str(port_wanted)])
    monkeypatch.setattr(live_host, "_spawn", spawn)
    with ExitStack() as running:
        reader.main([str(host.root), "live"])
        assert live_host.answers(port, "owner")             # the tab's address, now the installed version
    assert process.wait(timeout=10) is not None and started == [True]


def test_a_host_that_cannot_be_replaced_does_not_fail_the_saved_build(host, cache, old_host_here, monkeypatch, capsys):
    def refuse(saved):
        raise OSError("the co ai started before the upgrade (pid 7) did not stop")
    monkeypatch.setattr(live_host, "_retire", refuse)
    reader.main([str(host.root), "live"])                  # returns: the build itself succeeded
    assert reader.saved(host.root, "live") and reader.failure(host.root) is None
    assert capsys.readouterr().out.strip().splitlines()[-1] == (
        "The pages are saved; the server from before the upgrade was not replaced: "
        "the co ai started before the upgrade (pid 7) did not stop")


def test_a_half_written_upgrade_under_the_build_is_one_line_not_a_failed_build(host, cache, monkeypatch, capsys):
    def half_written():
        raise SyntaxError("unexpected EOF while parsing (_version.py, line 11)")
    monkeypatch.setattr(live_host, "renew_idle", half_written)
    reader.main([str(host.root), "live"])
    assert reader.saved(host.root, "live") and reader.failure(host.root) is None
    assert "was not replaced" in capsys.readouterr().out.strip().splitlines()[-1]


def test_manual_builder_rebuilds_incompatible_index_before_render(host, cache, monkeypatch):
    import sqlite3
    from connectonion.rem import store
    from connectonion.rem.files import maintenance_lock

    root = host.root
    with maintenance_lock(root):
        store.refresh(root)
    with sqlite3.connect(store.db_path(root)) as db:
        db.execute("update meta set value = 'old' where key = 'schema_version'")
    rendered = []
    original_refresh = store.refresh

    def rebuild_locked(root):
        from connectonion.rem.files import RemError
        with pytest.raises(RemError, match="busy"):
            with maintenance_lock(root):
                pass
        return original_refresh(root)

    monkeypatch.setattr(store, "refresh", rebuild_locked)

    def render(root, build, as_of):
        assert store.query_records(root)["total"] >= 1
        rendered.append(build)
        return ({"live.html" if build == "live" else "data.json": build}, as_of, 0)

    monkeypatch.setattr(reader, "_render", render)
    assert reader.refresh(root, ("live", "full"))
    assert rendered == ["live", "full"]
    assert reader.cached_page(root, "live.html")[0] == "live"


def test_manual_builder_keeps_saved_cache_when_index_preparation_fails(host, cache, monkeypatch):
    import sqlite3
    from connectonion.rem import store
    from connectonion.rem.files import maintenance_lock

    root = host.root
    monkeypatch.setattr(reader, "_render", lambda root, build, as_of: ({"live.html": "old page"}, as_of, 0))
    assert reader.refresh(root, ("live",))
    with maintenance_lock(root):
        store.refresh(root)
    with sqlite3.connect(store.db_path(root)) as db:
        db.execute("update meta set value = 'old' where key = 'schema_version'")
    monkeypatch.setattr(store, "refresh", Mock(side_effect=ValueError("preparation failed")))
    with pytest.raises(ValueError, match="preparation failed"):
        reader.refresh(root, ("live",))
    assert reader._read_page(root, "live.html") == "old page"


@pytest.mark.parametrize("sqlite", [False, True])
def test_today_answers_the_displayed_local_task_once(host, monkeypatch, sqlite):
    from connectonion.rem import task_db, task_questions, task_records

    if sqlite:
        task_db.migrate(host.root, write=True)
    task = task_records.create(host.root, "Private decision")
    task_records.ask(host.root, task["id"], "night", "Should this stay on the list?",
                     options=("Keep", "Dismiss"), from_=task_questions.LOCAL)
    native = task_records.create(host.root, "Native worker")
    task_records.ask(host.root, native["id"], "night", "Continue?", options=("Yes",), from_="host/s-1")

    card, = reader.snapshot(host.root, local=True, today=True)["task_questions"]
    assert reader.snapshot(host.root)["task_questions"] == []
    assert reader.snapshot(host.root, local=True, public_only=True)["task_questions"] == []
    assert card["task"] == task["id"]
    monkeypatch.setattr(reader, "owner_changed", Mock())
    request = {"task": card["task"], "revision": card["revision"], "option": "Keep"}

    def answer(**replace):
        return call(host.routes, "POST", "/rem/task-answer", cookie=f"co_rem={host.token}",
                    body=json.dumps({**request, **replace}).encode())

    assert call(host.routes, "POST", "/rem/task-answer", body=json.dumps(request).encode())[0] == 401
    assert answer(revision="stale")[0] == 409
    assert answer(option="Another option")[0] == 409
    assert answer(task=native["id"])[0] == 409
    assert answer()[0] == 200
    assert answer(option="Dismiss")[0] == 409
    saved = task_records.read(host.root, task["id"])
    assert saved["status"] == "done" and saved["asking"] is None
    assert [dict(event["keys"])["value"] for event in saved["history"] if event["verb"] == "answer"] == ["Keep"]
    assert task_questions.pending(host.root) == []


def test_old_first_paint_dates_the_saved_build_and_remote_snapshot(host, cache, clock):
    from datetime import datetime, timezone
    stamp = datetime.fromtimestamp(clock[0] - 1801, timezone.utc).isoformat()
    version = reader.reader_version(host.root)
    reader._publish(host.root, {"live": reader._render(host.root, "live", stamp)}, version)
    page, building = reader.cached_page(host.root, "live.html")
    assert building and 'id="rem-build-time"' in page.partition('<div class="app">')[0]
    assert stamp in page.partition('<div class="app">')[0]
    remote = reader._render(host.root, "remote", stamp)[0][reader.REMOTE_PAGE]
    assert 'id="rem-build-time"' in remote.partition('<div class="app">')[0]


def test_stale_file_fallback_polls_for_its_live_replacement(host, cache, clock):
    from datetime import datetime, timezone
    stamp = datetime.fromtimestamp(clock[0] - 1900, timezone.utc).isoformat()
    page = f'<body><script>const REM = {{"as_of": "{stamp}", "live": false}}</script></body>'
    reader._publish(host.root, {"file": ({"file.html": page}, stamp, 0)}, reader.reader_version(host.root))
    page, building = reader.cached_page(host.root, "live.html")
    assert building and '/rem/version' in page and 'location.reload()' in page


def test_midnight_first_paint_uses_notebook_timezone(host, cache, clock, monkeypatch):
    from datetime import datetime
    from connectonion.rem import service
    from connectonion.rem.config import set_config
    set_config(host.root, ['schedule.timezone', 'Australia/Sydney'])
    # Two minutes apart, the same UTC day and different local days.
    stamp = '2026-12-10T12:59:00+00:00'
    clock[0] = datetime.fromisoformat(stamp).timestamp()
    monkeypatch.setattr(service, 'now', lambda: datetime.fromtimestamp(clock[0], datetime.fromisoformat(stamp).tzinfo))
    reader._publish(host.root, {'live': reader._render(host.root, 'live', stamp)}, reader.reader_version(host.root))
    clock[0] += 120
    page, rebuilding = reader.cached_page(host.root, 'live.html')
    assert rebuilding and '2026-12-10 23:59' in page.partition('<div class="app">')[0]


def test_first_paint_dates_the_html_when_manifest_has_advanced(host, cache, clock, monkeypatch):
    from datetime import datetime, timezone
    old = datetime.fromtimestamp(clock[0] - 3600, timezone.utc).isoformat()
    fresh = datetime.fromtimestamp(clock[0], timezone.utc).isoformat()
    reader._publish(host.root, {'live': reader._render(host.root, 'live', old)}, reader.reader_version(host.root))
    old_manifest = reader._manifest(host.root)
    reader._publish(host.root, {'live': reader._render(host.root, 'live', fresh)}, reader.reader_version(host.root))
    new_manifest = reader._manifest(host.root)
    manifests = iter([old_manifest])
    monkeypatch.setattr(reader, '_manifest', lambda root: next(manifests, new_manifest))
    page, _ = reader.cached_page(host.root, 'live.html')
    assert 'id="rem-build-time"' in page.partition('<div class="app">')[0]


def test_bot_handoff_retries_busy_session_and_removes_reader_messaging(host, monkeypatch):
    from connectonion.rem import bots, tasks, task_records
    from connectonion.rem.files import Notebook
    bots.provision(host.root)
    bots.configure(host.root, "bots/correspondence", "claude-code", "", "")
    key = "people/fern.md\nReply to Fern"
    work = dict(key=key, keys=[key], record="people/fern.md", title="Fern", text="Reply to Fern")
    monkeypatch.setattr(tasks, "unfinished", lambda root, k: work)
    monkeypatch.setattr(tasks, "start", lambda root, id, agent=None: tasks.status(root, id))
    monkeypatch.setattr(reader, "owner_changed", Mock())
    bot = "bots/correspondence"
    def post(path, **body):
        status, _, data = call(host.routes, "POST", path, cookie=f"co_rem={host.token}",
                               body=json.dumps(dict(bot=bot, **body)).encode())
        assert status == 200, data
        return json.loads(data)
    calls = []
    def submit(session_id, prompt, *, local):
        assert local
        calls.append((session_id, prompt))
        return len(calls) > 1
    host.routes["bot_turn"] = submit
    receipt = post("/rem/task", action="run", key=key)
    assert (receipt["bot"], receipt["agent"]) == (bot, "claude")
    task, = task_records.listing(host.root)
    assert task["bot"] == bot
    assert receipt["result"] == "queued"
    assert dict(task["history"][-1]["keys"])["session"] == "bot-correspondence"
    active = SimpleNamespace(status="running")
    host.routes["bot_registry"] = {"bot-correspondence": active}
    tick = rem_http.approval_tick(host.root, None, None, 60, routes=host.routes)
    asyncio.run(tick(tasks.now()))
    assert len(calls) == 1
    active.status = "connected"
    asyncio.run(tick(tasks.now()))
    asyncio.run(tick(tasks.now()))
    assert len(calls) == 2 and calls[1] == calls[0]
    assert calls[0][0] == "bot-correspondence" and task["id"] in calls[0][1]
    for action in ("message", "conversation"):
        status, _, _ = call(host.routes, "POST", "/rem/bots", cookie=f"co_rem={host.token}",
                            body=json.dumps({"action": action, "bot": bot}).encode())
        assert status == 400
    assert not list(host.root.rglob("messages.jsonl"))


def test_live_build_time_uses_published_generation(host, cache, clock):
    from datetime import datetime, timezone
    stamp = datetime.fromtimestamp(clock[0] - 3600, timezone.utc).isoformat()
    html = '<body>const REM = {"as_of":"2099-01-01T00:00:00Z"}</body>'
    reader._publish(host.root, {'live': ({'live.html': html}, stamp, 1)}, reader.reader_version(host.root))
    page, _ = reader.cached_page(host.root, 'live.html')
    assert stamp in page


def test_template_change_cannot_serve_previous_generation(host, cache, monkeypatch):
    from connectonion.rem import reader_template
    version = reader.reader_version(host.root)
    reader._publish(host.root, {"live": ({"live.html": "old template"}, "2026-12-01T00:00:00Z", 0)}, version)
    monkeypatch.setattr(reader_template, "SCRIPT_PARTS", reader_template.SCRIPT_PARTS[::-1])
    assert reader.reader_version(host.root) != version
    fresh, _ = reader.cached_page(host.root, "live.html")
    assert "old template" not in fresh and "const REM =" in fresh
    assert reader.saved(host.root, "live")["template"] != version[3]


def test_outgoing_host_cannot_publish(host, cache, monkeypatch):
    import connectonion
    version = reader.reader_version(host.root)
    monkeypatch.setattr(connectonion, "__version__", "older")
    with pytest.raises(RuntimeError, match="release"):
        reader._publish(host.root, {"live": ({"live.html": "mixed"}, "", 0)}, version)
    assert reader.page_path(host.root, "live.html") is None


def test_missing_generation_does_not_expose_unverified_file_link(host, cache):
    reader._publish(host.root, {"file": ({"file.html": "current"}, "", 0)}, reader.reader_version(host.root))
    stable = reader.page_path(host.root, "file.html")
    stable.write_text("previous release")
    (stable.parent / reader._manifest(host.root)["files"]["file.html"]).unlink()
    assert reader.page_path(host.root, "file.html") is None


def test_a_bot_page_reads_and_writes_its_session(host, tmp_path, monkeypatch):
    """#3726 D8 (owner, 2026-12-12): the Bot lives inside REM and its page is its session — the owner's words and the
    Bot's replies, sent and read on the owner's own Host; no OO Chat window, no system prompt on the page."""
    from connectonion.network.host.session import SessionStorage
    from connectonion.network.host.session.storage import Session
    monkeypatch.setattr(reader, "owner_changed", Mock())
    storage = SessionStorage(tmp_path / "sessions.jsonl")
    storage.save(Session(session_id="bot-correspondence", status="done", prompt="", metadata={"title": "往来管家"},
                         session={"messages": [{"role": "system", "content": "# Agent"},
                                               {"role": "user", "content": "你好，你是谁？"},
                                               {"role": "user", "content": "<system-reminder>Mode</system-reminder>", "internal": True},
                                               {"role": "assistant", "content": "我是你的往来管家。"}],
                                  "trace": [{"type": "provider_invocation", "invocationId": "codex:1", "status": "running"},
                                            {"type": "provider_invocation", "invocationId": "codex:1", "status": "completed",
                                             "provider": "codex"}],
                                  "requester": {"address": "0x" + "a" * 64, "level": "admin"}}))
    sent = []
    def submit(session_id, prompt, *, local):
        sent.append((session_id, prompt, local))
        return True
    host.routes.update(bot_turn=submit, ensure_bot_owner=lambda session_id: session_id == "bot-correspondence" and "0x",
                       bot_storage=storage, bot_registry={})

    def post(**body):
        status, _, data = call(host.routes, "POST", "/rem/bots", cookie=f"co_rem={host.token}", body=json.dumps(body).encode())
        return status, json.loads(data)

    status, view = post(action="session", bot="bots/correspondence")
    assert status == 200 and not view["running"]
    assert view["messages"] == [{"role": "user", "text": "你好，你是谁？"}, {"role": "assistant", "text": "我是你的往来管家。"}]
    assert view["steps"] == [{"status": "completed", "provider": "codex"}]
    status, reply = post(action="say", bot="bots/correspondence", text="  明天下午有空吗？ ")
    assert status == 200 and reply == {"sent": True} and sent == [("bot-correspondence", "明天下午有空吗？", True)]
    tagged = []
    host.routes['bot_turn'] = lambda sid, prompt, **kw: tagged.append((sid, prompt, kw)) or True
    assert post(action="say", bot="bots/correspondence", text="@code help")[1]["sent"]
    sid, prompt, meta = tagged.pop()
    assert (sid, prompt) == ('bot-correspondence', '@code help')
    assert meta['local'] and len(meta['client_message_id']) == 32
    assert post(action="say", bot="bots/correspondence", text=" ")[0] == 400
    assert post(action="session", bot="bots/nobody")[0] == 404
    reader.owner_changed.assert_not_called()                  # a chat rebuilds no notebook page


def test_a_bots_memory_is_edited_from_its_profile(host, monkeypatch):
    """#3726 D9: memory lives in the Bot; the owner adds and drops lines from its profile."""
    from connectonion.rem import bots
    monkeypatch.setattr(reader, "owner_changed", Mock())
    bots.provision(host.root, ["research"], defaults=False)

    def post(**body):
        status, _, data = call(host.routes, "POST", "/rem/bots", cookie=f"co_rem={host.token}", body=json.dumps(body).encode())
        return status, json.loads(data)

    assert post(action="remember", bot="bots/research", text="Cite the primary source")[1]["memory"][0]["text"] == "Cite the primary source"
    assert post(action="forget", bot="bots/research", number=1) == (200, {"memory": []})
    assert post(action="forget", bot="bots/research", number="1")[0] == 409
    reader.owner_changed.assert_not_called()


def test_separate_runtime_prewarm_keeps_running_host_snapshot_and_work(host, cache, monkeypatch, tmp_path):
    root = host.root
    saved = reader._reader_install()
    version = [0, 0, *saved]

    def publish(label):
        reader._publish(root, {"full": ({"data.json": label}, "", 0)}, version)

    monkeypatch.setattr(sys, "prefix", str(tmp_path / "host"))
    publish("host")
    own = reader.page_path(root, "data.json")
    signals = [reader._cached(root, name) for name in ("owner", "bot-host.json", "file.html")]
    pending = reader._cached(root, "pending-full")
    pending.write_text("requested")
    reader._cached(root, "failed.json").write_text("{}")
    with monkeypatch.context() as cli:
        cli.setattr(sys, "prefix", str(tmp_path / "cli"))
        assert not reader.page_path(root, "data.json")
        assert not reader._cached(root, "pending-full").exists()
        assert not reader._cached(root, "failed.json").exists()
        assert signals == [reader._cached(root, name) for name in ("owner", "bot-host.json", "file.html")]
        for i in range(3):
            publish(f"cli-{i}")
        other = reader.page_path(root, "data.json")
        assert other.read_text() == "cli-2"
    assert reader.page_path(root, "data.json") == own
    assert own.read_text() == "host"
    assert pending.is_file()
    for i in range(3):
        publish(f"host-{i}")
    assert other.read_text() == "cli-2"
    assert not own.exists()


def test_bot_delivery_requires_owner_cookie_and_published_file(host):
    from connectonion.rem import bot_files, bots

    bots.provision(host.root)
    folder = host.root.parent / 'output'
    folder.mkdir()
    (folder / 'brief.txt').write_bytes(b'one')
    files = bot_files.capture(host.root, folder)
    message = {'role': 'assistant', 'content': 'Brief', 'rem_files': files}
    record = SimpleNamespace(session={'messages': [message]})
    host.routes.update(bot_storage={'bot-code': record}, bot_registry={})
    data = json.dumps(dict(action='file', bot='bots/code', id=files[0]['id'])).encode()
    args = host.routes, 'POST', '/rem/bots'
    assert call(*args, body=data)[0] == 401
    cookie = f'co_rem={host.token}'
    status, _, body = call(*args, cookie=cookie, body=data)
    assert status == 200 and json.loads(body) == {**files[0], 'data': 'b25l'}
    message['internal'] = True
    assert call(*args, cookie=cookie, body=data)[0] == 409


def test_stop_bot_requires_owner_cookie_and_live_id(host):
    from connectonion.network.host.ws_router.agent_io import BotApprovalIO

    io = BotApprovalIO(host.root, "bot-code")
    host.routes["bot_registry"] = {"bot-code": SimpleNamespace(status="running", io=io)}
    args = host.routes, "POST", "/rem/bots"
    body = json.dumps(dict(action="stop", bot="bots/code", turn_id=io.turn_id)).encode()
    assert call(*args, body=body)[0] == 401
    assert not io.take_interrupt()
    status, _, data = call(*args, body=body, cookie=f"co_rem={host.token}")
    assert status == 200 and json.loads(data)["requested"] and io.take_interrupt()
