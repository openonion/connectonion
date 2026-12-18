"""Today has one primary action per card and numbers you can act on (sprint 14, opt in).

Seen on the owner's own notebook at rc7: the side rail's «60 等对方回 / 19 可一键批准» were two big numbers with
nothing to press; the header said «5 人在等你» while the rail badge said 21; every row of a card carried eight
equal links and on a phone wrapped to two lines beside a bare «»» glyph; promises months old took the rail above
the fold; and «关于 X，有什么值得记住?» asked a question with no reason and no way to answer it. The notebook is the
invented one in tests/fixtures/rem_reader_notebook.py, served as in test_rem_today_fuse_browser.py.
"""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_rem_today_fuse_browser import DRAFT, today  # noqa: E402,F401
from test_rem_today_truth_browser import ANCIENT  # noqa: E402

pytestmark = pytest.mark.skipif(os.environ.get("CO_REM_BROWSER_TEST") != "1",
                                reason="opt in with CO_REM_BROWSER_TEST=1; requires installed Chrome")

SIZES = [(1440, 900), (390, 844)]
LIVE = "() => { REM.live = true; render(); }"

# Two outcomes the Host can send at once and one waiting for the owner to fill a gap.
OUTCOMES = r'''blocked => {
  const item = (id, kind, title, extra = {}) => ({id, kind, title, to: title, body: 'Done, thanks.', keys: [], ...extra});
  REM.live = true;
  REM.approval_outcomes = [item('a', 'handled', 'Mara Ostrowski', {blocked}), item('b', 'task', 'Tomás Reyes', {blocked}),
    item('c', 'reply', 'Ines Halvorsen', {blocked: true})];
  render();
}'''


def _phone(page, size):
    page.set_viewport_size({"width": size[0], "height": size[1]})
    page.evaluate("scrollTo(0, 0)", isolated_context=False)


@pytest.mark.parametrize("size", SIZES)
def test_the_rails_numbers_are_worded_controls(today, size):
    page, _, _ = today
    _phone(page, size)
    page.evaluate(OUTCOMES, False, isolated_context=False)
    others = page.locator("#today-others")
    batch = others.locator("#approve-all")
    assert batch.inner_text() == "Approve the 2 REM prepared"          # the two that can go; the one with a gap waits
    assert batch.evaluate("node => node.tagName") == "BUTTON"
    batch.click()
    assert page.locator("#approval-sheet").is_visible()
    assert page.locator("#approval-title").inner_text() == "Approve the 2 REM prepared"   # the sheet says the button's number
    page.keyboard.press("Escape")
    waiting = others.locator("a.waiting-more")
    assert waiting.get_attribute("href") == "#view=open"
    theirs = page.evaluate("threadCounts().theirs", isolated_context=False)
    assert waiting.inner_text() == f"See the {theirs} you are waiting on others for →"
    # Nothing that can go at once: no button at all, not a greyed one and not a zero.
    page.evaluate(OUTCOMES, True, isolated_context=False)
    assert page.locator("#approve-all").count() == 0
    assert "approve" not in others.inner_text().lower()


def _raise(page, path):
    """Open one summary row: Today's top is a list now (owner, 2026-11-29), and a row's thread and draft open beside
    it in a drawer, one at a time. A face or a row both open the same drawer, so the one already open is closed first."""
    detail = page.locator("#today-detail .qcard")
    if detail.count() and detail.get_attribute("data-path") == path:
        return detail
    if page.locator("#today-detail .qclose").count():
        page.locator("#today-detail .qclose").click()
        page.wait_for_function("() => !document.getElementById('today-detail')")
    page.locator(f'.today-row[data-path="{path}"] .today-row-open').click()
    card = page.locator("#today-detail .qcard")
    card.wait_for()
    assert card.get_attribute("data-path") == path
    return card


def _paths(page):
    return [row.get_attribute("data-path") for row in page.locator(".today-brief .today-row[data-path]").all()]


@pytest.mark.parametrize("size", SIZES)
def test_the_header_and_the_badge_say_the_same_number_and_the_people_are_a_subset_in_words(today, size):
    page, _, _ = today
    _phone(page, size)
    mine = page.evaluate("threadCounts().mine", isolated_context=False)
    people = page.locator(".deal").count()
    assert mine and people
    badge = page.locator("#nav .n.waiting" if size[0] > 640 else "#tabbar .tab .n")
    assert int(page.locator("#main .count-line .count").inner_text()) == int(badge.inner_text()) == mine
    line = page.locator("#main .count-line")
    assert line.locator(".count-words").inner_text() == "things waiting on you"
    assert line.locator(".count-words").is_visible()       # a phone says what the number counts, too
    assert "Start with" not in line.inner_text()  # the faces say where to start (#2994)


def _primaries(card):
    return card.evaluate("""card => [...card.querySelectorAll('.btn-act, .strip-lead')].filter(node => {
      const box = node.getBoundingClientRect();
      return box.width > 0 && box.height > 0;
    }).map(node => node.textContent.trim())""")


@pytest.mark.parametrize("size", SIZES)
def test_every_card_has_one_primary_and_the_three_closes_are_words_without_a_hover(today, size):
    page, _, _ = today
    _phone(page, size)
    page.evaluate(LIVE, isolated_context=False)
    page.mouse.move(1, size[1] - 1)
    rows = page.locator(".today-brief .today-row")
    assert rows.count() >= 3
    for path in _paths(page):
        card = _raise(page, path)
        page.mouse.move(1, size[1] - 1)
        assert len(_primaries(card)) == 1, (path, _primaries(card))
        line = card.locator(".qitem").first.locator(".handoff-line")
        for word in ("Mark done", "Not now", "Ignore"):
            assert line.get_by_role("button", name=word, exact=True).is_visible(), (path, word)
        # The hand-offs stay visible words (D-100); only the talk folds under a worded More, never a bare glyph.
        for word in ("Hand to Codex", "Hand to Claude"):
            assert line.get_by_role("button", name=word, exact=True).is_visible(), (path, word)
        assert line.locator(":scope > .strip-more").inner_text() == "Show more"


def test_the_reply_card_leads_with_send(today):
    page, _, _ = today
    page.evaluate(DRAFT, True, isolated_context=False)
    _phone(page, (1440, 900))
    card = _raise(page, "people/ines-halvorsen.md")
    assert _primaries(card) == ["Send"]


def test_a_row_with_nothing_else_to_do_leads_with_mark_done_in_bold(today):
    """One opens at a time now, so each row's own strip is read under the list, not all cards at once."""
    page, _, _ = today
    page.evaluate(LIVE, isolated_context=False)
    leads = []
    for path in _paths(page):
        _raise(page, path)
        leads += page.evaluate("""() => [...document.querySelectorAll('#today-detail .qcard .strip-lead')].map(node =>
          [node.textContent.trim(), Number(getComputedStyle(node).fontWeight)])""", isolated_context=False)
    assert leads and all(weight >= 600 for _, weight in leads), leads
    assert {text for text, _ in leads} <= {"Mark done", "Hand to Codex"}


def test_on_a_phone_the_closes_are_one_line_and_no_glyph_stands_alone(today):
    page, _, _ = today
    _phone(page, (390, 844))
    page.evaluate(LIVE, isolated_context=False)
    card = _raise(page, _paths(page)[0])
    line = card.locator(".qitem").first.locator(".handoff-line")
    tops = [round(button.bounding_box()["y"]) for button in line.locator(":scope > :is(.strip-done, .strip-later, .strip-ignore)").all()]
    assert len(tops) == 3 and max(tops) - min(tops) <= 4, tops            # the three closes are the first line
    codex = line.get_by_role("button", name="Hand to Codex", exact=True).bounding_box()
    assert codex["y"] > max(tops) + 10                                      # the hand-offs start the second
    assert "Hand to Codex" in line.inner_text() and "Hand to Claude" in line.inner_text()
    assert line.evaluate("line => line.scrollWidth <= line.clientWidth + 1")
    for button in card.locator(".qhead button").all():
        if button.is_visible():
            assert button.inner_text().strip(), button.get_attribute("aria-label")


# A second promise as old, on another page: closing both at once must not link them as one thread.
ANCIENT_TOO = r'''async () => {
  const r = byPath('people/mara-ostrowski.md');
  r.original = undefined;
  r.text = r.text.replace(/(^## Open threads[^\n]*\n)/mi, '$1- You owe Mara the old banner files; requested 2026-04-01, due 2026-04-03.\n');
  KNOWN.clear(); FACTS.clear(); await refreshTodayQueue(); render();
}'''


def test_long_quiet_promises_are_one_folded_line_below_the_desk_with_close_all_and_undo(today):
    page, _, answers = today
    answers["/rem/thread"] = lambda body: (200, {"state": body["state"], "keys": body["keys"]})  # the notebook keeps it
    page.evaluate(LIVE, isolated_context=False)  # a snapshot keeps no mark (#2990 review)
    page.evaluate(ANCIENT, isolated_context=False)
    page.evaluate(ANCIENT_TOO, isolated_context=False)
    stale = page.locator("#today-stale")
    assert stale.evaluate("node => node.tagName") == "DETAILS" and stale.get_attribute("open") is None
    assert stale.locator(":scope > summary").inner_text() == "2 have gone quiet for a long time · Look"
    assert page.locator(".tgrid > .side #today-stale").count() == 0          # not in the rail
    desk = page.locator(".tgrid").bounding_box()
    assert stale.bounding_box()["y"] >= desk["y"] + desk["height"]           # under the desk and its rail
    stale.locator(":scope > summary").click()
    for row in stale.locator("li").all():
        assert row.get_by_role("button").all_inner_texts() == ["Still open", "Mark done", "Not now", "Ignore", "Hand to Codex", "Hand to Claude", "Show more"]  # the Today strip (#2990)
    assert stale.get_attribute("aria-label") is None                         # its words are on screen
    stale.get_by_role("button", name="Mark all 2 done", exact=True).click()
    assert page.locator("#today-stale").count() == 0
    marks = page.evaluate("() => Object.values(threadStates).map(value => value.keys.length)", isolated_context=False)
    assert marks == [1, 1], marks                                            # two marks, never one linked thread
    page.locator("#done-notice").get_by_role("button", name="Undo", exact=True).click()
    assert page.locator("#today-stale > summary").inner_text() == "2 have gone quiet for a long time · Look"


def test_today_no_longer_asks_what_to_remember_without_a_reason(today):
    page, _, _ = today
    page.evaluate(LIVE, isolated_context=False)
    assert page.locator(".recall").count() == 0
    assert "What should you remember" not in page.locator("#main").inner_text()


def test_a_held_reply_leaves_the_count_the_badge_and_the_waiting_rows_together(today):
    page, _, _ = today
    page.evaluate(DRAFT, True, isolated_context=False)
    page.evaluate("() => { REM.drafts[0].status = 'held'; threadEntries.cached = null; render(); }", isolated_context=False)
    badge = int(page.locator("#nav .n.waiting").inner_text())
    assert int(page.locator("#main .count-line .count").inner_text()) == badge
    page.evaluate("location.hash = '#view=open'", isolated_context=False)
    open_view = page.locator(".bau-open")
    open_view.wait_for()
    assert open_view.locator("ul.threads > li").count() == badge


def test_a_refused_mark_in_close_all_keeps_undo_for_the_saved_ones_and_never_says_saved(today):
    page, calls, answers = today
    answers["/rem/thread"] = lambda body: ((400, {"error": "unknown thread"}) if "banner" in body["key"]
                                           else (200, {"state": body["state"], "keys": body["keys"]}))
    page.evaluate(LIVE, isolated_context=False)
    page.evaluate(ANCIENT, isolated_context=False)
    page.evaluate(ANCIENT_TOO, isolated_context=False)
    page.locator("#today-stale > summary").click()
    page.get_by_role("button", name="Mark all 2 done", exact=True).click()
    notice = page.locator("#done-notice")
    notice.get_by_role("button", name="Try again").wait_for()
    assert notice.get_by_role("button", name="Undo", exact=True).count() == 1
    assert "Saved in notebook" not in notice.inner_text()


def test_show_more_closes_on_escape_and_when_a_talk_is_chosen(today):
    """Since #3072 the worded More is Show more: the item's second level, with the talk's two choices in it."""
    page, _, answers = today
    answers["/rem/talk"] = [(200, {"id": "a" * 32, "agent": "codex", "state": "idle", "about": {"key": "x"}, "turns": []})] * 3
    page.evaluate(LIVE, isolated_context=False)
    _phone(page, (1440, 900))
    _raise(page, _paths(page)[0])
    row = page.locator("#today-detail .qcard .qitem").first
    row.locator(".strip-more").click()
    assert page.locator("#item-context").evaluate("node => node.open")
    page.keyboard.press("Escape")
    page.wait_for_function("() => !document.getElementById('item-context')")
    row.locator(".strip-more").click()
    page.locator('#item-context [data-talk="codex"]').click()
    # The dialog's close event (which removes it) is queued, so wait for it rather than reading the count at once.
    page.wait_for_function("() => !document.getElementById('item-context')")
    row.locator(".talk").wait_for()


def test_with_nothing_waiting_on_you_the_header_never_names_people(today):
    page, _, _ = today
    # Faces still dealt, but nothing of theirs is waiting on you: the zero branch must not name people.
    page.evaluate("() => { threadCounts = () => ({mine: 0, theirs: 0, other: 0, quiet: 0, open: 0}); render(); }", isolated_context=False)
    assert page.locator(".deal").count() > 0
    line = page.locator("#main .count-line")
    assert line.inner_text().split("\n") == ["0", "Nobody is waiting on you today."]
    assert "Start with" not in line.inner_text()


@pytest.mark.parametrize("width", [390, 1440])
def test_single_reply_has_visible_item_actions_and_outlook_mark(today, width):
    page, requests, _ = today
    page.set_viewport_size({"width": width, "height": 900})
    _phone(page, (width, 900))
    page.evaluate(DRAFT, True, isolated_context=False)
    card = _raise(page, "people/ines-halvorsen.md")
    footer = card.locator(".draft-triage")
    for name in ("Mark done", "Not now", "Ignore", "Hand to Codex", "Hand to Claude Code"):
        assert footer.get_by_role("button", name=name, exact=True).is_visible()
    closes = [footer.locator(cls).bounding_box() for cls in (".strip-done", ".strip-later", ".strip-ignore")]
    agents = [footer.locator(f'[data-agent="{agent}"]').bounding_box() for agent in ("codex", "claude")]
    context = footer.locator(".strip-more").bounding_box()
    for row in (closes, agents):
        assert len({box["y"] for box in row}) == 1
        assert all(left["x"] + left["width"] + 4 <= right["x"] for left, right in zip(row, row[1:]))
    assert max(box["y"] + box["height"] for box in closes) + 4 <= agents[0]["y"]
    assert max(box["y"] + box["height"] for box in agents) + 4 <= context["y"]
    assert footer.locator("button").evaluate_all("""nodes => nodes.every(n =>
        ['marginTop','marginBottom','marginLeft','marginRight'].every(k => parseFloat(getComputedStyle(n)[k]) >= 0))""")
    logo = card.locator(".mail-head").get_by_role("img", name="Outlook reply")
    assert logo.is_visible()
    assert "data:image/svg+xml" in logo.evaluate("el => getComputedStyle(el).backgroundImage")
    footer.get_by_role("button", name="Not now").click()
    assert all(" · " in text for text in footer.locator(".later-choice").all_inner_texts())
    footer.get_by_role("button", name="Cancel").click()
    assert footer.get_by_role("button", name="Not now").evaluate("el => el === document.activeElement")
    assert not any(path in ("/rem/draft", "/rem/task") and body for path, body in requests)
    # The list above is the index now: no ‹ 1 / 2 › pager inside the detail (owner, 2026-11-29).
    assert card.locator(".qnav").count() == 0
