"""`co project share`: who may read a project, who decides that, and what they get to read. Made-up data only."""
import copy
import json
from datetime import datetime, timedelta, timezone

import pytest

from connectonion.network.trust import access, flow, nodes, record
from connectonion.network.trust.judge import Verdict, policies
from connectonion.rem import approvals, project_form, project_log, project_share, project_state
from connectonion.rem.files import Notebook, RemError

PROJECT = "projects/harbour-search.md"
FERN = "people/fern.md"


def no_trust(question):
    raise AssertionError("the Trust Agent has nothing to go by here")


def undecided(question):
    return Verdict("ask", basis="no policy says anything about it")


@pytest.fixture
def root(tmp_path):
    book = Notebook(tmp_path)
    for name in ("Fern", "Quinn"):
        book.write(f"people/{name.lower()}.md", f"# {name}\n")
        nodes.ensure(tmp_path, f"people/{name.lower()}", {"kind": "person"})
    project_log.put(tmp_path, copy.deepcopy(project_form.schema()["examples"][0]))
    return tmp_path


def update(root, **sent):
    project_log.put(root, {"project": PROJECT, "at": "2026-12-20T08:00:00Z", "who": "codex", "text": "More.", **sent})


def share(root, who=FERN, trust=undecided):
    return project_share.share(root, PROJECT, who, trust=trust)


def card(root):
    return next(item for item in approvals.outcomes(root, rows=(), prepared=()) if item["kind"] == "flow")


def owner_says(root, yes):
    done = approvals.approve(root, [card(root)["id"]]) if yes else approvals.decline(root, [card(root)["id"]])
    assert done["results"][0]["status"] == ("done" if yes else "cancelled")


# ------------------------------------------------------------- who decides

def test_the_owner_is_asked_once_and_his_yes_takes_effect_at_once(root):
    first = share(root)
    assert first["shared"] is False and "To Do" in first["waiting"] and "they_see" not in first
    assert share(root)["waiting"] == first["waiting"] and len(flow.pending(root)) == 1
    assert card(root)["what"] == ["Harbour search"] and card(root)["to_names"] == ["Fern"]
    assert project_share.readers(root, PROJECT) == []
    owner_says(root, True)
    assert project_share.readers(root, PROJECT) == [FERN]
    after = share(root, trust=no_trust)
    assert after["shared"] and after["because"] == "the owner said yes" and after["they_see"]["name"] == "Harbour search"
    assert project_state.show(root, PROJECT)["shared_with"] == [FERN]


def test_a_no_stands_until_it_is_cleared(root):
    share(root)
    owner_says(root, False)
    with pytest.raises(RemError, match="the owner said no on .*--stop"):
        share(root, trust=no_trust)
    assert flow.pending(root) == []
    project_share.stop(root, PROJECT, FERN)
    assert "waiting" in share(root)


def test_a_question_nobody_answered_can_be_asked_again(root):
    share(root)
    flow.expire(root, datetime.now(timezone.utc) + timedelta(hours=25))
    assert project_share.readers(root, PROJECT) == []
    assert "waiting" in share(root) and len(flow.pending(root)) == 1


def test_the_trust_agent_can_say_yes_from_a_policy_and_the_owner_sees_nothing(root):
    asked = []
    done = share(root, trust=lambda question: asked.append(question) or Verdict(
        "answered", "Yes", 'policy.md: "Fern may read every search project"', by="policy"))
    assert asked == ['May people/fern read projects/harbour-search, "Harbour search"?']
    assert done["shared"] and "Fern may read every search project" in done["because"] and flow.pending(root) == []
    assert nodes.index(root)["nodes"]["projects/harbour-search"]["open"][0]["by"] == "agent"


@pytest.mark.parametrize("verdict", [Verdict("refused", basis="policy.md: \"Nobody outside\""),
                                     Verdict("answered", "No", "policy.md: \"Nobody outside\"", by="policy")])
def test_the_trust_agents_no_is_a_no_and_leaves_no_question(root, verdict):
    with pytest.raises(RemError, match="the Trust Agent said no.*Nobody outside"):
        share(root, trust=lambda question: verdict)
    assert flow.pending(root) == [] and project_share.readers(root, PROJECT) == []


def test_a_never_line_or_a_block_refuses_without_asking_anyone(root):
    nodes.set_never(root, "people/fern", "harbour search")
    with pytest.raises(RemError, match="Not shared: never to people/fern"):
        share(root, trust=no_trust)
    nodes.set_level(root, "people/quinn", "blocked")
    with pytest.raises(RemError, match="people/quinn is blocked"):
        share(root, "people/quinn.md", trust=no_trust)
    assert flow.pending(root) == []


def test_a_block_after_the_yes_ends_the_access(root):
    share(root)
    owner_says(root, True)
    nodes.set_level(root, "people/fern", "blocked")
    with pytest.raises(RemError, match="is blocked"):
        share(root, trust=no_trust)


def test_someone_without_a_policy_is_the_owners_to_decide(root):
    Notebook(root).write("people/noor.md", "# Noor\n")
    assert "waiting" in share(root, "people/noor.md", trust=no_trust)


def test_stop_takes_the_access_away_and_withdraws_a_waiting_question(root):
    share(root)
    assert project_share.stop(root, PROJECT, FERN)["shared"] is False
    assert flow.pending(root) == []
    share(root)
    owner_says(root, True)
    project_share.stop(root, PROJECT, FERN)
    assert project_share.readers(root, PROJECT) == [] and "shared_with" not in project_state.show(root, PROJECT)
    assert "waiting" in share(root)


# ------------------------------------------------------------- the policy file

def test_a_line_written_by_hand_opens_nothing(root):
    share(root)
    owner_says(root, True)
    file = root / "projects/harbour-search.policy.md"
    kept = file.read_text(encoding="utf-8")
    project_share.stop(root, PROJECT, FERN)
    file.write_text(kept, encoding="utf-8")           # the old line, with its old evidence
    compiled = nodes.compile(root)
    assert compiled["nodes"]["projects/harbour-search"]["open"] == []
    assert [row["entry"] for row in compiled["problems"]] == ["people/fern"]
    file.write_text(kept.replace("people/fern", "people/quinn"), encoding="utf-8")
    assert nodes.compile(root)["nodes"]["projects/harbour-search"]["open"] == []


def test_a_yes_to_one_reply_about_the_project_is_not_access_to_it(root):
    what = [{"title": "Harbour search", "page": PROJECT, "level": "personal"}]
    asked = flow.should_flow(root, what, ["people/fern"], "gmail")
    row = flow.answer(root, asked.id, True)
    with pytest.raises(ValueError, match="nobody said yes"):
        access.grant(root, "projects/harbour-search", "people/fern")
    nodes._edit(root, "projects/harbour-search", lambda config: config.update(
        flow={"open": [{"topic": "people/fern", "evidence": row["id"]}]}))
    assert nodes.compile(root)["nodes"]["projects/harbour-search"]["open"] == []


def test_access_leaves_the_public_choice_and_her_own_topics_alone(root):
    nodes.set_public(root, "projects/harbour-search", "auto")
    share(root)
    owner_says(root, True)
    compiled = nodes.index(root)["nodes"]
    assert compiled["projects/harbour-search"]["public"]["mode"] == "auto" and compiled["people/fern"]["open"] == []


def test_the_trust_agent_reads_an_entry_as_access_and_not_as_leave_to_send(root):
    share(root)
    owner_says(root, True)
    shown = dict(policies("careful", "", root, "Is the harbour search ready?"))
    assert shown["projects/harbour-search.policy.md"] == "- people/fern: may read this project"


# ------------------------------------------------------------- what they may read

def test_the_view_leaves_out_what_is_not_theirs(root):
    update(root, at="2026-12-20T09:00:00Z", text="The agency's fee went up.", level="sensitive",
           set={"summary": "Over budget."}, tasks=[{"title": "Argue about the fee", "owner": "people/mara.md", "due": "unknown"}])
    update(root, at="2026-12-20T10:00:00Z", text="Quinn left the team.")
    nodes.set_never(root, "people/fern", "quinn")
    nodes.compile(root)
    seen, left_out = project_share.view(root, PROJECT, "people/fern")
    text = json.dumps(seen)
    for hidden in ("fee", "budget", "Quinn", "file:", "devices/", "/Users/", "mail:", "decisions/", "principles/"):
        assert hidden not in text, hidden
    assert "summary" not in seen and seen["goal"] and seen["tasks"] and seen["readings"] and left_out
    assert {"name": "Screenshots", "kind": "folder", "local": True} in seen["resources"]
    assert all(set(task) <= {"title", "status", "owner", "due", "blocked"} for task in seen["tasks"])


def test_nothing_left_out_says_nothing(root):
    assert project_share.view(root, PROJECT, "people/fern")[1] == ""


@pytest.mark.parametrize("who, says", [
    ("bots/coding.md", "--with takes one page"), ("people/a/b.md", "--with takes one page"), ("fern", "--with takes one page"),
    ("people/fren.md", "Did you mean people/fern.md"), ("orgs/nobody.md", "co rem search --in orgs")])
def test_the_reader_has_to_be_someone_rem_knows(root, who, says):
    with pytest.raises(RemError) as refused:
        share(root, who, trust=no_trust)
    assert says in str(refused.value)
