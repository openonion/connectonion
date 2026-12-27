"""A quote off by a slip is corrected; other words go to the auditor; the fact beside them stays (#2836)."""
import json
import re

import pytest

from connectonion.rem import quote_check, runner
from connectonion.rem.config import default_config, prepare
from connectonion.rem.files import Notebook

MAIL = "Hi,\nWe can deliver the first\n> batch on 12 December, and Tess Ward\nwill sign for it.\nBest."


@pytest.mark.parametrize("quote,original,fixed", [
    ("We can delivr the first batch", MAIL, "We can deliver the first batch"),
    ("Tess Wards will sign for it,", MAIL, "Tess Ward will sign for it,"),
    ("we can delivr … will sing for it", MAIL, "We can deliver the first batch"[:14] + " … will sign for it"),
    ("我们月底可以交第一批货物", "收到。我们月底能交第一\n批货物，谢谢。", "我们月底能交第一批货物"),
])
def test_a_slip_takes_the_originals_words(quote, original, fixed):
    assert quote_check.slip(quote, original) == fixed


@pytest.mark.parametrize("quote,original", [
    ("deliver on 13 December", MAIL.replace("the first\n> batch ", "")),          # another day
    ("我们可以在月底交货的", "我们不可以在月底交货的"),                                   # the opposite
    ("五号可以交第一批货物", "六号可以交第一批货物"),                                     # a number in words
    ("they will not ship it today", "they will now ship it today"),
    ("fine", "find"),                                                             # too short to tell
    ("The invoice was paid last week", MAIL),
    ("send the plan by noon", "send the plans by noon, or send the plan-B by noon"),  # two candidates
])
def test_what_changes_the_meaning_or_is_unclear_is_not_settled_by_code(quote, original):
    assert quote_check.slip(quote, original) == ""


def _row(quote, line=None, original=MAIL):
    return {"quote": quote, "line": line or f"- Delivery is 12 December with Tess Ward: “{quote}” [1]",
            "originals": {"gmail:a": original}}


def _page(row):
    return f"# Avery\n\n## History\n{row['line']}\n\n## Sources\n- [1] gmail:a\n"


def test_the_same_thing_in_other_words_becomes_the_originals_words():
    row = _row("第一批 12 月 12 日交货")
    text, refused, changed = quote_check.settle(_page(row), [row], [
        {"quote": "第一批 12 月 12 日交货", "same": True, "original": "We can deliver the first batch on 12 December", "reason": ""}])
    assert "Tess Ward: “We can deliver the first batch on 12 December” [1]" in text and not refused
    assert changed[0]["source"] == "gmail:a"


def test_words_the_auditor_made_up_are_not_quoted_but_the_sentence_stays():
    row = _row("the first batch comes on 12 December")
    text, refused, changed = quote_check.settle(_page(row), [row], [
        {"quote": row["quote"], "same": True, "original": "Batch one ships on the twelfth", "reason": ""}])
    assert "Tess Ward: the first batch comes on 12 December [1]" in text and not refused
    assert changed[0]["now"] == ""


def test_a_different_or_unanswered_quote_is_refused_with_its_reason():
    row, other = _row("delivery slips to January"), _row("nobody will sign for it")
    _, refused, _ = quote_check.settle(_page(row), [row, other], [
        {"quote": row["quote"], "same": False, "original": "", "reason": "The mail says 12 December."}])
    assert [(r["judged"], r["reason"]) for r in refused] == [(True, "The mail says 12 December."), (False, "")]


def test_a_repair_that_drops_a_supported_date_or_name_is_named():
    facts = quote_check.supported_facts([_row("delivery slips to January")])
    assert {fact["fact"] for fact in facts} == {"12", "December", "Tess", "Ward"}
    kept = "# Avery\n\n## History\n- Tess Ward signs for the batch on 2026-12-12. [1]\n"
    assert not quote_check.lost_facts(facts, kept)
    lost = quote_check.lost_facts(facts, "# Avery\n\n## History\n- A delivery is planned. [1]\n")
    assert {fact["fact"] for fact in lost} == {"12", "December", "Tess", "Ward"}
    assert not quote_check.lost_facts(facts, "# Avery\n", ["Delivery is 12 December with Tess Ward"])


def _investigate(tmp_path, monkeypatch, write, audit):
    """One person page through the real review: `write` answers writer turns, `audit` the auditor."""
    prepare(tmp_path)
    book = Notebook(tmp_path)
    record = "people/avery.md"
    book.write(record, "# Avery\n\n## Facts\n- Email: Unknown\n\n## History\n- Unknown — not investigated yet\n\n"
                       "## Sources\n- (none yet)\n\nInvestigation: mapped 2026-12-01 · not investigated yet\n")
    old, turns, audits = book.read(record), [], []

    def run(directory, prompt, config, stage):
        path = next(iter(re.findall(r"(?:page is the file|existing page at) (.+?candidate.md)", prompt)))
        turns.append(prompt)
        from pathlib import Path
        Path(path).write_text(write(old, len(turns)), encoding="utf-8")
        return {"usage": {"input_tokens": 100}}

    def claim(workspace, prompt, config, stage):
        audits.append(prompt)
        return {"result": json.dumps(audit(prompt)), "usage": {"input_tokens": 10}}

    monkeypatch.setattr(runner, "run_task", run)
    monkeypatch.setattr(runner, "run_claim_task", claim)
    items = [{"role": "page", "record": record, "text": old}, {"source": "gmail:a", "text": MAIL}]
    result = runner.run_stage(book, items, default_config(), stage="investigate")
    return book.read(record), result, turns, audits


def _candidate(line):
    return lambda old, turn: (old.replace("# Avery\n", "# Avery\n\nAvery arranges the delivery. [1]\n", 1)
                              .replace("- Unknown — not investigated yet", line(turn) if callable(line) else line)
                              .replace("- (none yet)", "- [1] gmail:a"))


def test_a_slip_costs_no_repair_and_the_run_says_what_changed(tmp_path, monkeypatch):
    page, result, turns, audits = _investigate(
        tmp_path, monkeypatch,
        _candidate("- 2026-12-12: Delivery on 12 December: “We can delivr the first batch” [1]"),
        lambda prompt: {"verdict": "PASS", "findings": [], "quotes": []})
    assert "“We can deliver the first batch” [1]" in page
    assert len(turns) == 1 and "quotes_to_judge" not in audits[0]
    assert result["quotes"]["corrected"][0]["quote"] == "We can delivr the first batch"


def test_other_words_are_judged_in_the_audit_the_page_gets_anyway(tmp_path, monkeypatch):
    said = "They promise batch one for the 12th"

    def audit(prompt):
        assert "quotes_to_judge" in prompt and said in prompt
        return {"verdict": "PASS", "findings": [], "quotes": [
            {"quote": said, "same": True, "original": "We can deliver the first batch on 12 December", "reason": "same"}]}
    page, result, turns, audits = _investigate(
        tmp_path, monkeypatch, _candidate(f"- 2026-12-12: Delivery on 12 December: “{said}” [1]"), audit)
    assert "Delivery on 12 December: “We can deliver the first batch on 12 December” [1]" in page
    assert (len(turns), len(audits)) == (1, 1)


def test_a_repair_may_not_take_the_supported_date_with_the_quote(tmp_path, monkeypatch):
    lines = {1: "- 2026-12-12: Tess Ward takes delivery on 12 December: “we will be late again” [1]",
             2: "- A delivery is planned. [1]",
             3: "- 2026-12-12: Tess Ward takes delivery on 12 December. [1]"}

    def audit(prompt):
        return {"verdict": "PASS", "findings": [], "quotes": [
            {"quote": "we will be late again", "same": False, "original": "", "reason": "Nothing says late."}]}
    page, result, turns, _ = _investigate(tmp_path, monkeypatch, _candidate(lambda turn: lines[turn]), audit)
    assert "Tess Ward takes delivery on 12 December. [1]" in page and "late again" not in page
    assert "Nothing says late." in turns[1] and "Repair lost what its source supports: Tess" in turns[2]
    assert result["quotes"]["dropped"][0]["quote"] == "we will be late again"


def test_an_ignored_refusal_costs_the_quote_not_the_date(tmp_path, monkeypatch):
    line = "- 2026-12-12: Tess Ward takes delivery on 12 December: “we will be late again” [1]"
    page, result, turns, _ = _investigate(
        tmp_path, monkeypatch, _candidate(line), lambda prompt: {"verdict": "PASS", "findings": [], "quotes": [
            {"quote": "we will be late again", "same": False, "original": "", "reason": "Nothing says late."}]})
    assert "Tess Ward takes delivery on 12 December [1]" in page and "late again" not in page
    assert result["quotes"]["dropped"] == [
        {"quote": "we will be late again", "line": line, "reason": "Nothing says late."}]


def _summary(decisions):
    return {"result": json.dumps({"sessions": [{"id": "s1", "title": "Plan", "summary": "Planned it.", "tags": [],
                                                "outcome": "done", "decisions": decisions, "followups": []}]}),
            "usage": {"input_tokens": 100}}


def _session(tmp_path, monkeypatch, replies):
    from connectonion.rem import sessions
    prepare(tmp_path)
    row = {"key": "codex:1", "turns": 1, "project": "atlas", "agent": "Codex", "date": "2026-12-01", "reply": "Done.",
           "artifacts": [], "messages": [{"time": "09:12", "text": "Use the cheaper region and keep it until June."}]}
    prompts = []

    def run(workdir, prompt, config, stage):
        prompts.append(prompt)
        return replies[len(prompts) - 1]
    return sessions._summary_batch(tmp_path, [row], default_config(), run), prompts


def test_a_session_decision_one_character_off_is_kept(tmp_path, monkeypatch):
    result, prompts = _session(tmp_path, monkeypatch, [_summary([{"time": "09:12", "quote": "Use the cheapr region"}])])
    assert result["summaries"][0]["decisions"] == [{"time": "09:12", "quote": "Use the cheaper region"}]
    assert len(prompts) == 1 and result["dropped"] == []


def test_a_session_decision_in_other_words_is_judged_once_and_a_drop_says_why(tmp_path, monkeypatch):
    result, prompts = _session(tmp_path, monkeypatch, [
        _summary([{"time": "09:12", "quote": "Pick the low-cost region"}, {"time": "09:12", "quote": "Stop in May"}]),
        {"result": json.dumps({"verdict": "PASS", "findings": [], "quotes": [
            {"quote": "Pick the low-cost region", "same": True, "original": "Use the cheaper region", "reason": ""},
            {"quote": "Stop in May", "same": False, "original": "", "reason": "They said June."}]}),
         "usage": {"input_tokens": 5}}])
    assert result["summaries"][0]["decisions"] == [{"time": "09:12", "quote": "Use the cheaper region"}]
    assert result["dropped"] == [{"session": "codex:1", "quote": "Stop in May", "reason": "They said June."}]
    assert len(prompts) == 2 and result["usage"]["input_tokens"] == 105


def test_the_worker_is_asked_once_about_a_decision_that_matches_nothing(tmp_path, monkeypatch):
    from connectonion.rem import native_round, sessions
    prepare(tmp_path)
    prepared = {"rows": [{"key": "codex:1", "turns": 1, "messages": [{"time": "09:12", "text": "Use the cheaper region."}]}],
                "candidate": str(tmp_path / "candidate.json")}
    monkeypatch.setattr(sessions, "prepare_summaries", lambda *a: {"entries": []})
    monkeypatch.setattr(sessions, "summary_additions", lambda *a: {})
    monkeypatch.setattr(native_round, "_commit", lambda root, task, plan, result: result)
    task = {"handler": "sessions", "task": prepared}
    answer = _summary([{"time": "09:12", "quote": "Stop in May"}])
    with pytest.raises(runner.RunFailed, match="Stop in May"):
        native_round.check_task(tmp_path, task, answer)
    result = native_round.check_task(tmp_path, task, answer)
    assert result["quotes"]["dropped"][0]["quote"] == "Stop in May"


@pytest.mark.parametrize("quote, original, whole", [
    ("The rule is:", "The rule is: never deploy on Friday, ok?", "The rule is: never deploy on Friday"),
    ("Order", "Order:\n- staging first\n- then production", "Order: - staging first"),
    ("改成这样", "改成这样：先发测试版，再发正式版。", "改成这样：先发测试版"),
    ("Use the cheaper reg", "Use the cheaper region for staging. Then ship.", "Use the cheaper region for staging"),
    ("Plan", "Plan: 1. ship 1.9.9 from notes.md; 2. rest", "Plan: 1. ship 1.9.9 from notes.md"),
])
def test_a_decision_that_is_only_a_lead_in_or_a_cut_word_is_carried_on(quote, original, whole):
    assert quote_check.whole_clause(quote, original) == whole


@pytest.mark.parametrize("quote, original", [
    ("Use the cheaper region.", "Use the cheaper region, then ship."),
    ("Use the cheaper region", "Use the cheaper region how do you think"),   # dictated, and whole as it is
    ("先发测试版", "先发测试版就行"),
    ("Rule", "Rule: red. Rule: blue."),                                      # two ways to go on
    ("Rule", "Rule: go " + "and on " * 60 + "."),                            # no end in reach
    ("Let us stop:", "Let us stop:"),
])
def test_a_decision_that_is_whole_or_unclear_stays_as_quoted(quote, original):
    assert quote_check.whole_clause(quote, original) == quote


def test_a_session_decision_cut_at_its_lead_in_says_what_was_decided(tmp_path, monkeypatch):
    result, prompts = _session(tmp_path, monkeypatch, [_summary([{"time": "09:12", "quote": "Use the cheaper reg"}])])
    assert result["summaries"][0]["decisions"][0]["quote"] == "Use the cheaper region and keep it until June"
    assert len(prompts) == 1 and result["dropped"] == []


@pytest.mark.parametrize("first,second,minute,expected", [
    ("publish", "wait", "09:12", "The plan is"),
    ("wait", "publish", "09:12", "The plan is"),
    ("wait", "wait", "09:12", "The plan is: wait"),
    ("wait", "publish", "09:13", "The plan is: wait"),
])
def test_only_expand_a_decision_when_its_sources_agree(first, second, minute, expected):
    from connectonion.rem.sessions import _validated_summary

    value = dict(title="Release", summary="Choose a plan", decisions=[{"time": "09:12", "quote": "The plan is"}])
    row = {"key": "preview", "turns": 2, "messages": [
        {"time": "09:12", "text": f"The plan is: {first}."},
        {"time": minute, "text": f"The plan is: {second}."},
    ]}
    summary, dropped = _validated_summary(value, row)
    assert not dropped
    assert summary["decisions"] == [{"time": "09:12", "quote": expected}]
