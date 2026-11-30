"""One named number per concept, wherever the reader shows it (#3538).

The owner's notebook gave People three totals (chips, graph, the files on disk) and organisations two (the Orgs title,
the graph), because each page counted its own source. The census names each definition once (people_pages,
people_with_edges, orgs_with_page) and the reader's payload carries them, so the People title, the graph and the
Orgs title count the same pages. The notebook here is invented.
"""

from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook, state_path, write_json

FERNHILL = "orgs/fernhill.md"
LAB = "orgs/fernhill-lab.md"


def _notebook(root):
    prepare(root)
    book = Notebook(root)
    book.stub_person("people/avery-lin.md", "Avery Lin", ["avery@fernhill.example"], email="avery@fernhill.example")
    book.stub_person("people/mia-chen.md", "Mia Chen", ["mia@fernhill.example"], email="mia@fernhill.example")
    book.stub_person("people/tomas-reyes.md", "Tomas Reyes", ["tomas@acme.example"], email="tomas@acme.example")
    # A desk is not a person, and a page the map held is not listed yet: neither is one of the people known.
    book.stub_person("people/fernhill-support.md", "Fernhill Support", ["support@fernhill.example"], email="support@fernhill.example")
    book.stub_person("people/maybe-someone.md", "Maybe Someone", ["maybe@acme.example"], email="maybe@acme.example")
    book.stub_org(FERNHILL, "Fernhill", ["fernhill.example"],
                  people=["people/mia-chen.md", "people/fernhill-support.md", "people/maybe-someone.md", "people/avery-lin.md"])
    # A unit inside Fernhill: an organisation with a page of its own, listed under its parent.
    book.write(LAB, "# Fernhill Lab\n\n## Facts\n- Kind: team [1]\n- Parent: [fernhill](fernhill.md) [1]\n\n"
                    "## Sources\n- [1] gmail:fixture-lab — structure; observed 2026-08-01.\n")
    write_json(state_path(root, "map.json"), {
        "owner": {"record": "people/avery-lin.md"},
        "people": [{"record": "people/maybe-someone.md", "address": "maybe@acme.example", "needs_review": True}]})
    return book


def test_the_census_names_people_known_and_organisations_with_a_page(tmp_path):
    from connectonion.rem.census import orgs_with_page, pages, people_pages
    _notebook(tmp_path)
    found = pages(tmp_path)
    # The owner is not one of the people he knows; a desk and a held page are not listed.
    assert people_pages(found) == {"people/mia-chen.md", "people/tomas-reyes.md"}
    # A unit is an organisation with a page, counted beside the organisation it sits in.
    assert orgs_with_page(found) == {FERNHILL, LAB}


def test_the_graph_still_draws_held_pages_and_desks_and_the_totals_leave_them_out(tmp_path):
    from connectonion.rem.census import pages, people_with_edges
    from connectonion.rem.reader import snapshot
    _notebook(tmp_path)
    data = snapshot(tmp_path)
    assert data["totals"] == {"people": {"pages": 2, "with_edges": 1}, "orgs": {"pages": 2, "with_edges": 2}}
    assert people_with_edges(pages(tmp_path), data["graph"]) == {"people/mia-chen.md"}
    drawn = {node["id"] for node in data["graph"]["nodes"]}
    # Nothing leaves the map: the held page, the desk and the owner are all drawn; only the counts leave them out.
    assert {"people/maybe-someone.md", "people/fernhill-support.md", "people/avery-lin.md"} <= drawn
    records = {r["path"]: r for r in data["records"]}
    counted = {n["id"] for n in data["graph"]["nodes"] if n["kind"] == "people" and n["id"] != data["owner"]
               and not records[n["id"]].get("needs_review") and not records[n["id"]].get("service")}
    assert len(counted) == data["totals"]["people"]["pages"]
    assert {n["id"] for n in data["graph"]["nodes"] if n["kind"] == "orgs"} == {FERNHILL, LAB}
