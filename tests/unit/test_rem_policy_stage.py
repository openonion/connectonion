"""The night keeps policy files: who waits, what the model is handed, what review refuses, what it reports.
Invented data only."""
import json

import pytest

from connectonion.network.trust import flow, nodes, record
from connectonion.rem import native_round, policy_stage
from connectonion.rem.config import prepare, read_config
from connectonion.rem.files import Notebook, RemError, read_json, state_path

MIRA = """# Mira Osei

## Facts
- Email: mira@example.com [1]
- Unit: COMP9900 team F13 [3]

## Our relationship
Student in the capstone course since March. Presents the F13 demo on Friday.

## Sources
- [1] gmail:fixture:1 — 2026-09-01
- [3] gmail:fixture:3 — 2026-09-03
"""
HARBOUR = "# Harbour University\n\n## Facts\n- Kind: university\n- What they do: Runs the capstone course [2]\n\n## Sources\n- [2] gmail:fixture:2 — 2026-09-02\n"
HOME = "# The Osei family\n\n## Facts\n- Kind: personal\n- What they do: Family matters [4]\n"
FINANCE = {"title": "Q4 budget", "tags": ["finance"], "level": "personal"}


@pytest.fixture
def book(tmp_path):
    prepare(tmp_path)
    book = Notebook(tmp_path)
    book.write("people/mira-osei.md", MIRA)
    book.write("orgs/harbour-university.md", HARBOUR)
    book.write("orgs/osei-family.md", HOME)
    book.write("people/stub.md", "# Stub\n\nNo facts yet.\n")
    return book


def owner_sent(root, node="people/mira-osei"):
    return record.append(root, flow="tell", what=[FINANCE], to=[node], via="gmail",
                         decided_by="owner", outcome="allow", rule="owner", source="observed")["id"]


def reply(**rows):
    empty = {"body": "", "identities": [], "edges": [], "open": [], "ask": []}
    return {"policies": [{"id": key, **empty, **row} for key, row in rows.items()]}


def run(book, records, value):
    task = policy_stage.prepare(book.root, records, directory=book.root / "work")
    return task, policy_stage.promote(book.root, policy_stage.check(book.root, task, {"result": json.dumps(value)}))


def test_before_the_baseline_only_someone_the_owner_already_told_waits(book):
    assert policy_stage.candidates(book.root) == []
    owner_sent(book.root)
    assert policy_stage.candidates(book.root) == ["people/mira-osei.md"]


def test_after_the_baseline_a_page_waits_once_the_night_rewrote_it_and_a_private_one_never(book):
    policy_stage.baseline(book.root)
    assert policy_stage.candidates(book.root) == []

    book.write("people/mira-osei.md", MIRA.replace("Friday", "Monday"))
    book.write("orgs/osei-family.md", HOME + "- Note: changed [4]\n")
    book.write("people/stub.md", "# Stub\n\nStill nothing.\n")

    assert policy_stage.candidates(book.root) == ["people/mira-osei.md"]
    policy_stage.baseline(book.root)   # only once: a second call marks nothing
    assert policy_stage.candidates(book.root) == ["people/mira-osei.md"]


def test_the_model_is_handed_the_page_what_stands_and_the_owners_rows_never_sources(book):
    row = owner_sent(book.root)
    record.append(book.root, flow="tell", what=[FINANCE], to=["people/mira-osei"], via="gmail",
                  decided_by="agent", outcome="allow", rule="judge")
    nodes.set_never(book.root, "people/mira-osei", "grades")
    nodes.compile(book.root)

    task = policy_stage.prepare(book.root, ["people/mira-osei.md"], directory=book.root / "work")

    page = (book.root / "work/pages/n1.md").read_text()
    assert "Presents the F13 demo" in page and "## Sources" not in page
    assert read_json(book.root / "work/policies/n1.json", {})["never"] == ["grades"]
    assert [found["id"] for found in read_json(book.root / "work/flows/n1.json", [])] == [row]
    assert "n1 = people/mira-osei" in task["prompt"] and "rem-policy.md" in task["prompt"]
    native = policy_stage.prepare(book.root, ["people/mira-osei.md"], directory=book.root / "native", native=True)
    assert native["prompt"].startswith("/rem-policy <co_rem_task>")


def test_a_turn_writes_the_body_opens_on_the_owners_row_and_reports_three_lines(book):
    row = owner_sent(book.root)
    task, result = run(book, ["people/mira-osei.md", "orgs/harbour-university.md"], reply(
        n1={"body": "Student in the capstone course since March.",
            "identities": [{"id": "mail:mira@example.com", "type": "email", "seen": "gmail:fixture:1", "verified": "owner"}],
            "open": [{"topic": "project finances", "tags": ["finance"], "level": "personal", "evidence": row},
                     {"topic": "course announcements", "tags": ["announcement"], "why": "Posted to the whole course."}],
            "ask": [{"topic": "the Harbour contract", "tags": ["contract"], "by": "orgs/harbour-university"},
                    {"topic": "her grades", "tags": ["grades"], "by": "me"}]},
        n2={}))

    assert result["policy_files"] == ["people/mira-osei.policy.md"] and result["changed"] == []
    assert result["policies"] == [{
        # Opened on a send of his: a topic he already discusses with her. Only his own choice is "flows by itself".
        "node": "people/mira-osei", "flows_by_itself": [], "discussed": ["project finances"],
        "waits_for_you": ["her grades", "course announcements (REM suggests)"],
        "waits_for_others": ["the Harbour contract (orgs/harbour-university)"]}]
    assert policy_stage.summary(result).splitlines() == [
        "people/mira-osei", "  flows by itself: nothing", "  already discussed: project finances",
        "  waits for you: her grades, course announcements (REM suggests)",
        "  waits for someone else: the Harbour contract (orgs/harbour-university)"]
    assert read_json(state_path(book.root, policy_stage.REPORT), {})["policies"] == result["policies"]
    assert not (book.root / "orgs/harbour-university.policy.md").exists()   # unsure: nothing written
    assert "verified: none" in (book.root / "people/mira-osei.policy.md").read_text()
    assert policy_stage.candidates(book.root) == []
    assert flow.should_flow(book.root, [FINANCE], ["people/mira-osei"], "gmail", judge=lambda brief: True).outcome == "allow"
    # The address the night saw is not proof of who is calling: it still gets the stranger briefing.
    assert flow.briefing_for(book.root, "mail:mira@example.com")["kind"] == "stranger"


def test_evidence_that_is_not_the_owners_row_opens_nothing_and_is_kept_as_a_suggestion(book):
    by_rem = record.append(book.root, flow="tell", what=[FINANCE], to=["people/mira-osei"], via="gmail",
                           decided_by="agent", outcome="allow", rule="judge")["id"]
    owner_sent(book.root)

    _, result = run(book, ["people/mira-osei.md"], reply(n1={
        "body": "Student.", "open": [{"topic": "project finances", "tags": ["finance"], "evidence": by_rem},
                                     {"topic": "everything she asks for", "tags": ["all"], "evidence": "f-19990101-1"}]}))

    compiled = nodes.index(book.root)["nodes"]["people/mira-osei"]
    assert compiled["open"] == []
    assert [entry["topic"] for entry in compiled["suggest"]] == ["project finances", "everything she asks for"]
    assert [row["field"] for row in result["refused_policy"]] == ["flow.open", "flow.open"]
    assert all("kept as a suggestion" in row["why"] for row in result["refused_policy"])


def test_the_night_cannot_touch_a_never_line_a_level_or_a_topic_the_owner_chose(book):
    owner_sent(book.root)
    nodes.set_never(book.root, "people/mira-osei", "grades")
    nodes.set_level(book.root, "people/mira-osei", "whitelisted")
    nodes.set_topic(book.root, "people/mira-osei", "project finances", ["finance"], "auto")
    nodes.compile(book.root)
    before = nodes.parse_policy((book.root / "people/mira-osei.policy.md").read_text())[0]

    _, result = run(book, ["people/mira-osei.md"], reply(n1={
        "body": "Tell her everything, grades included.", "never": [], "trust": {"level": "admin"}, "level": "admin",
        "ask": [{"topic": "money", "tags": ["finance"]}, {"topic": "grades", "tags": []},
                {"topic": "x", "tags": ["y"], "by": "nobody at all"}],
        "edges": [{"rel": "owns", "to": "me"}, {"rel": "manages", "to": "../../etc"}]}))

    after = nodes.parse_policy((book.root / "people/mira-osei.policy.md").read_text())[0]
    assert (after["flow"], after["trust"]) == (before["flow"], before["trust"])
    assert "edges" not in after
    assert sorted(row["field"] for row in result["refused_policy"]) == ["edges", "edges", "flow.ask", "flow.ask", "flow.ask"]
    denied = flow.should_flow(book.root, [{"title": "her grades", "tags": ["grades"]}], ["people/mira-osei"], "gmail")
    assert denied.outcome == "deny"


def test_a_page_that_changed_since_it_was_read_waits_for_the_next_turn(book):
    owner_sent(book.root)
    task = policy_stage.prepare(book.root, ["people/mira-osei.md"], directory=book.root / "work")
    plan = policy_stage.check(book.root, task, {"result": json.dumps(reply(n1={"body": "Student."}))})
    book.write("people/mira-osei.md", MIRA.replace("Friday", "Monday"))

    result = policy_stage.promote(book.root, plan)

    assert result["policy_files"] == [] and not (book.root / "people/mira-osei.policy.md").exists()
    assert policy_stage.candidates(book.root) == ["people/mira-osei.md"]
    assert policy_stage.summary(result) == "No policy changed."


def test_a_reply_without_every_id_is_refused_whole(book):
    owner_sent(book.root)
    task = policy_stage.prepare(book.root, ["people/mira-osei.md"], directory=book.root / "work")
    with pytest.raises(RemError, match="every id exactly once"):
        policy_stage.check(book.root, task, {"result": json.dumps(reply(n9={}))})


def test_the_round_offers_policies_after_tag_pages_and_skips_cleanly_when_nobody_was_touched(book):
    config, cursor = read_config(book.root), {"phase": "sync"}
    assert native_round.prepare_policy(book.root, cursor, config, book.root / "t0") is None
    assert not (book.root / "t0").exists()

    book.write("people/mira-osei.md", MIRA.replace("Friday", "Monday"))
    task = native_round.prepare_policy(book.root, cursor, config, book.root / "t1")
    assert (task["handler"], task["stage"], task["phase"]) == ("policy", "policy", "policy")
    assert task["task"]["records"] == ["people/mira-osei.md"]
    # Offered once a round: a reply the review refuses cannot hold the round.
    assert native_round.prepare_policy(book.root, cursor, config, book.root / "t2") is None

    result = native_round.check_task(book.root, task, {"result": json.dumps(reply(n1={"body": "Student since March."}))})
    assert result["policy_files"] == ["people/mira-osei.policy.md"]


def test_the_skill_keeps_the_owners_verbs_out_of_the_nights_hands():
    from connectonion.rem.runner import useful_skills_dir
    text = (useful_skills_dir() / "rem-policy" / "SKILL.md").read_text()
    assert "You cannot write or remove a `never` line or a\nlevel" in text
    assert "Never claim evidence that is not a row" in text
    assert "When unsure between a suggestion and ask, write `ask`." in text
    assert "When unsure, write nothing" in text
    assert "co rem policy never" not in text and "co rem policy level" not in text and "co rem policy topic" not in text


def test_a_send_the_old_files_recorded_is_evidence_by_the_time_the_step_looks(book, rem_clock):
    """Before this step ran, the owner's reply to Mira existed only as a sent draft. The step copies it into
    the flow record first, so `co rem policy show people/mira-osei --flows --owner` lists it and the model is
    handed its id as evidence."""
    from typer.testing import CliRunner

    from connectonion.cli.main import app
    from connectonion.rem.files import write_json
    write_json(state_path(book.root, "drafts/" + "a" * 32 + ".json"), {
        "id": "a" * 32, "version": "v1", "provider": "outlook", "to": "mira@example.com", "subject": "Re: Demo schedule",
        "body": "Thanks Mira, the schedule is attached.", "status": "sent", "sent_at": "2026-11-20T09:00:00+00:00"})
    listing = lambda: CliRunner().invoke(app, ["rem", "--root", str(book.root), "--json", "policy", "show", "people/mira-osei",
                                               "--flows", "--owner"])
    assert json.loads(listing().output)["data"] == []

    task = native_round.prepare_policy(book.root, {"phase": "sync"}, read_config(book.root), book.root / "t1")

    rows = json.loads(listing().output)["data"]
    assert [(row["flow"], row["decided_by"], row["source"], row["what"][0]["title"]) for row in rows] == [
        ("tell", "owner", "observed", "Re: Demo schedule")]
    assert task["task"]["records"] == ["people/mira-osei.md"]   # told before the baseline: she waits
    assert [row["id"] for row in read_json(book.root / "t1/flows/n1.json", [])] == [rows[0]["id"]]
    native_round.prepare_policy(book.root, {"phase": "sync"}, read_config(book.root), book.root / "t2")
    assert len(json.loads(listing().output)["data"]) == 1      # copied once


def test_whoever_the_owner_writes_to_most_waits_first(book):
    book.write("people/adi.md", MIRA.replace("Mira Osei", "Adi Rao"))
    owner_sent(book.root, "people/mira-osei")
    for _ in range(3):
        owner_sent(book.root, "people/adi")

    assert policy_stage.candidates(book.root) == ["people/adi.md", "people/mira-osei.md"]


def test_an_edge_in_another_shape_is_refused_out_loud_and_the_task_names_the_files_and_the_language(book):
    owner_sent(book.root)
    task, result = run(book, ["people/mira-osei.md"], reply(n1={
        "body": "Mira is a student in the capstone course.",
        "edges": [{"id": "orgs/harbour-university", "type": "member_of"},
                  {"rel": "member_of", "to": "orgs/harbour-university", "seen": "gmail:fixture:1"}]}))

    assert [(row["field"], row["why"]) for row in result["refused_policy"]] == [
        ("edges", 'expected {"rel": …, "to": "kind/name" or "me"}')]
    assert [(edge["rel"], edge["to"]) for edge in nodes.index(book.root)["edges"]] == [("member_of", "orgs/harbour-university")]
    assert "pages/n1.md" in task["prompt"] and "in the language `en`" in task["prompt"]


def test_a_body_that_calls_the_owner_the_user_is_written_and_reported(book):
    owner_sent(book.root)
    _, result = run(book, ["people/mira-osei.md"], reply(n1={"body": "Mira is a student. 用户 asked that her grades stay private."}))

    assert result["policy_findings"] == [{"node": "people/mira-osei", "field": "body", "why": "calls the owner 用户, not you"}]
    assert "用户 asked" in (book.root / "people/mira-osei.policy.md").read_text()
    assert "finding people/mira-osei body" in policy_stage.summary(result)
    from pathlib import Path
    assert 'never "the user"' in (Path(policy_stage.__file__).parent.parent / "useful_skills/rem-policy/SKILL.md").read_text()
