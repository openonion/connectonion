"""Principles as a place (#3588): what a principle rests on, when it was seen, and one caveat for the place.

Invented pages only. The functions are the reader's own, run in Node.
"""

import json
import re

from connectonion.rem.reader import TEMPLATE
from tests.unit.test_rem_reader import _run_reader_js

INFERRED = """Pattern: Three times the report disagreed with what the system did.

Drawn from:
- [Tick](../decisions/tick.md): the calendar lied.
- [Login](../decisions/login.md): the status lied.
- [Gone](../decisions/gone.md): the page was removed.

Reach for it when a check says it is fine.
"""
STATED = """Ship previews without asking. [1]

## Sources
- [1] codex:s9:4 — 2026-03-02
"""
RECORDS = [
    {"path": "principles/measure.md", "category": "principles", "body": INFERRED},
    {"path": "principles/previews.md", "category": "principles", "body": STATED},
    {"path": "decisions/tick.md", "category": "decisions", "body": "Use a tick. [1]\n\n## Sources\n- [1] codex:s1:12 — originating page: `sessions/a.md`.\n"},
    {"path": "decisions/login.md", "category": "decisions", "body": "Read the credential. [1] [2]\n\n## Sources\n- [1] gmail:m1 — 2026-02-20\n- [2] codex:s2:3 — x\n"},
    {"path": "decisions/other.md", "category": "decisions", "body": "Unrelated. [1]\n\n## Sources\n- [1] gmail:m7 — 2025-01-01\n"},
]
CONTEXT = {"codex:s1:12": {"time": "2026-01-05T09:00:00Z"}, "codex:s2:3": {"time": "2026-02-11T09:00:00Z"}}


def run(expression, language="en"):
    page = TEMPLATE.read_text()
    functions = "\n".join(re.search(r"function " + name + r"\(.*?\n\}", page, re.S).group(0) for name in [
        "entryParse", "entryNumbers", "entryModel", "sourceId", "resolve", "entryDays", "principleFacts", "principleLead",
        "pageLinks", "principleDecisions", "principleStandingParts", "principleStanding", "principlesNote", "linkWords", "entryT"])
    setup = f"""
const REM = {{ records: {json.dumps(RECORDS)}, source_context: {json.dumps(CONTEXT)}, as_of: "2026-06-01T00:00:00Z" }};
const ENTRY_ZH = {{}};
const STATEMENT_CATEGORIES = ["decisions", "knowledge", "principles"];
const pageName = r => r.title || r.path;
const byPath = path => REM.records.find(r => r.path === path);
const entryOf = r => entryModel(r.body);
const splitTrailers = text => ({{ sources: "" }});
const calendarDay = iso => String(iso).slice(0, 10);
const fmtDate = day => day;
const inCategory = c => REM.records.filter(r => r.category === c);
uiLanguage = {json.dumps(language)};
"""
    return _run_reader_js(functions + setup + "console.log(JSON.stringify(" + expression + "));")


def test_an_inferred_principle_counts_the_decisions_it_names_and_dates_itself_by_their_evidence():
    facts = run('principleFacts(byPath("principles/measure.md"))')
    # Three are named (one page is gone and still counts as named); the dates are the cited decisions' evidence,
    # the session's own time when the source line carries none. The unrelated decision's 2025 date is not used.
    assert facts == {"inferred": True, "count": 3, "first": "2026-01-05", "last": "2026-02-20"}


def test_a_principle_the_owner_stated_is_dated_by_its_own_source_and_is_not_called_inferred():
    assert run('principleFacts(byPath("principles/previews.md"))') == {"inferred": False, "count": 0, "first": "2026-03-02", "last": "2026-03-02"}


def test_the_standing_line_says_how_many_decisions_and_first_and_last_seen_never_the_extraction_date():
    assert run('principleStanding(byPath("principles/measure.md"))') == "From 3 decisions · first seen 2026-01-05 · last seen 2026-02-20"
    assert run('principleStanding(byPath("principles/previews.md"))') == "You said this yourself · 2026-03-02"


def test_the_label_before_the_reason_is_not_printed():
    assert run('principleLead("Pattern: Three times the report disagreed.")') == "Three times the report disagreed."
    assert run('principleLead("模式：三次报告都与实际不符。")') == "三次报告都与实际不符。"
    assert run('principleLead("Patterns of use matter.")') == "Patterns of use matter."
    assert run('principleLead("Pattern: three times it lied.")') == "Three times it lied."


def test_the_place_says_once_how_many_decisions_were_read_how_many_passed_and_that_they_are_inferred():
    note = run("principlesNote()")
    assert note == ("REM read 3 decisions. 1 reason came back in three or more of them: inferred from what you decided, "
                    "not a rule you declared. 1 you said yourself.")


def test_a_link_to_a_statement_page_reads_in_the_readers_language_when_its_text_is_the_pages_own_title():
    target = '{category: "decisions", title: "用心跳而不是日历", title_original: "Tick"}'
    assert run(f'linkWords({target}, "Tick")') == "用心跳而不是日历"
    # Words the writer chose for the link are the writer's; a person's name is never swapped.
    assert run(f'linkWords({target}, "the tick decision")') == "the tick decision"
    assert run('linkWords({category: "people", title: "王", title_original: "Wang"}, "Wang")') == "Wang"
    assert run('linkWords(null, "Tick")') == "Tick"


def test_a_translated_page_still_names_its_decisions_so_it_is_not_called_the_owners_own_words():
    """Real notebook, 2026-12-01: under a Chinese UI every inferred principle read "你自己说过的" and the place said
    "另有 4 条是你自己说过的", because the translation writes the label as 依据： and only "Drawn from:" was known."""
    for label in ("依据：", "出自：", "**依据：**", "## 依据", "### 依据：", "## Drawn from", "Drawn from:"):
        body = INFERRED.replace("Drawn from:", label)
        facts = run(f'principleFacts({{path: "principles/measure.md", category: "principles", body: {json.dumps(body)}}})')
        assert facts["inferred"] is True and facts["count"] == 3, label
    # A sentence that merely ends with a colon is not the label.
    plain = INFERRED.replace("Drawn from:", "For example:")
    assert run(f'principleFacts({{path: "principles/measure.md", category: "principles", body: {json.dumps(plain)}}})')["inferred"] is False
