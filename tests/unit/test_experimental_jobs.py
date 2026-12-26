"""`co jobs` (#4291), offline: openings at followed companies, what is new, and a draft next to the resume."""

import json
from types import SimpleNamespace
from urllib.parse import urlparse

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.main import app

runner = CliRunner()
SHOP = "https://boards.greenhouse.io/paperboat"
KITE = "https://jobs.lever.co/kite"


def opening(number, title, place="Sydney", posted="2026-12-01T20:00:00-05:00"):
    return {"id": number, "title": title, "location": {"name": place}, "company_name": "Paper Boat",
            "absolute_url": f"https://boards.greenhouse.io/paperboat/jobs/{number}", "first_published": posted,
            "updated_at": "2026-12-20T10:00:00-05:00"}


def question(label, required, *fields):
    return {"label": label, "required": required, "fields": [
        {"name": label, "type": kind, "values": [{"value": n, "label": one} for n, one in enumerate(choices)]}
        for kind, choices in fields]}


FULL = {**opening(1, "Sail Maker "), "content": "&lt;p&gt;We &lt;b&gt;fold&lt;/b&gt; boats&lt;/p&gt;&lt;ul&gt;&lt;li&gt;Neat&lt;/li&gt;&lt;/ul&gt;",
        "pay_input_ranges": [{"min_cents": 100, "max_cents": 200, "currency_type": "AUD"}],
        "questions": [question("Email", True, ("input_text", [])), question("Resume", True, ("input_file", [])),
                      question("Country", False, ("multi_value_single_select", [f"Land {n}" for n in range(200)]))],
        "location_questions": [question("Latitude", True, ("input_hidden", []))],
        "compliance": [{"questions": [question("VeteranStatus", False, ("input_text", []))]}]}
KITES = [{"id": "ab-1", "text": "Kite Pilot", "categories": {"location": "Perth", "allLocations": ["Perth", "Sydney"]},
          "workplaceType": "onsite", "createdAt": 1782864000000, "hostedUrl": KITE + "/ab-1", "applyUrl": KITE + "/ab-1/apply",
          "descriptionPlain": "Fly.", "salaryRange": {"min": 5, "max": 6, "currency": "AUD", "interval": "per-hour-wage"}, "lists": [{"text": "You", "content": "<li>like wind</li>"}], "additionalPlain": ""}]


@pytest.fixture
def boards(monkeypatch, tmp_path):
    """The two services: a test changes boards.answers[path], and boards.asked holds the paths read."""
    boards = SimpleNamespace(asked=[], home=tmp_path / "co", answers={
        "/v1/boards/paperboat/jobs": {"jobs": [opening(1, "Sail Maker "), opening(2, "Machine Learning Engineer", "Remote, Australia")]},
        "/v1/boards/paperboat/jobs/1": FULL, "/v0/postings/kite": KITES, "/v0/postings/kite/ab-1": KITES[0]})

    def respond(method, url, **kwargs):
        path = urlparse(url).path
        boards.asked.append(path)
        answer = boards.answers.get(path, httpx.Response(404, json={"error": "Job not found"}))
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "global_config_dir", lambda: boards.home)
    return boards


def jobs(*args):
    result = runner.invoke(app, ["jobs", *map(str, args)])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def refused(*args):
    result = runner.invoke(app, ["jobs", *map(str, args)])
    assert result.exit_code != 0
    return str(result.exception)


def titles(answer):
    return [job["title"] for job in answer["jobs"]]


def test_both_services_are_listed_together_newest_first(boards):
    jobs("add", SHOP)
    assert jobs("add", KITE + "/ab-1")["all_followed"] == ["greenhouse/paperboat", "lever/kite"]
    answer = jobs("ls")
    assert titles(answer) == ["Sail Maker", "Machine Learning Engineer", "Kite Pilot"]
    assert answer["jobs"][0]["posted"] == "2026-12-02"  # 20:00 in New York is the next day in UTC
    assert answer["jobs"][2]["location"] == "Perth; Sydney"


def test_a_job_without_a_publishing_date_is_listed_last(boards):
    boards.answers["/v1/boards/paperboat/jobs"]["jobs"].insert(0, opening(3, "Old Hand", posted=None))
    jobs("add", SHOP)
    assert titles(jobs("ls"))[-1] == "Old Hand"
    assert jobs("ls")["jobs"][-1]["posted"] is None


def test_a_job_without_a_place_does_not_break_the_list(boards):
    boards.answers["/v1/boards/paperboat/jobs"]["jobs"][0]["location"] = {"name": None}
    boards.answers["/v0/postings/kite"] = [{**KITES[0], "categories": {}}]
    jobs("add", SHOP)
    jobs("add", "https://Jobs.Lever.co/kite?team=air")
    assert [job["location"] for job in jobs("ls")["jobs"]] == ["", "Remote, Australia", ""]
    assert titles(jobs("ls", "--location", "remote")) == ["Machine Learning Engineer"]


def test_every_word_must_be_in_the_title_and_the_place_must_fit(boards):
    jobs("add", SHOP)
    assert titles(jobs("ls", "--match", "engineer machine", "--location", "australia")) == ["Machine Learning Engineer"]
    assert "Remote, Australia" in jobs("ls", "--match", "engineer", "--location", "Sydney")["note"]


def test_a_new_opening_is_shown_once_even_when_the_company_touches_every_job(boards):
    jobs("add", SHOP)
    assert titles(jobs("new")) == []
    board = boards.answers["/v1/boards/paperboat/jobs"]["jobs"]
    board.append(opening(3, "Anchor Tester"))
    for job in board:
        job["updated_at"] = "2026-12-26T10:00:00-05:00"
    assert titles(jobs("new")) == ["Anchor Tester"]
    assert titles(jobs("new")) == []


def test_an_opening_that_was_not_printed_stays_new(boards):
    jobs("add", SHOP)
    boards.answers["/v1/boards/paperboat/jobs"]["jobs"] += [opening(3, "Anchor Tester"), opening(4, "Cook"), opening(5, "Cook")]
    assert titles(jobs("new", "--match", "anchor")) == ["Anchor Tester"]
    assert jobs("new", "--limit", 1)["more_that_fit"] == 1
    assert titles(jobs("new")) == ["Cook"]


def test_following_a_company_again_does_not_mark_its_new_openings_as_seen(boards):
    jobs("add", SHOP)
    boards.answers["/v1/boards/paperboat/jobs"]["jobs"].append(opening(3, "Anchor Tester"))
    jobs("add", SHOP)
    assert titles(jobs("new")) == ["Anchor Tester"]


def test_one_company_that_cannot_be_read_does_not_hide_the_others(boards):
    jobs("add", SHOP)
    jobs("add", KITE)
    boards.answers["/v0/postings/kite"] = httpx.Response(500)
    answer = jobs("ls")
    assert len(answer["jobs"]) == 2 and "HTTP 500" in answer["not_read"]["lever/kite"]
    boards.answers["/v1/boards/paperboat/jobs"] = httpx.ConnectError("no route")
    assert "No board could be read" in refused("ls")


@pytest.mark.parametrize("address", ["https://careers.paperboat.example/jobs", "paperboat", "https://jobs.lever.co/",
                                     "https://jobs.lever.co.example.com/kite", "https://[jobs.lever.co/kite"])
def test_an_address_that_is_no_board_is_refused_before_anything_is_read(boards, address):
    assert "jobs.lever.co" in refused("add", address)
    assert not boards.asked


def test_a_board_that_does_not_exist_is_not_followed(boards):
    assert "never there" in refused("add", "https://boards.greenhouse.io/nobody")
    assert "No company is followed" in refused("ls")


def test_show_gives_readable_text_pay_and_the_page_to_apply_on(boards):
    shown = jobs("show", "https://boards.greenhouse.io/paperboat/jobs/1")
    assert shown["text"] == "We fold boats\n- Neat" and shown["pay"][0]["currency_type"] == "AUD"
    shown = jobs("show", "lever/kite/ab-1")
    assert shown["text"] == "Fly.\nYou\n- like wind" and shown["apply"] == KITE + "/ab-1/apply"
    assert shown["pay"] == {"min": 5, "max": 6, "currency": "AUD", "interval": "per-hour-wage"}


def test_a_closed_job_and_a_company_in_place_of_a_job_are_explained(boards):
    assert "closed" in refused("show", "greenhouse/paperboat/99")
    assert "names a company" in refused("show", "greenhouse/paperboat")


def test_the_draft_has_the_questions_a_person_must_answer(boards, tmp_path):
    resume = tmp_path / "resume.pdf"
    resume.write_bytes(b"resume")
    draft = tmp_path / "application-paperboat-1.md"
    assert jobs("prepare", "greenhouse/paperboat/1", "--resume", resume)["draft"] == str(draft)
    text = draft.read_text(encoding="utf-8")
    assert "### Email\n(required, text)" in text and "### Resume\n(required, a file)" in text
    assert "Land 14 | and 185 more" in text and "Land 15" not in text
    assert "Latitude" not in text and "VeteranStatus" not in text and "left for them" in text


def test_a_draft_that_exists_is_never_overwritten(boards, tmp_path):
    (tmp_path / "cv.pdf").write_bytes(b"resume")
    draft = tmp_path / "application-kite-ab-1.md"
    jobs("prepare", "lever/kite/ab-1", "--resume", tmp_path / "cv.pdf")
    assert "Lever does not tell" in draft.read_text(encoding="utf-8")
    draft.write_text("my answers", encoding="utf-8")
    assert "exists" in refused("prepare", "lever/kite/ab-1", "--resume", tmp_path / "cv.pdf")
    assert draft.read_text(encoding="utf-8") == "my answers"


def test_a_missing_resume_is_refused_before_anything_is_read(boards, tmp_path):
    assert "no such file" in refused("prepare", "lever/kite/ab-1", "--resume", tmp_path / "none.pdf")
    assert not boards.asked


def test_a_company_can_be_dropped(boards):
    jobs("add", SHOP)
    assert "Followed: greenhouse/paperboat" in refused("rm", "lever/kite")
    assert jobs("rm", SHOP)["all_followed"] == []
