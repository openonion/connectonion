"""Follow the local reader's Memory routes against a real published notebook."""

from urllib.parse import parse_qs, urlsplit

import pytest

from connectonion.rem import reader, reader_api
from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook


@pytest.mark.parametrize("width", [390, 1280])
def test_memory_directory_page_and_lookup_without_bulk_snapshot(tmp_path, monkeypatch, width):
    pw = pytest.importorskip('playwright.sync_api')
    monkeypatch.setenv('CONNECTONION_REM_CACHE', str(tmp_path / 'cache'))
    root = tmp_path / 'rem'
    prepare(root)
    book = Notebook(root)
    for name in ('Ada', 'Clara'):
        book.write('people/' + name.lower() + '.md', f'# {name} Finch\n\n## Notes\n{name} orchard plan.\n')
    book.write('people/secret.md', '# Quinn Finch\n\n## Notes\nRareMarker ' + 'x' * 2150 + ' [#sensitive]\n')
    book.write('sessions/search.md', '# Review session\n\n## What you typed\n### 09:10\n> SessionUnique review.\n')
    assert reader.refresh(root, ('full',))
    html = reader.render(root, live=True, local=True)
    requests = []
    errors = []
    failures = []
    replacement = {}

    def serve(route):
        url = urlsplit(route.request.url)
        if url.path == '/rem':
            return route.fulfill(content_type='text/html; charset=utf-8', body=html)
        if url.path == '/rem/data.json':
            requests.append('bulk')
            return route.fulfill(json=replacement)
        if url.path.startswith('/rem/api/v1/'):
            name = url.path.split('/')[-1]
            if name in ('directory', 'lookup', 'page'):
                params = {k: v[0] for k, v in parse_qs(url.query).items()}
                requests.append(name)
                if name != 'directory':
                    assert params.get('generation')
                if failures and failures[0][0] == name:
                    _, status = failures.pop(0)
                    return route.fulfill(status=status, json={'code': 'unavailable'})
                return route.fulfill(json=reader_api.read(root, name, params, remote=False))
        route.abort()

    with pw.sync_playwright() as engine:
        browser = engine.chromium.launch(channel='chrome')
        page = browser.new_page(viewport={"width": width, "height": 844})
        page.set_default_timeout(3500)
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.route('**/*', serve)
        page.goto('http://127.0.0.1/rem#view=memory')
        assert 'bulk' not in requests
        page.locator(".hub-link").first.wait_for()
        page.locator('.hub-link[href="#c=people"]').click()
        page.locator('#main a[href*="ada.md"]').first.click()
        page.wait_for_function("document.querySelector('#main').innerText.includes('Ada orchard plan')")
        page.evaluate("location.hash='view=memory'")
        page.locator('.hub-link').first.wait_for()
        search = page.locator('.hub-find' if width == 390 else '#q')
        search.fill('Clara orchard')
        search.press('Enter')
        page.locator('#main a[href*="clara.md"]').first.wait_for()
        assert requests == ['directory', 'page', 'lookup']
        # The first pin goes stale between search and opening a result. One
        # automatic directory renewal, then load the requested record once.
        failures.append(('page', 409))
        page.locator('#main a[href*="clara.md"]').first.click()
        page.wait_for_function("location.hash.startsWith('#r=') && !byPath(route().record)?.body_deferred && document.querySelector('#main').innerText.includes('Clara orchard plan')")
        assert requests[-3:] == ['page', 'directory', 'page']
        failures.append(('lookup', 503))
        page.evaluate("location.hash='q=Ada%20orchard'")
        page.locator('#main [role=alert]').wait_for()
        page.locator('#main button').first.click()
        page.locator('#main a[href*="ada.md"]').first.wait_for()
        assert requests[-2:] == ['lookup', 'lookup']
        assert 'bulk' not in requests
        for level in ('cover', 'passages', 'all'):
            page.evaluate("level => setPrivacy(level,{save:false})", level)
            page.evaluate("location.hash='q=RareMarker'")
            page.wait_for_function("webMemory.query==='RareMarker'")
            pw.expect(page.locator('#main a[href*="secret.md"]')).to_have_count(int(level == 'all'))
        page.evaluate("location.hash='q=SessionUnique'")
        page.locator('#main a[href*="search.md"]').first.wait_for()
        assert 'bulk' not in requests
        # A separate legacy view can replace the directory with a new full
        # publication. An already-opened deleted page must not survive it.
        replacement.update(reader.snapshot(root, local=True))
        replacement['records'] = [r for r in replacement['records'] if r['path'] != 'people/clara.md']
        page.evaluate("REM.source_context.removed = {}; loadDetails()")
        assert page.evaluate("!byPath('people/clara.md') && !REM.source_context.removed")
        assert requests.count('bulk') == 1
        assert not errors
        browser.close()


def test_directory_and_search_retain_privacy_and_session_structure():
    full = {'records': [
        dict(path='knowledge/anon.md', category='knowledge', unnamed=True,
             text='orchard ' + 'x' * 2048 + ' [#sensitive]'),
        dict(path='sessions/one.md', category='sessions', text='## What you typed\n'
             '### 08:25 [sensitive]\n> private orchard\n### 08:26\n> public orchard\n',
             session_messages=[dict(time='08:25', level='sensitive', text='private orchard'),
                               dict(time='08:26', text='public orchard')]),
    ]}
    directory = reader_api._section(full, 'directory', reader_api.View())
    assert directory['records'][0]['unnamed']
    hits = reader_api._section(full, 'lookup', reader_api.Search(query='orchard'))['matches']
    assert '[#sensitive]' in hits['knowledge/anon.md']
    leading = '[#sensitive]' + 'x' * 200 + ' orchard'
    assert reader_api._lookup_excerpt({'text': leading}, 'orchard') == leading
    assert 'private orchard' not in hits['sessions/one.md']
    assert '## What you typed\n' in hits['sessions/one.md']
    assert 'public orchard' in hits['sessions/one.md']
