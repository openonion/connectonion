"""Today's lines are the to-do list's rows, the calendar and weather are on Today, and the sleep curve sleeps only
while it works (#3603).

Owner, 2026-12-01, on his own notebook:
- «today 里面那几条…要放成跟那个 to do list 里面的一样的 UI…完成啊什么之类的，这些都一样的 UI，你为什么没有做到呢»
- «日历的 agenda…为什么把它删掉了呢？要加回去…日历天气什么之类 UI 为什么不见了呢»
- «本来就是夜间睡眠（深睡、浅睡）的时候才干活，清醒的时候是不干活的呀。为什么在第一页的 UI 上是反过来的»

What was wrong: Today drew its four lines with a second row design; #3476 drew the calendar only at the agenda
address, and the week's weather lived in that calendar's strip; and the curve chained runs a few minutes apart into
one step at the deepest work anywhere in the chain, so a night of light work read as hours of 深睡, while the line
over it said no model call was recorded.
"""

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from connectonion.rem import reader as rem_reader
from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook
from connectonion.rem.reader import TEMPLATE

from test_rem_reader import _run_reader_js
from test_rem_ui_truth_rc33 import _open_rendered


def _functions(*names):
    page = TEMPLATE.read_text()
    return '\n'.join(re.search(r'function ' + name + r'\(.*?\n\}', page, re.S).group(0) for name in names)


def _consts(*names):
    page = TEMPLATE.read_text()
    return '\n'.join(re.search(r'const ' + name + r' = .*?;', page).group(0) for name in names)


CURVE = ['runTime', 'runEnd', 'stuckMinutes', 'runStageName', 'runBand', 'sleepSteps']
CURVE_PRELUDE = r'''
      const REM = {stage_levels: {translate: 'level1', maintain: 'level2', investigate: 'investigate'}};
      const at = minute => new Date(Date.UTC(2026, 10, 30, 1, minute)).toISOString();
      const run = (stage, from, to, outcome = 'completed') => ({stage, started_at: at(from), finished_at: at(to), outcome, changed: []});
      const asOf = Date.UTC(2026, 10, 30, 12), start = Date.UTC(2026, 10, 30, 0);
      const x = t => 4 + 992 * (t - start) / (12 * 3600e3);   // a twelve-hour night: 1 unit is about 44 seconds
'''


def _curve_js(body):
    return _run_reader_js(_consts('FAILED', 'STUCK', 'STUCK_MINUTES', 'NOT_RUN', 'LEVEL_BANDS', 'PHASE_STAGES', 'SLEEP_GAP')
                          + '\n' + _functions(*CURVE) + CURVE_PRELUDE + body)


def test_each_run_is_drawn_at_the_depth_of_its_own_work_not_the_deepest_work_near_it():
    result = _curve_js(r"""
      // Ninety minutes of translation, one four-minute investigation in the middle, each two minutes apart.
      const list = [run('translate', 0, 30), run('translate', 32, 58), run('investigate', 60, 64), run('translate', 66, 90)];
      const steps = sleepSteps(list, asOf, x);
      console.log(JSON.stringify({bands: steps.map(step => step.band),
        deep: steps.filter(step => step.band === 'deep').reduce((n, step) => n + step.x1 - step.x0, 0) * 44 / 60}));
    """)
    # Before: one step, 深睡 for the whole ninety minutes. Now the two translations are one light step, the
    # investigation its own deep one, and the light work after it light again.
    assert result['bands'] == ['light', 'deep', 'light']
    assert result['deep'] < 8, 'the deep step is the investigation, not the night'


def test_a_run_that_never_started_or_got_stuck_stays_awake():
    result = _curve_js(r"""
      console.log(JSON.stringify({pending: runBand(run('investigate', 0, 0, 'pending')), parked: runBand(run('maintain', 0, 40, 'parked: refused 3 times')),
        failed: runBand(run('investigate', 0, 5, 'failed')), done: runBand(run('investigate', 0, 5)), light: runBand(run('translate', 0, 5)),
        steps: sleepSteps([run('translate', 0, 20), run('maintain', 21, 61, 'parked'), run('translate', 62, 80)], asOf, x).map(step => step.band)}));
    """)
    # Asleep means working: nothing that did no work sinks, and deeper is heavier work.
    assert result['pending'] == 'awake' and result['parked'] == 'awake' and result['failed'] == 'awake'
    assert result['done'] == 'deep' and result['light'] == 'light'
    # A stuck loop between two runs is awake between them; it never joins the work beside it.
    assert result['steps'] == ['light', 'awake', 'light']


def test_the_line_returns_to_awake_across_an_idle_gap_inside_a_stretch():
    page = TEMPLATE.read_text()
    draw = re.search(r'function hypnogram\(.*?\n\}', page, re.S).group(0)
    # The steps come from sleepSteps, and between two of them a gap wide enough to draw goes up to 清醒 first.
    assert 'sleepSteps(segment.list, asOf, x)' in draw
    assert re.search(r'if \(i && x0 - steps\[i - 1\]\.x1 >= SLEEP_GAP\) go\(x0, AWAKE\);', draw)
    # The chain that took the deepest band of any run near it is gone.
    assert 'BAND_DEPTH[band] > BAND_DEPTH[last.band]) last.band = band' not in page


def test_a_night_of_runs_with_no_token_count_does_not_say_no_model_call():
    script = _consts('FAILED', 'STUCK', 'STUCK_MINUTES', 'NOT_RUN', 'LEVEL_BANDS', 'PHASE_STAGES', 'HOUR') + '\n' \
        + _functions('runTime', 'runEnd', 'stuckMinutes', 'runStageName', 'runBand', 'recentNightSegments', 'nightUsage') + r'''
      const REM = {stage_levels: {translate: 'level1', maintain: 'level2'}};
      let segments = [];
      const hypnoScale = () => ({segments});
      const asOf = Date.UTC(2026, 10, 30, 12), at = h => new Date(Date.UTC(2026, 10, 30, h)).toISOString();
      const run = (outcome, usage) => ({stage: 'translate', started_at: at(2), finished_at: at(3), outcome, ...(usage ? {model_usage: usage} : {})});
      const out = {};
      segments = [{end: asOf - 3600e3, list: [run('completed'), run('completed'), run('pending')]}];
      out.unrecorded = nightUsage(asOf).summary[0];
      // An older night still on the curve is the same night to the line over it.
      segments = [{end: asOf - 40 * 3600e3, list: [run('completed')]}];
      out.old = nightUsage(asOf).summary[0];
      segments = [];
      out.none = nightUsage(asOf).summary[0];
      segments = [{end: asOf - 3600e3, list: [run('completed', {harness: 'codex', tokens: {input_tokens: 1200, cached_input_tokens: 1000, output_tokens: 300}}), run('completed')]}];
      out.counted = nightUsage(asOf).summary[0];
      console.log(JSON.stringify(out));
    '''
    result = _run_reader_js(script)
    # Two runs worked and a third never started: the line says how many ran, and that their tokens were not kept.
    assert result['unrecorded'] == '2 runs · tokens not recorded'
    assert result['old'] == '1 run · tokens not recorded'
    assert result['none'] == 'No model calls recorded'
    assert '200 uncached input' in result['counted'] and '1/2 runs measured' in result['counted']


def test_todays_second_row_design_is_gone_from_the_page():
    page = TEMPLATE.read_text()
    # One builder for a waiting item, used by both places.
    assert 'function bauRow(' in page and page.count('bauRow(entry, {') >= 2
    assert 'function todayLine(' in page and 'todayLine(row, i, rows.length)' in page
    for gone in ('function compactRow(', 'function rowMenu(', 'function rowAction(', 'function rowAsk(',
                 '.today-brief .row-who', '.today-brief .row-ask', '.today-brief .src-box', '.today-brief .row-acts', '.today-brief .row-menu'):
        assert gone not in page, gone
    # The calendar is a part of Today again, not something drawn only at the agenda address.
    assert 'showCalendar ? todayCalendar() : null' not in page
    assert re.search(r'\n\s*todayCalendar\(\), staleWidget\(', page)


def _notebook(root: Path) -> None:
    prepare(root)
    book = Notebook(root)
    book.write("people/ines.md", "# Ines Halvorsen\n\n## Open threads\n"
               "- Ines asked the user to sign off the Atlas rollout plan by Friday.\n\n"
               "## Sources\n- [1] outlook:fixture-ines — 2026-11-22\n")
    book.write("people/tomas.md", "# Tomás Reyes\n\n## Open threads\n"
               "- Tomás asked the user to approve the lantern glass budget.\n\n"
               "## Sources\n- [1] outlook:fixture-tomas — 2026-11-22\n")
    # A week's forecast from today, saved through the night's own code with Open-Meteo replaced.
    from connectonion.rem import weather
    now = datetime.now(timezone.utc)
    days = [(now + timedelta(days=i - 1)).strftime("%Y-%m-%d") for i in range(8)]
    forecast = {"daily": {"time": days, "weather_code": [0, 2, 80, 95, 2, 45, 0, 2],
                          "temperature_2m_max": [22.4, 21.0, 19.6, 17.2, 21.0, 16.3, 20.1, 23.0],
                          "temperature_2m_min": [13.8, 12.9, 12.1, 11.5, 12.9, 9.4, 11.0, 14.2],
                          "precipitation_probability_max": [5, 20, 70, 90, 20, 10, 5, 0]}}
    place = {"results": [{"name": "Wellington", "latitude": -41.28664, "longitude": 174.77557, "country_code": "NZ"}]}
    real, weather.get_json = weather.get_json, lambda url, params: place if url == weather.PLACES else forecast
    try:
        weather.save(root, now, {"weather": {"place": "Wellington"}, "schedule": {"timezone": "UTC"}})
    finally:
        weather.get_json = real


ROW_SHAPE = """sel => {
  const row = document.querySelector(sel);
  if (!row) return null;
  const css = (node, ...keys) => { const s = getComputedStyle(node); return keys.map(key => s[key]).join('|'); };
  const main = row.querySelector('.bau-main'), what = row.querySelector('.what');
  return {classes: [...row.classList].filter(name => name.startsWith('bau-') || name === 'thread').sort().join(' '),
    parts: ['.bau-circle', '.bau-main', '.what', '.bau-who a', '.bau-right', '.bau-rest', '.bau-rest .when', '.bau-hover-acts']
      .filter(part => row.querySelector(part)),
    acts: [...row.querySelectorAll('.bau-hover-acts button')].map(button => button.textContent.trim()),
    shown: getComputedStyle(row.querySelector('.bau-hover-acts')).visibility,
    list: !!row.closest('.bau-group.task-band') && !!row.closest('ul.bau-list'),
    shadow: getComputedStyle(row.closest('.bau-group')).boxShadow !== 'none',
    type: css(what, 'fontSize', 'fontWeight', 'lineHeight', 'color'), circle: css(row.querySelector('.bau-circle'), 'width', 'height', 'borderRadius'),
    who: css(row.querySelector('.bau-who'), 'height', 'backgroundColor', 'fontSize'), height: Math.round(row.getBoundingClientRect().height)};
}"""


def test_today_rows_are_waiting_rows_and_the_calendar_and_weather_are_on_today(tmp_path):
    root = tmp_path / "rem"
    _notebook(root)
    html_path = tmp_path / "reader.html"
    html_path.write_text(rem_reader.render(root, local=True), encoding="utf-8")
    pw, browser, page = _open_rendered(html_path, 1440, 900)
    try:
        page.evaluate("() => { REM.live = true; location.hash = '#'; render(); }", isolated_context=False)
        page.locator("#main .today-brief .today-row[data-path]").first.wait_for()
        today = page.evaluate(ROW_SHAPE, "#main .today-brief .today-row[data-path]", isolated_context=False)
        around = page.evaluate("""() => ({
          rows: document.querySelectorAll('#main .today-brief .today-row[data-path]').length,
          old: document.querySelectorAll('#main .today-brief .row-who, #main .today-brief .row-acts, #main .today-brief .src-box').length,
          reason: document.querySelector('#main .today-brief .today-row .row-reason')?.textContent || '',
          calendar: !!document.getElementById('today-calendar'),
          below: (document.getElementById('today-calendar')?.getBoundingClientRect().top || 0) > document.querySelector('.today-brief').getBoundingClientRect().bottom - 1,
          strip: document.querySelectorAll('#today-calendar .tcal-strip .cal-jump').length,
          stripWeather: document.querySelectorAll('#today-calendar .tcal-strip .cal-wx').length,
          side: !!document.querySelector('.tgrid .side .tnext'),
          sideWeather: document.querySelector('.tnext .tnext-wx')?.textContent || '',
          sideDays: document.querySelectorAll('.tnext .tnext-strip .tnext-day .cal-wx').length,
          overflow: document.documentElement.scrollWidth > innerWidth})""", isolated_context=False)
        # Hover adds Snooze and Details in the place the row keeps for them; the row does not change height.
        first = page.locator("#main .today-brief .today-row[data-path]").first
        first.hover()
        hovered = page.evaluate(ROW_SHAPE, "#main .today-brief .today-row[data-path]", isolated_context=False)
        # The line's sentence opens its thread beside the list, as the row always did.
        path = first.get_attribute("data-path")
        first.locator(".today-row-open").click()
        page.wait_for_timeout(300)
        opened = page.evaluate("() => document.querySelector('#today-detail .qcard')?.getAttribute('data-path') || null", isolated_context=False)
        page.evaluate("() => { location.hash = '#view=open'; }", isolated_context=False)
        page.locator("#main .bau-open .bau-row").first.wait_for()
        waiting = page.evaluate(ROW_SHAPE, "#main .bau-open .bau-row", isolated_context=False)
    finally:
        browser.close()
        pw.stop()

    assert around['rows'] >= 2 and around['old'] == 0, around
    # The same row: the same parts in the same list, drawn by the same rules. Today's has no batch box, so it says
    # bau-solo and nothing else differs.
    assert today['classes'].replace(' bau-solo', '') == waiting['classes'], (today, waiting)
    assert today['parts'] == waiting['parts'] and today['acts'] == waiting['acts'] and len(today['acts']) == 2, (today, waiting)
    assert today['list'] and waiting['list'] and today['shadow'] and waiting['shadow']
    assert (today['type'], today['circle'], today['who']) == (waiting['type'], waiting['circle'], waiting['who']), (today, waiting)
    assert today['shown'] == 'hidden' and hovered['shown'] == 'visible' and hovered['height'] == today['height'], (today, hovered)
    assert around['reason'], 'the grey line that says why it is up here is part of the shared row'
    assert opened == path
    # The calendar is under the cards again, with the week's weather in its strip; the side card says today's
    # weather once and each day's high under its dots.
    assert around['calendar'] and around['below'] and around['strip'] == 7, around
    assert around['stripWeather'] >= 5 and around['side'] and around['sideDays'] >= 5, around
    assert 'Wellington' in around['sideWeather'] and '°' in around['sideWeather'], around
    assert not around['overflow']


def test_ready_and_old_failure_are_not_failed_work_tonight():
    script = _functions('taskStatus', 'workRows') + """
      const AGENT_NAMES = {codex:'Codex'}, ACTIVE_TASK = ['queued', 'running'];
      const summaryHere = () => '', taskFailure = () => 'failed', clockNow = () => Date.parse('2026-12-11');
      const threadEntries = () => [{t:{}, task:{result:'failed', finished_at:'2026-11-09'}}];
      const isDone = () => false, handed = () => true, rowTask = e => e.task, localDay = v => new Date(v).toISOString().slice(0,10);
      console.log(JSON.stringify([taskStatus({status:'ready'}), workRows().length]));
    """
    assert _run_reader_js(script) == ['Ready to hand over', 0]


def test_night_tally_counts_private_and_blocked_without_naming_private_pages():
    script = _functions('nightTally') + """
      const NIGHT_DONE = [['prepared','one','many']], REM = {night_outcomes: [
        {key:'a',kind:'prepared',record:'private'}, {key:'b',kind:'prepared',record:'public'}],
        approval_outcomes:[{keys:['b'],blocked:true}]};
      const byPath = path => ({path, private:path==='private'});
      const tally = nightTally();
      console.log(JSON.stringify([tally.n, tally.kinds[0].records.map(r => r.path)]));
    """
    assert _run_reader_js(script) == [2, ['public']]


def test_night_heading_names_dates_across_midnight():
    script = _functions('nightHeading') + """
      const start = Date.parse('2026-12-10T22:00Z'), end = Date.parse('2026-12-11T14:00Z');
      const hypnoScale = () => ({runs:[start,end]}), runTime = r => r, runEnd = r => r;
      const calendarDay = s => s.slice(0,10), localHour = s => Number(s.slice(11,13));
      console.log(JSON.stringify(nightHeading(end)));
    """
    assert _run_reader_js(script) == '2026-12-10 – 2026-12-11'


def test_old_failure_on_current_card_names_its_date():
    script = _functions('taskStatus') + """
      const ACTIVE_TASK = [], AGENT_NAMES = {codex:'Codex'}, clockNow = () => Date.parse('2026-12-11');
      const summaryHere = () => '', taskFailure = () => 'failed', calendarDay = s => s.slice(0,10);
      console.log(JSON.stringify(taskStatus({result:'failed', finished_at:'2026-11-09T10:00:00Z'})));
    """
    assert '2026-11-09' in _run_reader_js(script)
