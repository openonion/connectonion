"""The Tags line, the one vocabulary and how a query finds a tag (docs/cli/rem-tags.md). Invented data only."""
from connectonion.rem import tags
from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook, state_path, write_json

PERSON = """# Mira Osei

## Facts
- Email: mira@harbour.example
- Company: [Harbour University](../orgs/harbour-university.md) [1]
- Unit: COMP9900 team F13 [3]

## Insight
- Now: Presents the F13 demo on Friday [3]

## Sources
- [1] gmail:fixture:1 — 2026-09-01
- [3] gmail:fixture:3 — 2026-09-03
"""


def notebook(tmp_path):
    prepare(tmp_path)
    return Notebook(tmp_path)


def test_the_line_round_trips_with_its_citations():
    rows = [{"tag": "9900", "citation": "3"}, {"tag": "student", "citation": ""}, {"tag": "harbour-university", "citation": "1"}]
    line = tags.format_line(rows)
    assert line == "- Tags: 9900 [3], student, harbour-university [1]"
    assert tags.parse_line(line.removeprefix("- Tags: ")) == rows
    # A session page's uncited line is read by the same parser.
    assert tags.page_tags("## Facts\n- Tags: email, deploy\n") == ["email", "deploy"]


def test_the_line_is_the_last_of_facts_and_nothing_else_moves():
    tagged = tags.with_tags(PERSON, [{"tag": "9900", "citation": "3"}])
    assert "- Unit: COMP9900 team F13 [3]\n- Tags: 9900 [3]\n\n## Insight" in tagged
    assert tags.only_tags_changed(PERSON, tagged)
    assert tags.without_tags(tagged) == PERSON
    retagged = tags.with_tags(tagged, [{"tag": "student", "citation": ""}])
    assert retagged.count("- Tags:") == 1 and tags.page_tags(retagged) == ["student"]
    assert tags.with_tags(tagged, []) == PERSON
    assert not tags.only_tags_changed(PERSON, tagged.replace("Friday", "Monday"))


def test_normalise_is_the_session_rule():
    assert tags.normalise("Capstone 9900") == "capstone-9900"
    assert tags.normalise("tag:COMP9900") == "comp9900"
    assert tags.normalise("  Reader_UI!! ") == "reader-ui"


def test_aliases_label_and_slug_all_resolve_to_one_tag():
    vocabulary = {"9900": {"label": "COMP9900", "kind": "course", "aliases": ["capstone-9900"]},
                  "student": {"label": "student", "kind": "role", "aliases": []}}
    for query in ("9900", "COMP9900", "comp9900", "tag:9900", "tag:comp9900", "Capstone 9900"):
        assert tags.resolve(vocabulary, query) == "9900", query
    assert tags.resolve(vocabulary, "3900") is None
    records = [{"path": "people/mira-osei.md", "text": tags.with_tags(PERSON, [{"tag": "9900", "citation": "3"}])},
               {"path": "people/other.md", "text": "# Other\n"}]
    assert tags.matching(records, vocabulary, "tag:comp9900") == ["people/mira-osei.md"]


def test_vocabulary_merges_session_tags_and_counts_from_pages(tmp_path):
    book = notebook(tmp_path)
    write_json(state_path(tmp_path, "tags.json"), {"tags": {"9900": {"label": "COMP9900", "kind": "course", "aliases": ["comp9900"]}}})
    # Session tags join as topics; one that an alias already names is that tag, not a second one.
    write_json(state_path(tmp_path, "session-tags.json"), {"deploy": 3, "comp9900": 1})
    book.write("people/mira-osei.md", tags.with_tags(PERSON, [{"tag": "9900", "citation": "3"}]))
    book.write("sessions/2026-09-01-a.md", "# A session\n\n## Facts\n- Date: 2026-09-01\n- Tags: deploy, release\n")
    found = tags.vocabulary(tmp_path)
    assert found["9900"] == {"label": "COMP9900", "kind": "course", "aliases": ["comp9900"], "count": 1}
    assert found["deploy"] == {"label": "deploy", "kind": "topic", "aliases": [], "count": 1}
    assert found["release"]["count"] == 1 and "comp9900" not in found
    # The common roles are there from the start, so a person's role needs no new word.
    assert found["student"] == {"label": "student", "kind": "role", "aliases": [], "count": 0}
    # The session page itself is not rewritten.
    assert book.read("sessions/2026-09-01-a.md").endswith("- Tags: deploy, release\n")


def test_an_open_item_inherits_its_record_and_its_person():
    texts = {"projects/f13-demo.md": "# F13 demo\n\n## Facts\n- Tags: demo\n",
             "people/mira-osei.md": tags.with_tags(PERSON, [{"tag": "9900", "citation": "3"}, {"tag": "demo", "citation": ""}])}
    item = "You owe [Mira Osei](../people/mira-osei.md) feedback on the demo [2]"
    assert tags.item_tags(texts, "projects/f13-demo.md", item) == ["demo", "9900"]
    assert tags.item_tags(texts, "people/unknown.md", "nothing linked") == []


def test_every_organisation_page_is_an_organisation_tag(tmp_path):
    book = notebook(tmp_path)
    write_json(state_path(tmp_path, "tags.json"), {"tags": {"harbour-university": {
        "label": "harbour-university", "kind": "topic", "aliases": ["harbour-uni"]}}})
    book.write("orgs/harbour-university.md", "# Harbour University\n\n## Facts\n- Kind: university\n")
    assert tags.entries(tmp_path)["harbour-university"] == {
        "label": "Harbour University", "kind": "organisation", "aliases": ["harbour-uni"]}
    assert tags.org_links(PERSON) == ["harbour-university"]


def test_the_session_summary_reads_the_shared_vocabulary(tmp_path):
    from connectonion.rem import sessions
    notebook(tmp_path)
    write_json(state_path(tmp_path, "tags.json"), {"tags": {"9900": {"label": "COMP9900", "kind": "course", "aliases": []}}})
    write_json(state_path(tmp_path, "session-tags.json"), {"deploy": 4})
    task = sessions.prepare(tmp_path, [], {}, directory=tmp_path)
    existing = task["prompt"].split("Existing tags: ")[1].split(", ")
    assert existing[0] == "deploy" and "9900" in existing and "student" in existing


def test_where_a_person_is_reached_is_a_tag_wechat_or_mail():
    # #3687: People had a separate Source row; WeChat and Mail are tags on the person, counted like any other.
    from connectonion.rem.tags import channel_tags
    records = [
        {"path": "people/wren.md", "category": "people", "text": "# Wren\n", "tags": ["friend"]},
        {"path": "people/mara.md", "category": "people", "text": "# Mara\n\n## Facts\n- Email: mara@example.org\n", "tags": []},
        {"path": "people/noor.md", "category": "people", "text": "# Noor\n", "tags": [], "mail": {"mails": 3}},
        {"path": "people/ash.md", "category": "people", "text": "# Ash\n- Email: ash@example.org\n", "tags": []},
        {"path": "people/rest.md", "category": "people", "text": "# Rest\n", "tags": []},
        {"path": "people/lee.md", "category": "people", "text": "# lee@example.org\n- Email: Unknown\n", "tags": []},
        {"path": "orgs/acme.md", "category": "orgs", "text": "# Acme\n- Email: hi@acme.example\n", "tags": []},
    ]
    counts = channel_tags(records, chat={"people/wren.md": {}, "people/ash.md": {}}, idle={"people/rest.md"})
    tags = {r["path"]: r["tags"] for r in records}
    assert tags["people/wren.md"] == ["friend", "wechat"]
    assert tags["people/mara.md"] == ["mail"]
    assert tags["people/noor.md"] == ["mail"]
    assert tags["people/ash.md"] == ["mail", "wechat"]
    assert tags["people/rest.md"] == ["wechat"]          # an address-book friend with nothing to read yet
    assert tags["people/lee.md"] == ["mail"]             # titled by the address, as the reader reads it
    assert tags["orgs/acme.md"] == []                    # only people
    assert counts == {"mail": 4, "wechat": 3}
