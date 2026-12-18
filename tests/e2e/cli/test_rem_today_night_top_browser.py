"""The daily brief stays quiet across the same busy, mixed and failed overnight runs."""
import pytest

from .test_rem_rail_browser import _open, _page, browser, pytestmark


BUSY_NIGHT = """() => {
  // Seven stretches across a night: reading only, rewriting pages, one stopped run; dense runs inside each.
  const end = new Date(REM.as_of).getTime(), runs = [];
  const plan = [[-9.5, 3, 0], [-8, 2, 1], [-6.6, 4, 0], [-5.2, 3, 1], [-3.9, 2, 0], [-2.4, 5, 1], [-0.9, 3, 1]];
  plan.forEach(([hours, n, changes], k) => { for (let i = 0; i < n; i++) {
    const at = end + hours * HOUR + i * 4 * 60e3;
    runs.push({run_id: 'busy-' + k + '-' + i, started_at: new Date(at).toISOString(), finished_at: new Date(at + 150e3).toISOString(),
      items: 6, changed: changes ? ['people/mara-ostrowski.md'] : [], outcome: k === 4 && i === 1 ? 'failed' : 'completed'});
  } });
  REM.logs = runs.reverse(); render();
}"""


STUCK_NIGHT = """() => {
  // Tonight on rc18 (#3379): one tag task retried every 15 minutes from 01:12, parked at 03:00, then translations and
  // a tag run that changed one page. The loop must read as awake, never as REM.
  const end = new Date(REM.as_of).getTime(), at = h => new Date(end + h * HOUR).toISOString(), runs = [];
  runs.push({run_id: 'stuck', phase: 'tag', started_at: at(-3.6), finished_at: at(-1.8), items: 0, changed: [], outcome: 'parked'});
  runs.push({run_id: 'after', phase: 'tag', started_at: at(-1.78), finished_at: at(-1.77), items: 0, changed: ['people/mara-ostrowski.md'], outcome: 'completed'});
  for (let i = 0; i < 6; i++) runs.push({run_id: 'tr' + i, phase: 'daily-translation', started_at: at(-1.75 + i * 0.1),
    finished_at: at(-1.7 + i * 0.1), items: 0, changed: [], outcome: 'completed'});
  REM.logs = runs.reverse(); render();
}"""


MIXED_NIGHT = """() => {
  // #3504's acceptance night: translate (Level 1, rewrote a page) -> investigate -> abstract (Level 4, changed nothing),
  // a stuck tag loop, and a run whose phase names no stage. Each in its own stretch.
  const end = new Date(REM.as_of).getTime(), at = h => new Date(end + h * HOUR).toISOString();
  REM.logs = [
    {run_id: 'tr', phase: 'daily-translation', started_at: at(-6), finished_at: at(-5.9), items: 2, changed: ['people/mara-ostrowski.md'], outcome: 'completed'},
    {run_id: 'inv', phase: 'investigate', started_at: at(-4.5), finished_at: at(-4.3), items: 5, changed: [], outcome: 'completed'},
    {run_id: 'abs', phase: 'abstract', started_at: at(-3), finished_at: at(-2.8), items: 0, changed: [], outcome: 'completed'},
    {run_id: 'stuck', phase: 'tag', started_at: at(-2.3), finished_at: at(-1.6), items: 0, changed: [], outcome: 'parked'},
    {run_id: 'odd', phase: 'reader', started_at: at(-1), finished_at: at(-0.95), items: 0, changed: [], outcome: 'completed'},
  ].reverse();
  render();
}"""


@pytest.mark.parametrize("night", [BUSY_NIGHT, STUCK_NIGHT, MIXED_NIGHT], ids=["busy", "stuck", "mixed"])
@pytest.mark.parametrize("width,height", [(1440, 900), (390, 844)])
def test_night_diagnostics_are_absent_from_home(browser, tmp_path, monkeypatch, width, height, night):
    page = _page(browser, _open(tmp_path, monkeypatch), width, height, route="#view=today", phone=width == 390)
    page.evaluate(night, isolated_context=False)
    home = page.locator(".home-brief")
    assert home.is_visible()
    assert home.locator(".night-card, .hypno, .work-strip, .nh-log, .deal, .desk-more").count() == 0
    assert home.locator(".home-meetings").bounding_box()["y"] < home.locator(".home-waiting").bounding_box()["y"]
    page.close()
