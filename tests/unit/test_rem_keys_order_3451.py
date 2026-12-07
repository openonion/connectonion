"""Keys opens on named services, says when a filter matches nothing, and scrolls with the page (#3451).

On a notebook with hundreds of imported sign-ins the groups were sorted as strings, so bare numeric addresses
(loopback, private ranges, a router) filled the first screen before any named service. A filter that matched
nothing left the header row over an empty page. The list sat in its own scroller inside the page's.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

UI = Path(__file__).resolve().parents[2] / 'connectonion' / 'rem' / 'reader_ui'
SCRIPT = (UI / 'scripts' / 'people_and_keys.js').read_text(encoding='utf-8')
STYLES = '\n'.join(path.read_text(encoding='utf-8') for path in sorted((UI / 'styles').glob('*.css')))


def _order(sites):
    node = shutil.which('node')
    if not node:
        pytest.skip('Node is not installed; it runs the reader\'s JavaScript')
    functions = '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', SCRIPT, re.S).group(0) for name in ('keySiteBare', 'keySiteOrder'))
    script = functions + f'\nconsole.log(JSON.stringify({json.dumps(sites)}.sort(keySiteOrder)));'
    return json.loads(subprocess.run([node], input=script, capture_output=True, text=True, timeout=15, check=True).stdout)


def test_named_services_come_before_bare_addresses():
    sites = ['192.168.0.1', 'github.com', '0.0.0.0', 'apple.com', '127.0.0.1', 'localhost', 'android:', 'zoom.us', '10.0.0.2:8080']
    assert _order(sites) == ['apple.com', 'github.com', 'zoom.us', '0.0.0.0', '10.0.0.2:8080', '127.0.0.1', '192.168.0.1', 'android:', 'localhost']


def test_the_table_sorts_its_groups_with_that_order():
    table = re.search(r'function keysTable\(.*?\n\}', SCRIPT, re.S).group(0)
    assert '.sort(keySiteOrder)' in table


def test_a_filter_that_matches_nothing_says_so():
    table = re.search(r'function keysTable\(.*?\n\}', SCRIPT, re.S).group(0)
    assert 'key-none' in table and 'No site or account matches' in table
    assert '"No site or account matches “{q}”."' in SCRIPT  # and it has its Chinese line
    assert 'blocks.every(b => b.head.hidden)' in table and 'list.hidden = missed' in table


def test_the_keys_list_scrolls_with_the_page():
    rule = re.search(r'\.keys-sheet\s*\{([^}]*)\}', STYLES)
    assert rule and 'max-height: none' in rule.group(1) and 'overflow: visible' in rule.group(1)
