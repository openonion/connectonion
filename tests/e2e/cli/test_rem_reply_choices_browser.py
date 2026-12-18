"""A reply that needs a time or a yes/no is answered by clicking, not typing (#3301, spec #3312 D) (opt in).

Owner, 2026-11-22: "应该让我去选，不要让我去打字，就让我点按钮去选。" The case: a correspondent asks for
another meeting time. The drafter declares what each owner slot wants (draft.slots); the reader draws a yes/no
as two buttons and a time as the proposed time plus openings from the calendar it already holds (#3445).
The notebook is the invented one in tests/fixtures/rem_reader_notebook.py.
"""

import os
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_rem_today_fuse_browser import DRAFT, OVERDUE, today  # noqa: E402,F401

pytestmark = pytest.mark.skipif(os.environ.get("CO_REM_BROWSER_TEST") != "1",
                                reason="opt in with CO_REM_BROWSER_TEST=1; requires installed Chrome")

YES_SLOT = "【需要你：确认是否已将这封邮件转发给全体团队成员 — 未约定日期】"
WORDS = "确认是否已将这封邮件转发给全体团队成员"
# Not words the reader's own scheduling guess recognises: only the declared kind makes this a time.
TIME_SLOT = "【需要你：改到哪天再谈 — date not agreed】"

CALENDAR = """() => {
  const at = '2026-11-23T08:00:00Z';
  REM.calendar = {saved_at: at, errors: [], read: [{at, calendars: 1}], events: [],
    window: {start: '2026-11-23T00:00:00Z', end: '2026-11-28T00:00:00Z', timezone: 'UTC'}};
}"""


def _scene(page, body, slots, lang="en", width=1440, calendar=True):
    page.set_viewport_size({"width": width, "height": 900 if width > 400 else 844})
    page.evaluate(OVERDUE, isolated_context=False)
    page.evaluate(DRAFT, True, isolated_context=False)
    page.clock.set_fixed_time("2026-11-23T08:00:00Z")
    if calendar:
        page.evaluate(CALENDAR, isolated_context=False)
    page.evaluate("""([body, slots, lang]) => {
      REM.drafts[0].body = body; REM.approval_outcomes[0].body = body; REM.drafts[0].slots = slots;
      setInterfaceLanguage(lang); render(); scrollTo(0, 0);
    }""", [body, slots, lang], isolated_context=False)
    # Today is a desk of rows since #3371: the first row opens the card with its reply draft.
    page.locator(".today-row-open").first.click()
    card = page.locator(".qcard.open")
    card.locator(".mailcard").wait_for()
    if os.environ.get("CO_REM_SHOTS"):
        card.screenshot(path=str(Path(os.environ["CO_REM_SHOTS"]) / f"{os.environ.get('CO_REM_SHOT_TAG', 'after')}-{slots[0]['kind']}{slots[0].get('count', '')}-{lang}-{width}.png"))
    return card


def _sent(page, calls, answers, card):
    answers["/rem/approve"] = lambda payload: (200, {"results": [{"id": i, "status": "sent"} for i in payload["ids"]]})
    card.locator(".mail-actions").get_by_role("button", name=re.compile("^(Send|发送)$")).click()
    page.wait_for_function("() => true")
    return next(body for path, body in reversed(calls) if path == "/rem/approve")["bodies"]["reply:ines"]


def test_a_confirm_whether_slot_is_yes_and_no_buttons_not_a_box(today):
    page, calls, answers = today
    card = _scene(page, "Hi Ines,\n\n" + YES_SLOT + "\n\nAvery", [{"slot": YES_SLOT, "kind": "yes_no"}], lang="zh")
    row = card.locator(".mail-choices .owner-slot")
    assert row.get_by_role("button").all_inner_texts() == ["是", "不是"] and row.locator("input").count() == 0
    row.get_by_role("button", name="是", exact=True).click()
    assert card.locator(".mail-text .slot-ref").inner_text() == "Yes."  # the letter is English
    assert _sent(page, calls, answers, card) == "Hi Ines,\n\nYes.\n\nAvery"  # two clicks, zero keystrokes


def test_a_declared_yes_no_uses_its_own_answers(today):
    page, _, _ = today
    slot = "【需要你：周四下午是否可以 — 未约定】"
    choices = [{"label": "可以", "text": "Thursday afternoon works."}, {"label": "不行", "text": "Thursday afternoon doesn't work for me."}]
    card = _scene(page, "Hi Ines,\n\n" + slot + "\n\nAvery", [{"slot": slot, "kind": "yes_no", "choices": choices}], lang="zh")
    card.locator(".mail-choices .owner-slot").get_by_role("button", name="不行", exact=True).click()
    assert card.locator(".mail-text .slot-ref").inner_text() == "Thursday afternoon doesn't work for me."


def test_a_choose_slot_shows_its_named_options(today):
    page, _, _ = today
    slot = "【需要你：发送方式 — 未约定】"
    choices = [{"label": "附件", "text": "attached"}, {"label": "共享文件夹", "text": "in the shared folder"}, {"label": "当面给", "text": "handed over in person"}]
    card = _scene(page, "The receipts are " + slot + ".", [{"slot": slot, "kind": "choose", "choices": choices}], lang="zh")
    row = card.locator(".mail-choices .owner-slot")
    assert row.get_by_role("button").all_inner_texts() == ["附件", "共享文件夹", "当面给"]
    row.get_by_role("button", name="当面给", exact=True).click()
    assert card.locator(".mail-text").inner_text() == "The receipts are handed over in person."


def test_a_declared_time_slot_offers_the_proposed_time_and_calendar_openings(today):
    page, calls, answers = today
    spec = {"slot": TIME_SLOT, "kind": "time", "proposed": "2026-11-24T14:00", "window": {"from": "2026-11-24", "to": "2026-11-26"}}
    card = _scene(page, "Would " + TIME_SLOT + " suit you?", [spec])
    buttons = card.locator(".mail-choices .owner-slot").get_by_role("button")
    labels = buttons.all_inner_texts()
    assert len(labels) >= 3 and labels[0].startswith("As proposed") and "14:00" in labels[0]
    assert not any("23 November" in label for label in labels[1:])  # the 23rd is before the asked window
    buttons.first.click()
    if os.environ.get("CO_REM_SHOTS"):
        page.mouse.move(1, 1)
        card.screenshot(path=str(Path(os.environ["CO_REM_SHOTS"]) / f"{os.environ.get('CO_REM_SHOT_TAG', 'after')}-time-picked-en-1440.png"))
    letter = _sent(page, calls, answers, card)
    assert "14:00" in letter and "As proposed" not in letter and "【" not in letter  # two clicks, zero keystrokes


def test_an_ask_for_two_times_says_so_and_takes_two_clicks(today):
    page, _, _ = today
    spec = {"slot": TIME_SLOT, "kind": "time", "count": 2}
    card = _scene(page, "Would either of " + TIME_SLOT + " (UTC) suit you?", [spec])
    row = card.locator(".mail-choices .owner-slot")
    assert "Choose 2 times" in row.inner_text()
    first, second = row.get_by_role("button").all()[:2]
    first.click()
    second.click()
    assert card.locator(".mail-text .slot-ref").inner_text() == first.inner_text() + " / " + second.inner_text()


def test_a_text_slot_takes_typing(today):
    page, _, _ = today
    slot = "【需要你：预算上限 — date not agreed】"
    card = _scene(page, "Our ceiling is " + slot + ".", [{"slot": slot, "kind": "text"}])
    card.locator(".mail-choices .owner-slot input").click()
    page.keyboard.type("12,000 AUD")
    assert card.locator(".mail-text .slot-ref").inner_text() == "12,000 AUD"


def test_the_slot_words_show_once_in_the_card(today):
    # A real card showed one pending choice three times: in the letter, on the row below, and in "还有 1 处要选：…".
    page, _, _ = today
    card = _scene(page, "Hi Ines,\n\n" + YES_SLOT + "\n\nAvery", [{"slot": YES_SLOT, "kind": "yes_no"}], lang="zh")
    assert card.inner_text().count(WORDS) == 1
    assert card.locator(".mail-text .slot-ref").inner_text() == "待选"
    assert card.locator(".choose-hint").inner_text() == "还有 1 处要选"


def test_full_screen_draws_the_same_yes_no_buttons(today):
    page, _, _ = today
    card = _scene(page, "Hi Ines,\n\n" + YES_SLOT + "\n\nAvery", [{"slot": YES_SLOT, "kind": "yes_no"}], lang="zh")
    card.locator(".mail-write").click()
    dialog = page.locator("dialog.writer[open]")
    dialog.locator(".writer-choices").get_by_role("button", name="不是", exact=True).click()
    assert "No." in dialog.locator(".writer-body").inner_text() and "【" not in dialog.locator(".writer-body").inner_text()


def test_on_a_phone_the_choices_fit_without_sideways_scroll(today):
    page, _, _ = today
    spec = {"slot": TIME_SLOT, "kind": "time", "proposed": "2026-11-24T14:00"}
    card = _scene(page, "Would " + TIME_SLOT + " suit you?", [spec], lang="zh", width=390)
    assert card.locator(".mail-choices .owner-slot").get_by_role("button").count() >= 3
    assert page.evaluate("() => document.documentElement.scrollWidth", isolated_context=False) <= 390
