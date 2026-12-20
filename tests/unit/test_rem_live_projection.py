"""The live To Do payload should not grow with unrelated page bodies."""
from connectonion.rem import reader, threads


def test_live_preview_tracks_queue_members_and_draft_citations():
    paths = ['people/first.md', 'orgs/' + 'a' * 48 + '.md', 'people/other.md', 'bots/code.md']
    rows = [dict(path=path, category=path.split('/')[0], title='Title',
                 text=f'# Title\n\n## Facts\n- Note {i}\n\n## Sources\n- [1] gmail:fixture{i} — subject',
                 translations={'zh': f'私有正文{i}'}) for i, path in enumerate(paths)]
    queue = [dict(record=paths[0], keys=[threads.done_key(p, 'Follow up') for p in paths[:2]])]
    data = dict(records=rows, today_queue=queue, drafts=[dict(sources=['gmail:draft'])],
                source_context={f'gmail:{s}': {'excerpt': s}
                                for s in ['fixture0', 'fixture1', 'fixture2', 'draft']},
                reviews=[{'kind': 'link', 'status': 'pending'}, {'kind': 'unused', 'status': 'done'}])
    shell = reader._live_data(data)
    assert shell['records'][0] == rows[0] and shell['records'][1] == rows[1]
    assert shell['records'][3] == rows[3]
    assert shell['records'][2]['title'] == 'Title'
    assert shell['records'][2]['text'] == '' and not shell['records'][2]['translations']
    assert set(shell['source_context']) == {'gmail:fixture0', 'gmail:fixture1', 'gmail:draft'}
    assert shell['reviews'] == data['reviews'][:1]
    assert rows[2]['text'] and rows[2]['translations']
    assert 'gmail:fixture2' in data['source_context']


def test_legacy_shell_without_queue_keeps_all_data():
    data = {'records': [{'path': 'people/a.md', 'text': 'legacy'}]}
    assert reader._live_data(data) == data


def test_only_packaged_assets_can_be_cached(tmp_path):
    import re
    from test_rem_live_reader import call
    from connectonion.rem.config import prepare
    from connectonion.rem.live_host import reader_token

    root = tmp_path / 'rem'
    prepare(root)
    (root / 'people' / 'iris.md').write_text('# PrivateFixtureName\n\n## Facts\nOwner notes.\n')
    routes = dict(rem_root=root, identity_dir=tmp_path)
    cookie = 'co_rem=' + reader_token(tmp_path)
    status, headers, document = call(routes, 'GET', '/rem', cookie=cookie)
    assert status == 200 and 'no-store' in headers['cache-control']
    assert 'PrivateFixtureName' not in document
    urls = set(re.findall(r'"/rem/ui/[^"]+"', document))
    assert len(urls) == 3
    assert "/rem/start.json" in document
    for quoted in urls:
        url = quoted[1:-1]
        assert call(routes, 'GET', url)[0] == 401
        status, headers, content = call(routes, 'GET', url, cookie=cookie)
        assert status == 200 and 'immutable' in headers['cache-control']
        assert 'no-store' not in headers['cache-control']
        assert 'PrivateFixtureName' not in content
    assert call(routes, 'GET', '/rem/ui/unknown.js', cookie=cookie)[0] == 404


def test_browser_reuses_code_and_rechecks_owner_document(tmp_path):
    from collections import Counter
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread
    from urllib.parse import urlsplit

    import pytest
    from test_rem_live_reader import call
    from connectonion.rem.config import prepare
    from connectonion.rem.live_host import reader_token

    pw = pytest.importorskip('playwright.sync_api')
    root = tmp_path / 'rem'
    prepare(root)
    (root / 'people' / 'iris.md').write_text('# Iris\n\n## Open threads\n- You owe Iris a reply.\n')
    routes = dict(rem_root=root, identity_dir=tmp_path)
    cookie = 'co_rem=' + reader_token(tmp_path)
    requests = Counter()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlsplit(self.path).path
            if path not in ('/rem', '/rem/start.json', '/rem/version') and not path.startswith('/rem/ui/'):
                return self.send_error(404)
            requests[path] += 1
            status, headers, body = call(routes, 'GET', path, cookie=cookie)
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with pw.sync_playwright() as engine:
                browser = engine.chromium.launch(channel='chrome')
                page = browser.new_page()
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                for _ in range(2):
                    page.goto(f'http://127.0.0.1:{server.server_port}/rem')
                    page.locator('.todo-title').wait_for(timeout=4000)
                    assert page.evaluate('REM.records.some(r=>r.title==="Iris")')
                    page.goto('about:blank')
                assert requests['/rem'] == requests['/rem/start.json'] == 2
                assert [n for path, n in requests.items() if path.startswith('/rem/ui/')] == [1, 1, 1]
                # A transient JSON outage must leave an accessible way back in.
                for width in (390, 1280):
                    page.set_viewport_size({"width": width, "height": 720})
                    page.route('**/rem/start.json', lambda route: route.fulfill(status=503), times=1)
                    page.goto(f'http://127.0.0.1:{server.server_port}/rem')
                    retry = page.locator('#rem-start button')
                    retry.wait_for(timeout=4000)
                    box = retry.bounding_box()
                    assert 0 <= box["y"] <= 720 - box["height"] and box["height"] >= 44
                    assert page.evaluate("scrollY === 0")
                    retry.click(timeout=4000)
                    page.locator('.todo-title').wait_for(timeout=4000)
                    assert page.evaluate('REM.records.some(r=>r.title==="Iris")')
                assert not errors
                browser.close()
        finally:
            server.shutdown()
            worker.join()


def test_custom_template_is_still_self_contained(tmp_path, monkeypatch):
    from connectonion.rem.reader_assets import publication

    template = tmp_path / "custom.html"
    template.write_text("<script>const REM = " + reader.PLACEHOLDER + ";</script>")
    monkeypatch.setattr(reader, "TEMPLATE", template)
    page = publication({"title": "one </script><script>two"})
    assert set(page) == {"live.html"}
    assert "one </script>" not in page["live.html"]
    assert "two" in page["live.html"]


def test_live_bootstrap_is_private_json_and_independent_of_html(tmp_path):
    import json
    from test_rem_live_reader import call
    from connectonion.rem.config import prepare
    from connectonion.rem.live_host import reader_token

    root = tmp_path / "rem"
    prepare(root)
    (root / "people" / "iris.md").write_text("# SecretFixture\n\n## Facts\nDo not embed.\n")
    routes = dict(rem_root=root, identity_dir=tmp_path)
    cookie = "co_rem=" + reader_token(tmp_path)
    status, _, page = call(routes, "GET", "/rem", cookie=cookie)
    assert status == 200 and "SecretFixture" not in page and "/rem/start.json" in page
    assert call(routes, "GET", "/rem/start.json")[0] == 401
    status, headers, body = call(routes, "GET", "/rem/start.json", cookie=cookie)
    assert status == 200 and headers["content-type"].startswith("application/json")
    assert "no-store" in headers["cache-control"]
    data = json.loads(body)
    assert data["live"] and any(r["title"] == "SecretFixture" for r in data["records"])
    assert data["as_of"] == reader.saved(root, "live")["as_of"]


def test_stalled_boot_has_a_visible_retry_without_scroll():
    import pytest
    from connectonion.rem.reader_assets import bundle

    pw = pytest.importorskip("playwright.sync_api")
    assets, shell = bundle()
    with pw.sync_playwright() as engine:
        browser = engine.chromium.launch(channel="chrome")
        for width, stalled in ((390, "library"), (1280, "app")):
            page = browser.new_page(viewport={"width": width, "height": 720})
            page.clock.install()
            pending = []

            def serve(route):
                path = route.request.url.split("127.0.0.1")[-1]
                if path == "/rem":
                    return route.fulfill(content_type="text/html", body=shell)
                if path == "/rem/start.json":
                    return route.fulfill(json={"live": True, "records": []})
                kind, body = assets[path]
                resource = "app" if "const REM = window.REM" in body else "library"
                if kind == "text/javascript" and resource == stalled:
                    pending.append(route)
                    return
                route.fulfill(content_type=kind, body=body)

            page.route("**/*", serve)
            page.goto("http://127.0.0.1/rem", wait_until="domcontentloaded")
            page.clock.fast_forward(13000)
            retry = page.locator("#rem-start button")
            retry.wait_for(timeout=3000)
            assert pending and retry.bounding_box()["y"] < 676 and page.evaluate("scrollY === 0")
            page.close()
        browser.close()


def test_queue_start_defers_draft_body_and_binds_it_to_one_publication(tmp_path, monkeypatch):
    import json
    from test_rem_live_reader import call
    from connectonion.rem import reader, reader_assets
    from connectonion.rem.config import prepare
    from connectonion.rem.live_host import reader_token

    root = tmp_path / "rem"
    prepare(root)
    routes = dict(rem_root=root, identity_dir=tmp_path)
    cookie = "co_rem=" + reader_token(tmp_path)
    draft = {"id": "abc", "version": 3, "body": "Only on expansion", "private": True}
    monkeypatch.setattr(reader, "_live_payload", lambda full: {
        "today_queue": [{"bucket": "mine", "record": "r"}],
        "records": [{"path": "r", "text": "active"}, {"path": "s", "text": "Deferred" * 50000}],
        "drafts": [draft], "source_context": {}, "task_questions": [{"overview_title": "Confirm time"}],
    })
    files = reader_assets.publication({})
    assert "Only on expansion" not in files["start.json"]
    assert "Deferred" not in files["start.json"]
    first = json.loads(files["start.json"])
    assert first["task_questions"][0]["overview_title"] == "Confirm time"
    reader._publish(root, {"live": (files, "", 0)}, [0, 0, *reader._reader_install()])
    url = "/rem/continuation.json"
    query = ("generation=" + first["continuation"]).encode()
    assert call(routes, "GET", url, query=query)[0] == 401
    assert call(routes, "GET", url, query=b"generation=old", cookie=cookie)[0] == 409
    assert call(routes, "GET", url, query=query + b"&draft=-1", cookie=cookie)[0] == 404
    status, _, body = call(routes, "GET", url, query=query + b"&draft=0", cookie=cookie)
    assert status == 200 and json.loads(body) == draft
    status, _, body = call(routes, "GET", url, query=query, cookie=cookie)
    assert status == 200 and json.loads(body)["records"][1]["path"] == "s"
