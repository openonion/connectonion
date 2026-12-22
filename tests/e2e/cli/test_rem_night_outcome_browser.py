"""Check the actual receipt through the rendered reader at both widths."""
import os

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("CO_REM_BROWSER_TEST") != "1", reason="requires Chrome")


@pytest.mark.parametrize('width,locale,words', [(390, 'zh-CN', '重试一次仍未连接'),
                                               (1280, 'en-US', 'still unreachable after one retry')])
def test_night_outcome_in_memory_and_knowledge(tmp_path, width, locale, words):
    from patchright.sync_api import sync_playwright
    from connectonion.rem import reader, config
    from connectonion.rem.files import Notebook, state_path, write_json
    config.prepare(tmp_path)
    Notebook(tmp_path).write("knowledge/harbour.md", "# Harbour map\n\nOpen the saved map.\n")
    file = state_path(tmp_path, 'last-turn.json')
    write_json(file, dict(started_at='2026-12-22T01:00:00Z', result='failed', exit_code=1,
                          failure_code='workspace_routing', route_retry=True))
    html = reader.render(tmp_path, local=True)
    with sync_playwright() as api:
        browser = api.chromium.launch(channel='chrome')
        page = browser.new_page(viewport={'width': width, 'height': 844}, locale=locale)
        page.set_default_timeout(4000)
        page.route('**/*', lambda route: route.fulfill(body=html, content_type='text/html')
                   if route.request.is_navigation_request() else route.abort())
        page.goto('http://127.0.0.1/rem')
        page.locator('a[href="#view=memory"]:visible').first.click()
        line = page.locator('#main [role=status].reader-empty')
        assert words in line.inner_text()
        if width == 390:
            more = page.locator('.memory-history summary').bounding_box()
            assert more['y'] + more['height'] <= page.locator('#tabbar').bounding_box()['y']
        assert line.bounding_box()['x'] + line.bounding_box()['width'] <= width
        assert page.locator('#main a[href="#c=knowledge&view=entries"] .hub-n').inner_text() == "1"
        page.locator('#main a[href="#c=knowledge&view=entries"]').click()
        assert words in line.inner_text()
        assert "Harbour map" in page.locator("#main .gx-rows").inner_text()
        page.locator('#main .gx-rows a').first.click()
        page.get_by_text('Open the saved map.', exact=False).first.wait_for()
        page.go_back()
        page.locator('#main .gx-rows').wait_for()
        page.go_back()
        page.locator("#main .hub").wait_for()
        assert words in line.inner_text()
        write_json(file, dict(started_at='2026-12-22T02:00:00Z', result='completed', accepted=1))
        html = reader.render(tmp_path, local=True)
        page.reload()
        page.locator('#main .hub').wait_for()
        assert line.count() == 0
        browser.close()
