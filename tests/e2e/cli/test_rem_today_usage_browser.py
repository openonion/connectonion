"""Exercise the overnight usage card in the real reader at both sizes."""
import os
from datetime import datetime, timedelta, timezone

import pytest

from connectonion.rem import reader
from connectonion.rem.config import prepare
from connectonion.rem.files import state_path, write_json

pytestmark = pytest.mark.skipif(os.environ.get('CO_REM_BROWSER_TEST') != '1', reason='requires Chrome')


@pytest.mark.parametrize('width', [1440, 375])
def test_overnight_usage_distinguishes_tokens_estimates_and_unavailable_data(tmp_path, width):
    from patchright.sync_api import sync_playwright

    root = tmp_path / 'rem'
    prepare(root)
    now = datetime.now(timezone.utc)
    window = {'plan': 'pro', 'used_percent': 20, 'window_minutes': 10080, 'resets_at': int(now.timestamp()) + 120000}
    logs = [
        {'harness': 'codex', 'effort': 'medium', 'speed': 'standard',
         'usage': {'input_tokens': 1700000, 'cached_input_tokens': 100000, 'output_tokens': 60000},
         'quota': {'before': window, 'after': {**window, 'used_percent': 40}}},
        {'harness': 'claude-code', 'usage': {'input_tokens': 180000, 'cached_input_tokens': 30000, 'output_tokens': 60000}},
    ]
    for index, record in enumerate(logs):
        started = now - timedelta(hours=2, minutes=index * 15)
        run_id = f'run_{index:032x}'
        write_json(state_path(root, f'runs/{run_id}.json'), {**record, 'id': run_id,
                   'started_at': started.isoformat(), 'finished_at': (started + timedelta(minutes=10)).isoformat(),
                   'phase': 'tag', 'outcome': 'completed', 'runner_attempts': 1})
    path = tmp_path / 'reader.html'
    path.write_text(reader.render(root, local=False), encoding='utf-8')
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel='chrome', headless=True)
        page = browser.new_page(viewport={'width': width, 'height': 900}, locale='en-US')
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.route('http*://**/*', lambda route: route.abort())
        page.goto(path.as_uri())
        usage = page.locator('.night-usage')
        assert usage.inner_text() == '2M tokens · ≈1% of Codex 7-day quota · Claude Code quota estimate unavailable'
        assert page.evaluate('document.documentElement.scrollWidth === innerWidth', isolated_context=False)
        page.locator('.nh-log summary').first.click()
        assert page.locator('.night-usage-detail dd').all_inner_texts() == ['1,880,000', '130,000', '120,000']
        page.evaluate('''() => { REM.night_runs[0].model_usage.tokens = {}; render(); }''', isolated_context=False)
        assert 'partial' in usage.inner_text()
        page.locator('.nh-log summary').first.click()
        assert page.locator('.night-usage-caption').inner_text() == 'Recorded usage (partial)'
        page.evaluate('''() => { REM.night_runs.forEach(run => delete run.model_usage); render(); }''', isolated_context=False)
        assert usage.inner_text() == 'No model calls recorded'
        assert not errors, errors
        browser.close()
