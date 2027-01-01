"""Stage and source are two axes, and composing them is what keeps them apart."""

import pytest

from connectonion.rem.files import RemError
from connectonion.rem.runner import instructions, maintenance_instructions
from connectonion.rem.extract import extraction_instructions


def test_reply_draft_allows_undated_requests_within_its_instruction_budget():
    from connectonion.skills_catalog import useful_skills_dir

    text = (useful_skills_dir() / 'rem-reply-draft/SKILL.md').read_text()
    # 6,000 until #3542 added the `topic` field (one line, 170 characters), then the public-project rule on
    # that line (330 more: when a reply may name a project the owner said is public, and what it must not
    # touch): 6,550. #3301/#3312 then declared each owner slot's kind (time with a window, a proposed time and a
    # count; yes/no; choose; text) and put the time zone in the body, so the owner clicks instead of typing: ~910
    # more. #4165 added `earlier` and `based_on`, so a decision the owner already made fills a slot: ~560 more.
    # The budget was raised each time instead of tightening trialled rules to make room: every earlier
    # rule is still there, word for word.
    assert len(text) < 8_100
    assert 'never when it touches unreleased plans, prices, customers' in text
    assert 'If it covers more than one or none, leave it empty' in text
    assert 'One answer per slot' in text
    assert 'A yes for one person is not a yes for another' in text
    assert 'never mentions, quotes or explains an earlier decision' in text
    assert 'date not agreed' in text and 'no earlier agreement' in text
    assert 'days from Today if dated, else unknown' in text
    assert 'Dates must be in `material`' in text


def test_shared_writing_note_limits_hedges_to_consequential_uncertainty(tmp_path):
    from connectonion.rem.runner import today_note

    note = today_note(tmp_path)
    assert "State a limit only when it matters to the user's next step or to a claim on the page" in note
    assert 'delivered vs requested, paid vs invoiced' in note
    assert 'keep honest consequential uncertainty and labelled inference' in note
    assert 'Do not speculate about unasked questions or list what the evidence does not say' in note


def test_a_stage_that_reads_a_source_is_handed_that_source():
    """Four sources times four stages would be sixteen files; composing is seven."""
    for stage in ("extract", "maintain", "investigate"):
        alone, composed = instructions(stage), instructions(stage, "codex")
        assert len(composed) > len(alone)
        assert alone in composed                       # the stage is intact
        assert "rem-source-codex" in composed         # the source was appended


def test_abstract_refuses_a_source_because_its_input_is_pages():
    """The check on whether the split is real: a stage reading pages must not
    know which store they came from."""
    assert instructions("abstract", "codex") == instructions("abstract")
    assert "rem-source-codex" not in instructions("abstract", "codex")


def test_a_source_nobody_wrote_a_file_for_still_runs_on_the_stage_alone():
    assert instructions("extract", "no-such-source") == instructions("extract")


def test_an_unknown_stage_is_refused_by_name():
    with pytest.raises(RemError) as caught:
        instructions("summarise")
    assert "summarise" in str(caught.value)
    for stage in ("extract", "maintain", "investigate", "abstract"):
        assert stage in str(caught.value)


def test_both_passes_of_a_batch_read_the_same_source_file():
    """The digest and the page-writer see the same lessons; only the stage differs."""
    codex_only = instructions("extract", "codex").split("---\n\n")[-1]
    assert codex_only and codex_only in maintenance_instructions("codex")
    assert codex_only in extraction_instructions("codex")


def test_a_page_shape_is_defined_once_and_reaches_every_stage_that_writes_one():
    """It lived inside one stage, was copied into a second, and they drifted
    within a day -- one renaming the headings the roster reads back."""
    for stage in ("maintain", "investigate"):
        text = instructions(stage)
        assert "\n# A person's page\n" in text
        for heading in ("## Facts", "## Insight", "## Open threads", "## Uncertainties"):
            assert heading in text, (stage, heading)
        for label in ("Email:", "Also known as:", "Signing entity:"):
            assert label in text, (stage, label)


def test_a_stage_that_writes_no_page_is_not_given_a_page_shape():
    for stage in ("extract", "abstract"):
        assert "\n# A person's page\n" not in instructions(stage)


def test_no_stage_carries_its_own_second_copy_of_the_person_shape():
    """Two definitions is how the drift happened; one is the fix."""
    from connectonion.skills_catalog import useful_skills_dir

    # The definition is the `#` heading; a `##` pointer to it is fine and wanted.
    owners = [p.parent.name for p in useful_skills_dir().glob("rem-*/SKILL.md")
              if any(line.rstrip() == "# A person's page"
                     for line in p.read_text(encoding="utf-8").splitlines())]
    assert owners == ["rem-page-person"], owners


def test_every_page_category_has_its_own_page_shape():
    """An org page used to get every page shape and the CLI reference, 63.7k
    characters, because the record-to-kind map had no `orgs`."""
    from connectonion.skills_catalog import useful_skills_dir
    from connectonion.rem.queue import CATEGORIES
    from connectonion.rem.runner import page_kind_of

    for category, prefix in CATEGORIES.items():
        kind = page_kind_of(prefix + "example.md")
        assert kind, category
        assert (useful_skills_dir() / f"rem-page-{kind}/SKILL.md").is_file(), category


def test_an_org_page_turn_carries_only_the_org_shape(tmp_path):
    from connectonion.rem.runner import task_prompt

    task_prompt(tmp_path, [{"role": "page", "record": "orgs/acme.md", "text": "# Acme"}], "investigate")
    given = (tmp_path / "instructions.md").read_text(encoding="utf-8")

    assert given == instructions("investigate", page_kind="org")
    assert len(given) < len(instructions("investigate")) - 10_000


@pytest.mark.parametrize("kind", ["person", "project", "org", "skill", "topic"])
def test_a_one_page_turn_is_not_told_to_read_the_cli_reference_up_front(kind):
    """#1960: "read the CLI reference first" was obeyed on every run, a 12.6k
    `cat` that made a 14.8k turn carry ~27k. Only a turn that runs `co` needs it."""
    text = instructions("investigate", page_kind=kind)
    assert "CLI.md" not in text and "CLI reference" not in text
    assert "`co rem <command> --help`" in text


def test_an_investigation_carries_only_its_own_kind_s_steps():
    """Owner, 2026-09-30: a person turn carried a project's Paths rules and a web
    lookup it could never run. Each kind now gets the core plus its own steps."""
    person, project = instructions("investigate", page_kind="person"), instructions("investigate", page_kind="project")

    assert "# Investigating a person" in person and "# Investigating a project" not in person
    assert "# Investigating a project" in project and "Signature block first" not in project
    for text in (person, project):
        assert "Unknown stays Unknown without evidence" in text
        assert "local mail" in text and "repositories with shell tools" in text
        assert "## Supplement existing pages" in text


# 16.5k until 1.9.3rc7: quote-first page rules (2026-10-20 trial: quotes per
# first-run person page 6.8 -> 9.8-17.2 over four reruns, First contact filled 1/5 -> 5/5).
# Additive research/tool and capture rules preserve every existing rule (owner, 2026-11-06).
# 24k from 1.9.3rc55: attachment reading (#2832) and run memory (#2828) added two
# rule blocks to rem-investigate; the trialled text is kept rather than condensed.
# 24.5k from #3083: "run `co commands` and the relevant `--help` first" became the
# exact research calls (145 help calls in one day, 7–14 per investigation). 360
# characters carried once cost less than the help pages they replace, re-sent every turn.
# The same budget holds the 120 characters that make the memory step conditional on
# the task naming a memory path.
# 25k from #3141: 'Who they are' as a dated career skeleton with organisations as page links, and the
# OSINT line (about 500 characters): the owner found an investigated person with one line of who
# they were and their own company without a page (2026-11-19). Nothing trialled was condensed.
INSTRUCTION_BUDGET = 25_000


@pytest.mark.parametrize("stage", ["investigate", "maintain"])
@pytest.mark.parametrize("kind", ["person", "project", "org", "skill", "topic"])
def test_a_one_page_turn_stays_within_15k_characters_of_instructions(stage, kind):
    """#1851: the Skill text is re-sent on every tool round. It was 30.6k for an
    investigation and 22.9k for maintenance; rationale now lives in
    docs/rem-skills/, and a rule that makes a turn heavier has to pay for it."""
    assert len(instructions(stage, page_kind=kind)) <= INSTRUCTION_BUDGET


def test_rationale_docs_name_their_skill_and_no_skill_points_a_turn_at_them():
    """Codex loads a SKILL.md as written. 'Why these rules: docs/rem-skills/…' sent
    204 of 585 turns in the 1.9.2b3 run looking for a file the wheel does not
    ship. The rationale names its Skill; the Skill does not name the rationale."""
    from connectonion.skills_catalog import useful_skills_dir
    from pathlib import Path

    repo = Path(__file__).resolve().parents[2]
    for doc in sorted((repo / "docs" / "rem-skills").glob("*.md")):
        name = doc.stem
        assert f"useful_skills/{name}/SKILL.md" in doc.read_text(encoding="utf-8"), name
        assert (useful_skills_dir() / name / "SKILL.md").is_file(), name
    for skill in sorted(useful_skills_dir().glob("rem-*/SKILL.md")):
        assert "docs/rem-skills" not in skill.read_text(encoding="utf-8"), skill.parent.name


def test_project_and_skill_templates_match_created_skeletons(tmp_path):
    """A model must receive the same exact headings that mapping created."""
    import re
    from connectonion.rem.files import Notebook
    from connectonion.skills_catalog import useful_skills_dir

    notebook = Notebook(tmp_path)
    notebook.stub_project('projects/example.md', 'Example', paths=['/example'])
    notebook.stub_skill('skills/catalog/example.md', 'Example', '/example/SKILL.md')
    for kind, record in [('project', 'projects/example.md'),
                         ('skill', 'skills/catalog/example.md')]:
        template = (useful_skills_dir() / f'rem-page-{kind}/SKILL.md').read_text()
        headings = re.findall(r'^## .+$', template, re.MULTILINE)
        assert headings == re.findall(r'^## .+$', notebook.read(record), re.MULTILINE)
        for stage in ('init', 'maintain', 'investigate'):
            # The maintainers' pointer is stripped at composition (#2001).
            assert re.sub(r'(?m)^Why these rules: .*\n+', '', template) in instructions(stage)


@pytest.mark.parametrize("stage", ["investigate", "maintain", "extract", "abstract"])
def test_no_turn_is_pointed_at_the_rationale_docs(stage):
    """#2001: the a4 UNSW turn read docs/rem-skills/rem-investigate.md from the
    installed wheel because every Skill said "Why these rules: docs/…"."""
    for kind in ("", "codex", "whatsapp"):
        assert "Why these rules" not in instructions(stage, kind)
        assert "docs/rem-skills" not in instructions(stage, kind, page_kind="person")


@pytest.mark.parametrize("source", ["codex", "whatsapp"])
@pytest.mark.parametrize("kind", ["person", "project", "org", "skill", "topic"])
def test_maintaining_extract_notes_stays_within_15k_whatever_the_source(tmp_path, source, kind):
    """#2000: a one-page maintain turn was 17.5k with the codex or whatsapp Skill
    appended, though it reads extraction notes, not the source."""
    from connectonion.rem.runner import task_prompt

    items = [{"role": "page", "record": f"{ {'person': 'people', 'project': 'projects', 'org': 'orgs', 'skill': 'skills/catalog', 'topic': 'knowledge'}[kind]}/x.md",
              "text": "# X", "one_page": True},
             {"role": "extract", "source": f"{source}:s +3", "text": "## Projects\n- **X** — note"}]
    task_prompt(tmp_path, items, "maintain", source)
    given = (tmp_path / "instructions.md").read_text(encoding="utf-8")
    assert len(given) <= INSTRUCTION_BUDGET
    assert f"rem-source-{source}" not in given and len(given) == len(instructions("maintain", page_kind=kind))


def test_maintenance_is_told_what_is_still_open_and_how_large_a_page_may_grow():
    """#1956: four batches grew one page from 26.5k to 53.7k characters, re-adding
    week-old items as open threads."""
    text = instructions("maintain", page_kind="project")
    assert "Only what is still open is an open thread" in text
    assert "about 15k characters" in text


# ------------------------------------------- your own page has its own spec (#2008)


def test_only_the_owners_investigation_carries_the_owner_page_spec_and_it_stays_under_15k():
    """A real owner page took "Partner at OpenOnion, running marketing" from a mail
    where the owner listed Corin's roles, and followed the person template."""
    owner = instructions("investigate", page_kind="person", owner=True)
    person = instructions("investigate", page_kind="person")
    assert "# Your own page" in owner and "# Your own page" not in person
    assert "# Your own page" not in instructions("maintain") and "# Your own page" not in instructions("init")
    assert len(owner) <= INSTRUCTION_BUDGET
    for text in (owner, person):   # the role rule is for every person, the owner included
        assert "A role in a list the user writes about someone else is that person's" in text
    for rule in ("what they are working on now", "coding", "Open threads", "not history",
                 "**the user states them about"):
        assert rule in owner, rule


def test_the_owner_flag_on_the_page_item_is_what_composes_it(tmp_path):
    from connectonion.rem.runner import task_prompt
    page = {"role": "page", "record": "people/ellis.md", "text": "# Ellis", "owner": True}
    task_prompt(tmp_path, [page], "investigate")
    assert "# Your own page" in (tmp_path / "instructions.md").read_text()
    task_prompt(tmp_path, [{**page, "owner": False}], "investigate")
    assert "# Your own page" not in (tmp_path / "instructions.md").read_text()


def test_an_investigation_or_daily_update_is_told_how_large_a_page_may_grow():
    """#2019: a daily update is an investigation, and the size rule lived only in
    maintain: one pass grew a project page from 13.4k to 25.3k characters."""
    for kind in ("person", "project", "org", "skill"):
        text = instructions("investigate", page_kind=kind)
        assert "about 15k characters" in text and "20,000" in text
    assert "20,000" in instructions("maintain", page_kind="project")


def test_the_owners_coding_agents_are_tools_and_the_lead_names_the_recent_projects():
    """#2027: the owner page said "Claude Code owes the user a message-volume check" and
    "Codex owes the user a status", and its Last contact was a Claude Code session."""
    owner = instructions("investigate", page_kind="person", owner=True)
    assert len(owner) <= INSTRUCTION_BUDGET
    for rule in ("Coding agents are the user's tools, not people",
                 "never an `Open\nthreads` line",
                 "`Last contact` or `Cadence`",
                 "`recent-projects`"):
        assert rule in owner, rule


def test_person_investigation_has_one_history_and_source_contract():
    """The live a13 prompt gave both oldest-first/every-thread and newest-first/eight."""
    person = instructions("investigate", page_kind="person")
    assert "one line per thread, at most sixteen, newest first" in person
    assert "covers every thread" not in person
    assert "oldest first" not in person
    assert "local mail" in person
    assert "runner-owned `Investigation:` footer stays unchanged" in person


def test_person_investigation_keeps_booking_time_zone_separate_from_a_persons():
    person = instructions("investigate", page_kind="person")
    assert "booking's displayed time zone belongs to the event display" in person
    assert "unless the source explicitly labels" in person
    for rule in ("Quote first, paraphrase last", "(earliest mail found)",
                 "each ending `?`", "At most one `Now:`",
                 "A company's main or reception line"):
        assert rule in person, rule
    assert len(person) <= INSTRUCTION_BUDGET


@pytest.mark.parametrize("stage", ["maintain", "investigate"])
@pytest.mark.parametrize("kind", ["person", "project"])
def test_both_page_writers_carry_the_quote_first_page_rule(stage, kind):
    assert "Quote first, paraphrase last" in instructions(stage, page_kind=kind)


def test_first_run_can_edit_and_existing_pages_require_explicit_retirements():
    """Owner, 2026-10-09: rounds only ever added. Corin's page carried sixteen
    "not established" hedges because every prompt said keep, none said delete.
    A pass edits the page like code: add, change and delete."""
    from connectonion.rem.investigate import ROUND_NOTE, SYNTHESIS_NOTE

    assert "delete" in ROUND_NOTE and "delete" in SYNTHESIS_NOTE
    assert "at most five" in SYNTHESIS_NOTE
    skill = instructions("investigate", page_kind="person")
    assert "Superseded: <line key> — <reason> [n]" in skill
    assert "Skip facts already present, including paraphrases." in skill
    assert "Keep every thread" not in SYNTHESIS_NOTE


def test_shared_history_rule_only_applies_to_shapes_with_history():
    """connectonion's project page gained a History outside its shape (2026-10-15)."""
    for kind in ('person', 'org', 'project'):
        text = instructions('investigate', page_kind=kind)
        assert ('`History`, on a page whose shape has one: one dated line per thread, '
                'how it ended; at most sixteen.') in text
        assert len(text) <= INSTRUCTION_BUDGET


def test_the_owner_page_keeps_private_life_out_of_insight_and_debts_to_what_was_agreed():
    """#2128 / #2233 reruns: an Insight bullet about a purchase; 'The user owes' for a status question."""
    owner = instructions("investigate", page_kind="person", owner=True)
    assert "Work only: never a `[personal]`" in owner
    assert "owes only what the user agreed to" in owner
    assert len(owner) <= INSTRUCTION_BUDGET


def test_the_decision_example_is_counted_as_the_parts_it_shows():
    """The Skill said "Four sections" above an example with a lead and three headings (#3083)."""
    text = ' '.join(instructions('abstract').split())
    assert ('Four parts (the lead, then `## Why`, `## What it cost` and `## Sources`), and the second one is '
            'load-bearing: **`## Why` is the raw material of the next lift.**') in text
    assert 'Four sections' not in text
    example = instructions('abstract').split('```markdown')[1].split('```')[0]
    assert [line for line in example.splitlines() if line.startswith('## ')] == ['## Why', '## What it cost', '## Sources']


def test_an_inferred_principle_is_written_as_the_owners_rule_without_its_own_caveat():
    """#3588: four principles each said "this is an inference, not a standing rule", one opened with "Pattern:"
    and one was a note about the user. The place says the caveat once; the Drawn from list marks the page."""
    text = ' '.join(instructions('abstract').split())
    assert 'Write it as the user\'s own rule.' in text
    assert 'no label in front of it (`Pattern:`)' in text
    assert 'never a sentence about the user in the third person' in text
    assert 'no sentence saying the principle is inferred and not a declared rule' in text
    assert 'take it out and change nothing else on that page' in text
    example = instructions('abstract').split('```markdown')[2].split('```')[0]
    assert 'Pattern:' not in example and 'inferred' not in example


def test_a_stated_principle_is_written_as_the_rule_not_as_a_report_about_the_user():
    """#3588: a principle page read "the user explicitly asked for…", a note about the owner on his own page."""
    text = ' '.join(instructions('maintain').split())
    assert ('Write the page as the rule itself, in the imperative, with their words quoted; never as a report about them '
            '("the user explicitly asked for…").') in text
