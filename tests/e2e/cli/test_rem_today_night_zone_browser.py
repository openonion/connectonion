"""Today's night curve reads the notebook's own clock (#3517). The owner read 「昨夜」 over an axis of 14:00 and asked
whether the snapshot drew UTC. The payload carries the notebook's timezone (REM.timezone). A notebook with no valid
timezone draws in UTC and says so beside the curve: no RangeError, no silent UTC. 昨夜 names only a night: runs that
all began today after 09:00 local are headed 今天. Invented notebook (tests/fixtures/rem_reader_notebook.py)."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "fixtures"))

pytestmark = pytest.mark.skipif(os.environ.get("CO_REM_BROWSER_TEST") != "1",
                                reason="opt in with CO_REM_BROWSER_TEST=1; requires installed Chrome")

SYDNEY = ZoneInfo("Australia/Sydney")


def _run(start: datetime, minutes: int, phase: str, n: int) -> dict:
    return {"id": f"run_{n:032x}", "started_at": start.isoformat(), "finished_at": (start + timedelta(minutes=minutes)).isoformat(),
            "outcome": "completed", "phase": phase, "items": 3, "changed": [], "sources": ["gmail"], "seconds": minutes * 60}


def _render(tmp_path, zone: str, starts: list[datetime]) -> Path:
    from connectonion.rem import reader as rem_reader
    from rem_reader_notebook import build
    root = tmp_path / "rem"
    build(root, datetime.now(timezone.utc))
    config_path = root / "config.yaml"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    config["schedule"]["timezone"] = zone
    config_path.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
    runs = root / ".state" / "runs"
    for old in runs.glob("*.json"):
        old.unlink()
    for n, start in enumerate(starts):
        run = _run(start, 12, ("translate", "investigate", "abstract")[n % 3], n)
        (runs / f"{run['id']}.json").write_text(json.dumps(run), encoding="utf-8")
    path = tmp_path / "reader.html"
    path.write_text(rem_reader.render(root, local=True), encoding="utf-8")
    return path


def _open(page_file, width=1440, height=900):
    from patchright.sync_api import sync_playwright
    api = sync_playwright().start()
    browser = api.chromium.launch(channel="chrome", headless=True)
    page = browser.new_context(viewport={"width": width, "height": height}, locale="en-US").new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("http*://**/*", lambda route: route.abort())
    page.goto(page_file.as_uri())
    page.locator("#main .night-card").wait_for()
    return api, browser, page, errors


STATE = """() => {
  const card = document.querySelector('#main .night-card');
  return {zone: REM.timezone, title: card.querySelector('.nt').textContent,
          axis: [...card.querySelectorAll('.day')].map(node => node.textContent.trim()),
          note: card.querySelector('.night-zone')?.textContent || null};
}"""


def _last_1400z(before: datetime) -> datetime:
    """The latest 14:00Z at least an hour ago: 01:00 the next morning in Sydney in summer, 00:00 in winter."""
    at = before.replace(hour=14, minute=0, second=0, microsecond=0)
    return at if at <= before - timedelta(hours=1) else at - timedelta(days=1)


def test_a_run_at_1400z_reads_in_sydney_time_and_the_payload_names_the_zone(tmp_path):
    start = _last_1400z(datetime.now(timezone.utc))
    expected = start.astimezone(SYDNEY).strftime("%H:%M")
    api, browser, page, errors = _open(_render(tmp_path, "Australia/Sydney", [start]))
    try:
        state = page.evaluate(STATE, isolated_context=False)
        assert state["zone"] == "Australia/Sydney", state
        assert state["axis"] and state["axis"][0] == expected, state
        assert "14:00" not in state["axis"], "the axis is not UTC"
        assert state["note"] is None, "a notebook with a timezone states no fallback"
        assert not errors, errors
    finally:
        browser.close(); api.stop()


def test_a_page_without_a_valid_timezone_draws_utc_and_says_so(tmp_path):
    """read_config refuses to render a notebook without a valid zone, so this is a page whose payload lost it: an
    older page carries only status.timezone, which service.status fills with a sentence when the zone is unset."""
    start = _last_1400z(datetime.now(timezone.utc))
    path = _render(tmp_path, "Australia/Sydney", [start])
    text = path.read_text(encoding="utf-8")
    assert text.count('"timezone": "Australia/Sydney", "your_languages"') == 1
    text = text.replace('"timezone": "Australia/Sydney", "your_languages"', '"timezone": null, "your_languages"')
    assert text.count('"timezone": "Australia/Sydney", "schedule_times"') == 1
    text = text.replace('"timezone": "Australia/Sydney", "schedule_times"',
                        '"timezone": "Unknown (UTC reporting fallback only)", "schedule_times"')
    path.write_text(text, encoding="utf-8")
    api, browser, page, errors = _open(path)
    try:
        state = page.evaluate(STATE, isolated_context=False)
        assert state["zone"] is None, state
        assert state["axis"][0] == "14:00", state
        assert state["note"] and "UTC" in state["note"], state
        assert not errors, errors
    finally:
        browser.close(); api.stop()


def test_last_night_is_said_only_over_a_night(tmp_path):
    now = datetime.now(timezone.utc)
    night = _last_1400z(now)  # 00:00-01:00 Sydney
    api, browser, page, errors = _open(_render(tmp_path, "Australia/Sydney", [night]))
    try:
        assert page.evaluate(STATE, isolated_context=False)["title"] == "Last night"
    finally:
        browser.close(); api.stop()
    # Runs from 09:15 yesterday morning, read as of noon that day: the heading depends on the page's as_of, so the
    # test does not depend on the hour it runs at.
    morning = (now.astimezone(SYDNEY) - timedelta(days=1)).replace(hour=9, minute=15, second=0, microsecond=0)
    daytime, noon = morning.astimezone(timezone.utc), morning.replace(hour=12, minute=0).astimezone(timezone.utc)
    api, browser, page, errors = _open(_render(tmp_path / "day", "Australia/Sydney", [daytime, daytime + timedelta(minutes=20)]))
    try:
        page.evaluate("asOf => { REM.as_of = asOf; render(); }", noon.isoformat(), isolated_context=False)
        state = page.evaluate(STATE, isolated_context=False)
        assert state["title"] == "Today", state
        assert not errors, errors
    finally:
        browser.close(); api.stop()
