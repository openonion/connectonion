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
    assert 'PrivateFixtureName' in document
    urls = re.findall(r'"/rem/ui/[^"]+"', document)
    assert len(urls) == 3
    assert '<script id="rem-data" type="application/json">' in document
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
            if path not in ('/rem', '/rem/version') and not path.startswith('/rem/ui/'):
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
                assert requests['/rem'] == 2
                assert [n for path, n in requests.items() if path.startswith('/rem/ui/')] == [1, 1, 1]
                assert not errors
                browser.close()
        finally:
            server.shutdown()
            worker.join()


def test_different_saved_reader_stays_self_contained():
    from connectonion.rem.reader_assets import browser_document

    page = reader._page({'title': 'one </script><script>two'}, live=True)
    current = browser_document(page)
    assert 'one </script>' not in current
    assert 'type="application/json">' in current
    old = page.replace('window.REM = REM;', 'window.REM = REM; /* previous version */', 1)
    assert browser_document(old) == old
