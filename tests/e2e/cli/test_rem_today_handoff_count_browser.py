"""A row an agent is working on is not waiting on the owner (#3518). Today read 「11 件在等你」 over cards that said the
agent had them. A running hand-off leaves the count, the rail badge and the deck, and shows in the work strip with
who holds it and since when (in the snapshot too, read-only). A hand-off that stopped needs the owner again and stays
counted. Invented notebook (tests/fixtures/rem_reader_notebook.py)."""
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "fixtures"))

pytestmark = pytest.mark.skipif(os.environ.get("CO_REM_BROWSER_TEST") != "1",
                                reason="opt in with CO_REM_BROWSER_TEST=1; requires installed Chrome")


@pytest.fixture(scope="module")
def page_file(tmp_path_factory):
    from connectonion.rem import reader as rem_reader
    from rem_reader_notebook import build
    root = tmp_path_factory.mktemp("handoff") / "rem"
    build(root, datetime.now(timezone.utc))
    path = root.parent / "reader.html"
    path.write_text(rem_reader.render(root, local=True), encoding="utf-8")
    return path


HAND_OFF = """() => {
  const count = () => Number(document.querySelector('#main .count-line .count')?.textContent || 0);
  const badge = () => Number(document.querySelector('#nav .n.waiting, #tabbar .n')?.textContent || 0);
  const waiting = threadEntries().filter(entry => !isDone(entry) && waitingOnYou(entry));
  const before = {count: count(), badge: badge(), mine: threadCounts().mine};
  const [busy, stopped] = waiting;
  const asOf = Date.parse(REM.as_of);
  keepTask(busy, {id: 'task-busy', result: 'running', agent: 'codex', started_at: new Date(asOf - 20 * 60e3).toISOString()});
  keepTask(stopped, {id: 'task-stopped', result: 'failed', agent: 'codex', reason: 'app-server exited',
                     started_at: new Date(asOf - 3 * 3600e3).toISOString(), finished_at: new Date(asOf - 2 * 3600e3).toISOString()});
  render(); scrollTo(0, 0);
  const strip = document.getElementById('work-strip');
  if (strip) strip.open = true;
  return {before, after: {count: count(), badge: badge(), mine: threadCounts().mine},
          waiting: waiting.length, busyWaits: waitingOnYou(busy), stoppedWaits: waitingOnYou(stopped),
          busyName: threadWho(busy.who || busy.r), busyPath: (busy.who || busy.r).path,
          deckPaths: [...document.querySelectorAll('#main .qcard')].map(card => card.dataset.path || card.querySelector('[data-path]')?.dataset.path || ''),
          strip: strip ? strip.innerText : null, stripButtons: strip ? strip.querySelectorAll('.work-row button').length : null};
}"""


@pytest.mark.parametrize("size", [(1440, 900), (390, 844)], ids=["desktop", "phone"])
def test_a_running_hand_off_leaves_waiting_on_you_and_a_stopped_one_stays(page_file, size):
    from patchright.sync_api import sync_playwright
    with sync_playwright() as api:
        browser = api.chromium.launch(channel="chrome", headless=True)
        page = browser.new_context(viewport={"width": size[0], "height": size[1]}, locale="en-US").new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("http*://**/*", lambda route: route.abort())
        page.goto(page_file.as_uri())
        page.locator("#main .count-line .count").wait_for()
        state = page.evaluate(HAND_OFF, isolated_context=False)
        browser.close()
    assert state["waiting"] >= 2, state
    assert state["before"]["count"] == state["before"]["mine"] == state["before"]["badge"], state
    assert state["busyWaits"] is False and state["stoppedWaits"] is True, state
    assert state["after"]["count"] == state["after"]["mine"] == state["before"]["count"] - 1, "only the running hand-off leaves the count"
    assert state["after"]["badge"] == state["after"]["count"], "the badge and the header agree"
    assert state["busyPath"] not in state["deckPaths"], "the running row is off the deck"
    assert state["strip"] and state["busyName"] in state["strip"] and "Codex" in state["strip"], state
    assert "started" in state["strip"], "the strip says since when"
    assert state["stripButtons"] == 0, "the snapshot offers nothing it cannot do"
    assert not errors, errors
