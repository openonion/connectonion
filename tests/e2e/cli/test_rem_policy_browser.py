"""A counterpart's page says what may flow to them, and the owner chooses per topic (#3542).

An invented notebook (tests/fixtures/rem_reader_notebook.py) gets policy files for two people, the organisation
one works at, an agent both manage, the owner's own laptop, a client's server and a model provider. The page is the
owner's own reader; its one route, /rem/policy, is answered here by the function the Host calls (policy_view.edit),
so a tap in the page changes the files and the next decision of `flow.should_flow`.
"""

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "fixtures"))

pytestmark = pytest.mark.skipif(os.environ.get("CO_REM_BROWSER_TEST") != "1",
                                reason="opt in with CO_REM_BROWSER_TEST=1; requires installed Chrome")

BASE = "http://rem.test/"
MARA, TOMAS, INES = "people/mara-ostrowski.md", "people/tomas-reyes.md", "people/ines-halvorsen.md"
ORG, AGENT, LAPTOP, SERVER = "orgs/fernhill-labs.md", "agents/harbour-desk.md", "devices/avery-laptop.md", "devices/fernhill-server.md"
TOPMOST = """(selector) => [...document.querySelectorAll(selector)].every(node => {
  const box = node.getBoundingClientRect(), inset = 3;
  return [[box.left + inset, box.top + inset], [box.right - inset, box.top + inset], [box.left + inset, box.bottom - inset],
          [box.right - inset, box.bottom - inset]].every(([x, y]) => node.contains(document.elementFromPoint(x, y)));
})"""


def notebook(root):
    from rem_reader_notebook import build
    from connectonion.network.trust import nodes
    build(root, datetime(2026, 10, 1, 12, tzinfo=timezone.utc))

    def policy(node_id, text):
        path = root / (node_id + nodes.SUFFIX)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    manages = "edges:\n  - {rel: manages, to: agents/harbour-desk, verified: %s}\n"
    policy("people/mara-ostrowski", "---\nkind: person\ntrust: {level: contact}\n" + manages % "owner"
           + "---\nMain contact for the pilot.\n")
    policy("people/tomas-reyes", "---\nkind: person\n" + manages % "none" + "---\n")
    policy("orgs/fernhill-labs", "---\nkind: organisation\n---\nThe pilot's client.\n")
    policy("agents/harbour-desk", "---\nkind: agent\naudience: private\n---\nThe pilot's shared desk agent.\n")
    policy("devices/avery-laptop", "---\nkind: device\nreach: [this computer]\nstore_level: sensitive\n"
           "edges:\n  - {rel: belongs_to, to: me, verified: owner}\n---\n")
    (root / "devices").mkdir(exist_ok=True)
    (root / "devices/fernhill-server.md").write_text("# Fernhill server\n\nThe pilot's staging machine, in Fernhill's own rack.\n", encoding="utf-8")
    policy("devices/fernhill-server", "---\nkind: device\nreach: [ssh fernhill-staging]\nstore_level: personal\nedges:\n"
           "  - {rel: belongs_to, to: orgs/fernhill-labs, verified: owner}\n---\n")
    policy("services/model-provider", "---\nkind: service\npurpose: writes the pages\nretention: 30 days\n---\n")
    nodes.set_topic(root, "people/mara-ostrowski", "pilot usage", ["pilot"], "auto")
    nodes.set_topic(root, "people/mara-ostrowski", "pricing", ["pricing"], "ask")
    nodes.set_topic(root, "people/mara-ostrowski", "fundraising", ["fundraising"], "never")
    nodes.set_topic(root, "people/tomas-reyes", "Mara's contract", ["contract"], "ask", by="people/mara-ostrowski")
    nodes.set_topic(root, "orgs/fernhill-labs", "other clients", ["clients"], "never")
    nodes.set_topic(root, "agents/harbour-desk", "pilot usage", ["pilot"], "auto")
    nodes.add_suggest(root, "people/mara-ostrowski", "training dates", ["training"], why="she asked twice")
    nodes.compile(root)
    from connectonion.rem.files import state_path, write_json
    write_json(state_path(root, "policy-changes.json"), {"at": "2026-10-01T03:00:00Z", "refused": [], "problems": [], "policies": [
        {"node": "people/mara-ostrowski", "flows_by_itself": ["pilot usage"], "waits_for_you": ["pricing"], "waits_for_others": []},
        {"node": "people/tomas-reyes", "flows_by_itself": [], "waits_for_you": [], "waits_for_others": ["Mara's contract (people/mara-ostrowski)"]}]})
    return root


def serve_reader(api, root, monkeypatch, errors):
    """One page on the owner's own reader of `root`; /rem/policy is answered by the Host's own function."""
    from connectonion.rem import policy_view, reader as rem_reader
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)

    drawn = {}   # the page is drawn from the files once, and again after each change to them

    def serve(route):
        path = route.request.url[len(BASE) - 1:].split("#")[0]
        if path == "/rem/policy":
            body = json.loads(route.request.post_data)
            saved = policy_view.edit(root, body["page"], body["action"], body.get("words", ""), body.get("mode"), body.get("tags"))
            drawn.clear()
            return route.fulfill(status=200, body=json.dumps(saved), content_type="application/json")
        if path.startswith("/rem/"):
            return route.fulfill(status=200, body=json.dumps({}), content_type="application/json")
        if path in ("/", "/index.html"):
            if "html" not in drawn:
                drawn["html"] = rem_reader.render(root, local=True)
            return route.fulfill(body=drawn["html"], content_type="text/html")
        return route.abort()

    browser = api.chromium.launch(channel="chrome", headless=True)
    context = browser.new_context(viewport={"width": 1440, "height": 900}, locale="en-US", reduced_motion="reduce")
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(str(error)))
    context.route("http*://**/*", serve)

    def open_page(target, width=1440, language="en", live=True):
        page.set_viewport_size({"width": width, "height": 900})
        page.goto(BASE)
        page.locator("#main .count-line .count").wait_for()
        page.evaluate("""([hash, language, live]) => { REM.live = live; setInterfaceLanguage(language); location.hash = hash; render(); }""",
                      [target if target.startswith(("c=", "view=")) else "r=" + target.replace("/", "%2F"), language, live], isolated_context=False)
        page.locator("#main h1").first.wait_for()
        return page

    return browser, open_page


@pytest.fixture
def reader(tmp_path, monkeypatch):
    from patchright.sync_api import sync_playwright
    errors, root = [], notebook(tmp_path / "rem")
    with sync_playwright() as api:
        browser, open_page = serve_reader(api, root, monkeypatch, errors)
        open_page.root = root
        yield open_page
        browser.close()
    assert not errors, errors


def rows(page):
    return {row.locator(".pol-topic").inner_text(): row for row in page.locator("#policy .pol-topics li").all()}


def chosen(row):
    return row.locator('[role=radio][aria-checked="true"]').all_inner_texts()


@pytest.mark.parametrize("width", [1440, 390])
def test_a_person_page_says_what_may_flow_one_topic_a_row_each_in_its_state(reader, width):
    page = reader(MARA, width)
    section = page.locator("#policy")
    assert section.locator("h2").inner_text() == "Policy"
    assert section.locator(".pol-level").inner_text() == "Contact: they can talk with your agent."
    found = rows(page)
    assert list(found) == ["pilot usage", "pricing", "fundraising", "training dates"]
    assert [chosen(found[topic]) for topic in found] == [["Flows by itself"], ["Ask me first"], ["Never"], []]
    assert "REM suggests opening this; waiting for your choice" in found["training dates"].inner_text()
    # Words, not a form: no table, no checkbox, no switch, and nothing wider than the page.
    assert section.locator("table, input[type=checkbox], .switch, select").count() == 0
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth", isolated_context=False)
    section.scroll_into_view_if_needed()
    assert page.evaluate(TOPMOST, "#policy .pol-choice button, #policy .pol-input", isolated_context=False)
    if width == 390:  # the choice wraps under its sentence
        row = found["pricing"]
        assert row.locator(".pol-choice").bounding_box()["y"] >= row.locator(".x").bounding_box()["y"] + row.locator(".x").bounding_box()["height"] - 1


def test_one_tap_changes_a_topic_survives_a_reload_and_decides_the_next_flow(reader):
    from connectonion.network.trust import flow
    fact = [{"title": "Q4 price list", "tags": ["pricing"], "level": "personal"}]
    send = lambda: flow.should_flow(reader.root, fact, ["people/mara-ostrowski"], "outlook", judge=lambda brief: True).outcome
    assert send() == "ask"

    page = reader(MARA)
    rows(page)["pricing"].get_by_role("radio", name="Flows by itself").click()
    page.locator('#policy .pol-topics li[data-mode="auto"] .pol-topic', has_text="pricing").wait_for()
    assert chosen(rows(page)["pricing"]) == ["Flows by itself"]
    assert send() == "allow"

    page = reader(MARA)  # a fresh page from the files
    assert chosen(rows(page)["pricing"]) == ["Flows by itself"]
    # The flow that asked before the change is still waiting, and the page says so in one line.
    assert page.locator("#policy .pol-waiting a").inner_text() == "1 thing for them is waiting for your answer"

    rows(page)["pricing"].get_by_role("radio", name="Never").click()
    page.locator('#policy .pol-topics li[data-mode="never"] .pol-topic', has_text="pricing").wait_for()
    assert send() == "deny"


def test_a_new_topic_is_his_own_words_and_the_choice_he_taps_never_a_guess(reader):
    page = reader(TOMAS)
    add = page.locator("#policy .pol-add")
    add.get_by_role("radio", name="Never").click()
    assert page.locator("#policy .pol-say").inner_text() == "Write the topic first, then choose."
    add.locator("input").fill("别跟他提融资")
    add.get_by_role("radio", name="Flows by itself").click()   # the sentence says "don't"; the tap decides
    page.locator('#policy .pol-topics li[data-mode="auto"]', has_text="别跟他提融资").wait_for()
    assert page.locator("#policy .pol-add input").input_value() == ""


def test_the_choice_is_reachable_by_keyboard(reader):
    page = reader(MARA)
    row = rows(page)["pricing"]
    row.get_by_role("radio", name="Ask me first").focus()
    page.keyboard.press("ArrowRight")
    assert page.evaluate("document.activeElement.dataset.mode", isolated_context=False) == "never"
    page.keyboard.press("Enter")
    page.locator('#policy .pol-topics li[data-mode="never"] .pol-topic', has_text="pricing").wait_for()


def test_an_ask_that_is_someone_elses_names_them_and_is_not_changed_here(reader):
    page = reader(TOMAS)
    row = rows(page)["Mara's contract"]
    assert "Ask Mara Ostrowski first" in row.inner_text()
    assert row.locator("button").count() == 0


@pytest.mark.parametrize("width", [1440, 390])
def test_a_shared_agent_opens_with_everyone_who_sees_what_arrives(reader, width):
    page = reader(AGENT, width)
    assert page.locator("#main h1").first.inner_text() == "Harbour Desk"
    # A node with only a policy file says when it was last active once, not in the kicker, the head and the overview.
    assert page.locator("#main").inner_text().count("Last activity") <= 1 and page.locator("#main .leadrow").count() == 0
    facts = page.locator("#policy .pol-facts").inner_text()
    assert "It is managed by Mara Ostrowski, Tomás Reyes (not verified)." in facts
    assert "It answers only the people above." in facts
    assert "What arrives here can be seen by: Mara Ostrowski, Tomás Reyes." in facts
    assert chosen(rows(page)["pilot usage"]) == ["Flows by itself"]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth", isolated_context=False)


def test_a_device_says_how_it_is_reached_whose_it_is_and_what_it_may_hold(reader):
    mine = reader(LAPTOP).locator("#policy .pol-facts").inner_text()
    assert mine == ("Reached by this computer. It belongs to you. It may hold everything, sensitive material included. "
                    "What arrives here can be seen by: you.")
    theirs = reader(SERVER).locator("#policy .pol-facts").inner_text()
    assert "Reached by ssh fernhill-staging. It belongs to Fernhill Labs." in theirs
    assert "What arrives here can be seen by: Fernhill Labs." in theirs


@pytest.mark.parametrize("width", [1440, 390])
def test_agents_and_devices_are_places_in_the_rail_and_services_close_the_devices_list(reader, width):
    page = reader("c=agents", width)
    assert page.locator("#main h1").first.inner_text() == "Agents"
    assert page.locator("#main .hits a", has_text="Harbour Desk").count() == 1
    page = reader("c=devices", width)
    assert sorted(page.locator("#main .hits li .t a").all_inner_texts()) == ["Avery Laptop", "Fernhill server"]
    assert page.locator("#services li span").all_inner_texts() == ["Model Provider", "writes the pages; keeps it 30 days"]
    places = page.evaluate("""() => [...document.querySelectorAll('[href="#c=people"], [href="#c=orgs"], [href="#c=agents"], [href="#c=devices"], [href="#c=projects"]')]
        .map(a => a.getAttribute("href").slice(3)).filter((c, i, all) => all.indexOf(c) === i)""", isolated_context=False)
    assert places == ["people", "orgs", "projects", "agents", "devices"]  # the machinery sits after what he works on (#3604)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth", isolated_context=False)


def test_an_organisation_page_carries_the_same_section(reader):
    page = reader(ORG)
    assert chosen(rows(page)["other clients"]) == ["Never"]


def test_the_section_speaks_chinese(reader):
    page = reader(MARA, language="zh")
    assert page.locator("#policy h2").inner_text() == "策略"
    found = rows(page)
    assert chosen(found["pilot usage"]) == ["自动"] and chosen(found["pricing"]) == ["先问我"] and chosen(found["fundraising"]) == ["不提"]
    assert "REM 建议放开，等你选" in found["training dates"].inner_text()
    assert "到这里的内容，这些人都能看到：Mara Ostrowski、Tomás Reyes。" in reader(AGENT, language="zh").locator("#policy .pol-facts").inner_text()


def test_someone_with_no_policy_is_a_stranger_in_words_and_a_saved_page_offers_no_controls(reader):
    """Someone nobody wrote a policy for used to have no section at all. On a real notebook that is nearly
    everyone, so the feature was invisible and the first choice had nowhere to be made: the section now
    opens on where they stand, with the line for a first topic under it."""
    unwritten = reader(INES).locator("#policy")
    assert unwritten.locator(".pol-level").inner_text() == "They cannot reach your agent directly yet."
    assert unwritten.locator(".pol-topics li").count() == 0 and unwritten.locator(".pol-input").count() == 1
    page = reader(MARA, live=False)
    assert page.locator("#policy button, #policy input").count() == 0
    assert rows(page)["pricing"].locator(".pol-word").inner_text() == "Ask me first"


def test_memory_changes_says_which_policies_the_night_changed_and_links_each_to_its_section(reader):
    page = reader("view=changes")
    rows = page.locator("#policy-changes li")
    lines = lambda row: [line for line in row.inner_text().split("\n") if line]
    assert lines(rows.nth(0)) == ["Mara Ostrowski", "Flows by itself: pilot usage", "Waits for you: pricing"]
    assert lines(rows.nth(1)) == ["Tomás Reyes", "Waits for someone else: Mara's contract (Mara Ostrowski)"]
    assert rows.nth(0).locator("a").get_attribute("href") == "#r=people%2Fmara-ostrowski.md&h=policy"
    assert reader("view=changes", language="zh").locator("#policy-changes li p").first.inner_text() == "自动流动：pilot usage"


def test_a_night_that_changed_no_policy_draws_nothing_there(reader):
    (reader.root / ".state/policy-changes.json").unlink()
    assert reader("view=changes").locator("#policy-changes").count() == 0


@pytest.mark.parametrize("language,caption,auto", [("en", "You already discuss this with them", "Flows by itself"), ("zh", "你和对方聊过这个", "自动")])
def test_a_topic_he_only_discussed_has_no_choice_selected_until_he_makes_one(reader, language, caption, auto):
    """The night reads topics from his own mail. Drawn as 自动 selected they read as "REM decided to send these";
    they are things the other person already knows, and nothing is chosen until he chooses."""
    from connectonion.network.trust import nodes, record
    node = INES[:-3]
    sent = record.append(reader.root, flow="tell", what=[{"title": "Renewal terms"}], to=[node], via="outlook",
                         decided_by="owner", outcome="allow", rule="observed", source="observed")
    nodes.add_open(reader.root, node, "renewal terms", ["renewal"], "personal", sent["id"])
    nodes.compile(reader.root)

    page = reader(INES, language=language)
    row = rows(page)["renewal terms"]
    assert chosen(row) == [] and row.locator(".pol-note").inner_text() == caption
    assert row.get_attribute("data-mode") == "known"

    row.get_by_role("radio", name=auto).click()
    page.locator('#policy .pol-topics li[data-mode="auto"] .pol-topic', has_text="renewal terms").wait_for()
    assert chosen(rows(page)["renewal terms"]) == [auto]
    assert nodes.index(reader.root)["nodes"][node]["open"][0]["by"] == "owner"


def test_one_tap_answers_every_topic_he_has_not_chosen_for_and_each_keeps_its_line(reader):
    from connectonion.network.trust import nodes, record
    node = INES[:-3]
    for topic in ("renewal terms", "seat count", "invoice dates"):
        sent = record.append(reader.root, flow="tell", what=[{"title": topic}], to=[node], via="outlook",
                             decided_by="owner", outcome="allow", rule="observed", source="observed")
        nodes.add_open(reader.root, node, topic, [topic.split()[0]], "personal", sent["id"])
    nodes.compile(reader.root)

    page = reader(INES, language="zh")
    assert page.locator("#policy .pol-all").inner_text().replace("\n", "") == "这 3 个都设为：自动·先问我"
    page.locator('#policy .pol-all [data-all="ask"]').click()
    page.locator('#policy .pol-topics li[data-mode="ask"]').nth(2).wait_for()

    assert list(rows(page)) == ["renewal terms", "seat count", "invoice dates"]
    assert [chosen(row) for row in rows(page).values()] == [["先问我"]] * 3
    assert page.locator("#policy .pol-all").count() == 0   # nothing left undecided
    assert [entry["topic"] for entry in nodes.index(reader.root)["nodes"][node]["ask"]] == ["renewal terms", "seat count", "invoice dates"]


def test_a_project_page_says_why_rem_thinks_it_is_public_and_his_choice_shows_on_a_persons_page(reader):
    from connectonion.network.trust import nodes
    nodes.suggest_public(reader.root, "projects/harbour", {"repo": "example/harbour"})
    nodes.compile(reader.root)

    page = reader("projects/harbour.md", language="zh")
    section = page.locator("#policy")
    assert section.locator(".pol-note-line").inner_text() == "REM 认为这是开源项目，等你选。GitHub 仓库 example/harbour 是公开的。"
    assert section.locator('[role=radio][aria-checked="true"]').count() == 0
    assert reader(MARA, language="zh").locator("#policy .pol-public").count() == 0   # a suggestion changes nothing

    page = reader("projects/harbour.md", language="zh")
    page.locator("#policy").get_by_role("radio", name="自动").click()
    page.locator('#policy .pol-topics li[data-mode="auto"]').wait_for()
    assert page.locator("#policy .pol-note-line").count() == 0
    assert page.locator("#policy .pol-topic").inner_text().startswith("这个项目是公开的。")
    assert nodes.index(reader.root)["nodes"]["projects/harbour"]["public"]["mode"] == "auto"

    line = reader(MARA, language="zh").locator("#policy .pol-public")
    assert line.inner_text() == "公开项目：Harbour的公开内容会自动发给对方。"
    assert line.locator("a").get_attribute("href") == "#r=projects%2Fharbour.md&h=policy"


def test_rows_sit_under_the_word_for_what_he_chose_and_an_agent_says_what_it_did(reader):
    from connectonion.network.trust import record
    record.append(reader.root, flow="hand", what=[{"title": "Fix the export"}], to=["agents/harbour-desk"], via="task",
                  decided_by="rule", outcome="allow", at="2026-09-30T01:00:00Z")

    page = reader(MARA, language="zh")
    assert page.locator("#policy .pol-group-k").all_inner_texts() == ["自动", "先问", "不提", "聊过"]
    assert page.locator("#policy .pol-level").inner_text() == "联系人：对方可以和你的 Agent 对话。"
    agent = reader(AGENT, language="zh").locator("#policy .pol-handed")
    assert agent.locator("h3").inner_text() == "替你做过" and "Fix the export" in agent.locator("li").inner_text()


def test_projects_the_night_thinks_are_public_are_one_line_in_memory_changes(reader):
    from connectonion.network.trust import nodes
    for project in ("projects/harbour", "projects/lantern"):
        nodes.suggest_public(reader.root, project, {"repo": "example/" + project.split("/")[1]})
    nodes.compile(reader.root)

    line = reader("view=changes", language="zh").locator("#policy-changes li.pol-projects")

    assert line.count() == 1
    assert line.locator("p").first.inner_text() == "REM 认为这些是开源项目，各自在它的页面上等你选："
    assert line.locator("a").all_inner_texts() == ["Harbour", "Lantern"]
    assert line.locator("a").first.get_attribute("href") == "#r=projects%2Fharbour.md&h=policy"


@pytest.mark.parametrize("width", [1440, 390])
def test_ssh_discovery_links_the_devices_list_to_the_unclaimed_policy(reader, monkeypatch, width):
    from connectonion.rem import devices
    from connectonion.rem.files import Notebook, maintenance_lock

    # The normal pytest HOME is isolated. Give it only these two SSH records.
    ssh = Path.home() / ".ssh"
    ssh.mkdir()
    (ssh / "config").write_text("Host mbp16\n HostName mbp16.example\n")
    (ssh / "known_hosts").write_text("parrot.local ssh-ed25519 TEST_KEY\n")
    monkeypatch.setattr(devices, "local_facts", lambda root: {"host": "", "address": ""})
    with maintenance_lock(reader.root):
        devices.map_devices(Notebook(reader.root))

    page = reader("c=devices", width)
    listing = page.locator("#main .hits")
    assert sorted(listing.locator("li .t a").all_inner_texts()) == [
        "Avery Laptop", "Fernhill server", "mbp16", "parrot.local"]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth", isolated_context=False)
    artifacts = os.environ.get("CO_REM_SSH_SCREENSHOTS")
    size = "desktop" if width == 1440 else "mobile"
    if artifacts:
        page.screenshot(path=str(Path(artifacts) / f"devices-{size}.png"))

    for name, source in [("mbp16", "SSH config"), ("parrot.local", "Known host")]:
        row = listing.locator("li", has=page.get_by_role("link", name=name, exact=True))
        assert row.locator(".meta").inner_text() == f"{source} · nobody has said whose it is"
        assert row.locator(".when, .pill.status").count() == 0

    listing.get_by_role("link", name="mbp16", exact=True).click()
    policy = page.locator("#policy")
    page.locator("#main h1", has_text="mbp16").wait_for()
    assert policy.get_by_text("Personal context asks first by default. Whose device is this?", exact=True).is_visible()
    assert policy.get_by_text("Marking this as yours lets personal context stay on this device by default.", exact=True).is_visible()
    assert page.locator("#main .eyebrow").get_by_text("SSH config", exact=True).is_visible()
    assert policy.get_by_role("button", name="Mine", exact=True).is_visible()
    assert policy.get_by_role("button", name="Someone else's", exact=True).is_visible()
    assert policy.locator(".pol-topics li").count() == 0
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth", isolated_context=False)
    if artifacts:
        policy.scroll_into_view_if_needed()
        page.screenshot(path=str(Path(artifacts) / f"policy-{size}.png"))

    if width == 390:
        translated = reader("devices/parrot-local.md", width, language="zh")
        assert "个人信息默认先问你。这台设备是谁的？" in translated.locator("#policy").inner_text()
        assert "标记为你的设备后，个人信息默认可以保存在这台设备上。" in translated.locator("#policy").inner_text()
        assert translated.locator("#main .eyebrow").get_by_text("SSH 已知主机", exact=True).is_visible()

    page = reader("devices/mbp16.md", width)
    page.locator("#policy").get_by_role("button", name="Mine", exact=True).click()
    page.locator("#policy .pol-facts", has_text="It belongs to you.").wait_for()
    page = reader("devices/mbp16.md", width)
    assert page.locator("#policy .pol-facts", has_text="It belongs to you.").is_visible()
    assert page.get_by_text("Personal context asks first by default.", exact=False).count() == 0
    saved_copy = page.get_by_text("This device’s ownership and what can be shared are set in Policy.", exact=True)
    assert saved_copy.is_visible()
    if artifacts:
        saved_copy.scroll_into_view_if_needed()
        page.screenshot(path=str(Path(artifacts) / f"policy-owned-{size}.png"))

    devices_list = reader("c=devices", width).locator("#main .hits")
    assert devices_list.get_by_text("SSH config · yours", exact=True).is_visible()
