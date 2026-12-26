"""只看公开 has a rule for every place, a turn marked in its words is covered at 遮敏感, counts agree, one item is one curtain (#3586).

The notebook only ever marks what is *not* public ([personal], [sensitive]). So before this, a place whose rows nobody
labelled (Today, People, Keys, Devices, Sessions) was drawn in full at 只看公开, the level the menu offers "for sharing
your screen". The rule now: a place that is about the owner's own people, open items, keys, machines or sessions has
nothing anyone marked public, so when 只看公开 is chosen it is closed and says how many things it holds. Everything
here is invented.
"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fixtures"))

PERSON = "people/odalys-brennick-3586aa01.md"
ORG = "orgs/tarnwick-works-3586bb02.md"
RAW = "sessions/codex-3586-raw.md"
LEVELLED = "sessions/codex-3586-levelled.md"
MARKED = "sessions/codex-3586-marked.md"
SOURCES = "\n## Sources\n- [1] gmail:fixture:9 — 2026-09-01\n"
# One open item whose sentence carries three labelled clauses: it used to draw three bars.
ITEM = ("- **Tarnwick deposit** — the user has not sent the vellacourt deposit [sensitive], the marrowby invoice [sensitive] "
        "or the quenby address [sensitive]; with the user since {day} [1].\n")
CLOSED = ["", "view=open", "c=people", "c=keys", "c=devices", "c=sessions", "r=" + PERSON.replace("/", "%2F"), "r=" + RAW.replace("/", "%2F")]


def _notebook(root):
    from rem_reader_notebook import build

    from connectonion.rem.files import Notebook
    now = datetime.now(timezone.utc)
    build(root, now)
    book = Notebook(root)
    book.write(PERSON, "# Odalys Brennick\n\n## Facts\n- Email: odalys@tarnwick.test [1]\n\n## Open threads\n" + ITEM.format(day=(now - timedelta(days=5)).date().isoformat()) + SOURCES)
    book.write(ORG, "# Tarnwick Works\n\n## Facts\n- Kind: company [1]\n\n## Notes\n- Tarnwick prints the harbour maps. [1]\n" + SOURCES)
    book.write(RAW, "# Raw session\n\n## Facts\n- Date: 2026-09-30\n- Agent: Codex\n- Project: scratch\n- Folder: /work/scratch\n"
               "- Session: codex-3586-raw\n- Turns: 1\n\n## What you typed\n### 09:12\n> ship 40 crates to 12 Fennimore Lane, total 9,400\n\n"
               "## Final reply\n> Done.\n\n## Sources\n- codex:fixture:1\n")
    book.write(MARKED, "# Marked session\n\n## Facts\n- Date: 2026-09-28\n- Agent: Codex\n- Project: scratch\n- Folder: /work/scratch\n"
               "- Session: codex-3586-marked\n- Turns: 2\n\n## What you typed\n### 07:01\n> tidy the changelog\n"
               "### 07:05\n> ship 40 crates to 12 Fennimore Lane [sensitive]\n\n## Final reply\n> Done.\n\n## Sources\n- codex:fixture:4\n- codex:fixture:5\n")
    book.write(LEVELLED, "# Levelled session\n\n## Facts\n- Date: 2026-09-29\n- Agent: Codex\n- Project: scratch\n- Folder: /work/scratch\n"
               "- Session: codex-3586-levelled\n- Turns: 2\n\n## What you typed\n### 08:01 [sensitive]\n> the dunmorrow payout\n"
               "### 08:05\n> tidy the release notes\n\n## Final reply\n> Done.\n\n## Sources\n- codex:fixture:2\n- codex:fixture:3\n")
    return root


@pytest.fixture
def page(tmp_path, monkeypatch):
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        pytest.skip(f"playwright unavailable: {exc}")
    from connectonion.rem import reader
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    path = tmp_path / "owner.html"
    path.write_text(reader.render(_notebook(tmp_path / "rem"), live=False, local=True), encoding="utf-8")
    with sync_playwright() as pw:
        browser = None
        for options in ({}, {"channel": "chrome"}):
            try:
                browser = pw.chromium.launch(headless=True, **options)
                break
            except Exception:
                continue
        if browser is None:
            pytest.skip("headless browser unavailable")
        tab = browser.new_page(viewport={"width": 1280, "height": 800})
        errors = []
        tab.on("pageerror", lambda error: errors.append(str(error)))
        tab.goto(path.as_uri())
        tab.wait_for_selector("#main")
        tab.wait_for_function("typeof setPrivacy === 'function' && !!REM")
        yield tab
        assert not errors, errors
        browser.close()


def _go(page, fragment, level=None, **options):
    page.evaluate("""([fragment, level, options]) => { if (level) setPrivacy(level, { save: false, ...options }); location.hash = fragment; render(); }""",
                  [fragment, level, options])
    page.wait_for_timeout(200)


def _main(page):
    return page.locator("#main").inner_text()


def test_choosing_public_only_closes_every_place_about_the_owners_people_items_keys_machines_and_sessions(page):
    for fragment in CLOSED:
        _go(page, fragment, "all")
        full = _main(page)
        _go(page, fragment, "public")
        assert page.locator("#main .public-gate").count() == 1, fragment
        shown = _main(page)
        assert len(shown) < 200 and (len(full) < 400 or len(shown) < len(full)), (fragment, len(full), len(shown))
        for word in ("Odalys", "vellacourt", "Fennimore", "tarnwick.test"):
            assert word not in shown, (fragment, word)
    # A list place says how many things it holds; the count is the list's own.
    _go(page, "c=people", "public")
    people = page.evaluate("inCategory('people').length")
    assert str(people) in page.locator(".public-gate-n").inner_text()
    assert "Odalys" not in page.title()
    # A closed page's title does not name the person either.
    _go(page, "r=" + PERSON.replace("/", "%2F"))
    assert "Odalys" not in page.title()


def test_a_closed_place_is_not_reachable_through_search_and_other_places_still_draw(page):
    _go(page, "q=Odalys", "all")
    assert "Odalys" in _main(page)
    _go(page, "q=Odalys", "public")
    assert page.locator(f'#main a[href="#r={PERSON.replace("/", "%2F")}"]').count() == 0
    _go(page, "r=" + ORG.replace("/", "%2F"), "public")
    assert page.locator("#main .public-gate").count() == 0
    assert "harbour maps" in _main(page)


def test_the_way_back_is_one_tap_and_a_reader_that_only_started_at_public_keeps_its_places(page):
    _go(page, "c=people", "public")
    page.locator(".public-gate-back").click()
    page.wait_for_timeout(200)
    assert page.evaluate("privacyLevel") == "cover"
    assert "Odalys" in _main(page)
    # A remote reader starts at Public only without anyone choosing it: labelled passages are out, places stay.
    _go(page, "c=people", "public", started=True)
    assert page.locator("#main .public-gate").count() == 0
    assert "Odalys" in _main(page)
    _go(page, "r=" + PERSON.replace("/", "%2F"), "public", started=True)
    assert "vellacourt" not in _main(page)


def test_one_item_with_three_covered_passages_is_one_control_and_one_tap_shows_all_of_it(page):
    # A Waiting row on a real notebook covers its sentence, its hand-off line and its snippet separately: three to
    # five bars for one item. The row here is built the way the list builds one, a part covered before it is attached.
    _go(page, "view=open", "cover")
    page.evaluate("""() => {
      const part = (cls, words) => { const s = document.createElement('span'); s.className = cls + ' private'; s.dataset.level = 'sensitive'; s.textContent = words; return s; };
      const snip = part('bau-snip', 'the quenby address');
      applyPrivacy(snip);                                   // covered on its own, before it has a row
      const li = document.createElement('li');
      li.id = 'probe-3586';
      li.append(part('what', 'the vellacourt deposit'), ' is with the user since Monday ', part('handed', 'the marrowby invoice'), snip);
      document.querySelector('#main').appendChild(li);
    }""")
    page.wait_for_timeout(150)
    row = page.evaluate("""() => { const li = document.getElementById('probe-3586'), bars = [...li.querySelectorAll('.curtain:not(.lifted)')];
      return { all: bars.length, controls: bars.filter(c => c.getAttribute('role') === 'button' && c.tabIndex === 0).length,
               quiet: bars.filter(c => c.getAttribute('aria-hidden') === 'true' && !c.hasAttribute('tabindex')).length, text: li.innerText }; }""")
    # One control for the row (#3604): each passage stays frosted in its own place, so the sentence keeps its
    # length, and only the first is a tab stop with a name; the others are drawn with it and say nothing.
    assert row == {**row, "all": 3, "controls": 1, "quiet": 2}, row
    assert "is with the user since Monday" in row["text"]      # the words between stay readable (#3536)
    assert not any(word in row["text"] for word in ("vellacourt", "marrowby", "quenby")), row
    page.locator("#probe-3586 .curtain:not(.curtain-more)").click()
    page.wait_for_timeout(100)
    after = page.evaluate("""() => { const li = document.getElementById('probe-3586');
      return { covered: li.querySelectorAll('.curtain:not(.lifted)').length, lifted: li.querySelectorAll('.curtain.lifted').length, more: li.querySelectorAll('.curtain-more').length }; }""")
    assert after == {"covered": 0, "lifted": 3, "more": 0}, after
    # The fixture's own labelled item is one control on its row too.
    drawn = page.evaluate("""() => [...document.querySelectorAll('#main li.waiting-row')].map(li => li.querySelectorAll('.curtain:not(.lifted)[role="button"]').length)""")
    assert drawn and max(drawn) == 1, drawn


def test_at_cover_a_turn_marked_in_its_own_words_is_covered_as_a_turn_marked_in_its_heading_is(page):
    def legible(words):
        return page.evaluate("""words => [...document.querySelectorAll('#main *')].some(n => [...n.childNodes].some(c =>
          c.nodeType === 3 && c.data.includes(words)) && getComputedStyle(n).color !== 'rgba(0, 0, 0, 0)' && n.getClientRects().length)""", words)
    # A mark typed inside the turn used to make it .private with no level: hidden at 只看公开, never covered at 遮敏感.
    _go(page, "r=" + MARKED.replace("/", "%2F"), "all")
    assert legible("Fennimore")
    _go(page, "r=" + MARKED.replace("/", "%2F"), "cover")
    assert not legible("Fennimore")
    assert legible("tidy the changelog")                       # the turn beside it carries no mark and stays readable
    _go(page, "r=" + LEVELLED.replace("/", "%2F"), "cover")
    assert not legible("dunmorrow") and legible("tidy the release notes")
    # A transcript nobody marked is not covered: nothing labels a turn when a session is captured (said in the docs).
    _go(page, "r=" + RAW.replace("/", "%2F"), "cover")
    assert legible("Fennimore")


def test_at_public_only_the_badge_the_tab_and_the_hidden_line_count_the_same_items(page):
    _go(page, "view=open", "all")
    # Connection tasks are the owner's own machinery and leave a public view with the labelled item.
    before = page.evaluate("threadCounts().mine - (REM.connections || []).filter(row => row.task).length")
    _go(page, "view=open", "public", started=True)
    counts = page.evaluate("""() => ({ mine: threadCounts().mine, badge: Number(document.querySelector('#nav .n.waiting')?.textContent || 0),
      rows: threadEntries().filter(e => !isDone(e) && waitingOnYou(e)).length,
      hidden: Number(document.querySelector('.bau-dir.on[data-hidden]')?.dataset.hidden || 0) })""")
    assert counts["badge"] == counts["mine"] == counts["rows"], counts
    assert counts["mine"] == before - 1, (before, counts)       # the labelled item left the list and the badge together
    assert counts["hidden"] >= 1, counts                         # and the page says a row is hidden
    assert "vellacourt" not in _main(page)
