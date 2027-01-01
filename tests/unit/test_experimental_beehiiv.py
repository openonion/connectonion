"""`co beehiiv` (#4267), offline: an invented newsletter that answers in the shapes of beehiiv's API reference."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api, beehiiv
from connectonion.cli.main import app

runner = CliRunner()
LETTER = {"id": "pub_1", "name": "Example Letter"}
SENT = {"id": "post_1", "title": "November", "status": "confirmed", "created": 1790000000, "publish_date": 1795000000,
        "web_url": "https://example.com/p/november",
        "stats": {"email": {"unique_opens": 45, "open_rate": 45}, "web": {"views": 200},
                  "clicks": [{"url": "https://example.com/new", "total_clicks": 50, "total_unique_clicks": 48}]}}
DRAFT = {"id": "post_2", "title": "December", "status": "draft", "created": 1790000001, "publish_date": None}


def _refusal(code, message, **headers):
    return httpx.Response(code, json={"errors": [{"message": message, "code": "X"}]}, headers=headers)


@pytest.fixture
def letter(monkeypatch, tmp_path):
    """beehiiv, with answers a test can replace; a list of answers is given one by one. letter.calls holds the requests."""
    letter = SimpleNamespace(calls=[], slept=[], answers={
        ("GET", "publications"): [LETTER], ("GET", "publications/pub_1"): LETTER,
        ("GET", "publications/pub_1/posts"): [DRAFT, SENT], ("GET", "publications/pub_1/posts/post_1"): SENT,
        ("GET", "publications/pub_1/posts/post_2"): DRAFT,
        ("POST", "publications/pub_1/posts"): {"id": "post_2", "preview_url": "https://example.com/preview"}})

    def respond(method, url, params=None, json=None, headers=None, **kwargs):
        path = url.removeprefix(beehiiv.API + "/")
        letter.calls.append(SimpleNamespace(method=method, path=path, params=params, body=json, headers=headers))
        answer = letter.answers[method, path]
        if isinstance(answer, tuple):  # one after the other, the last one stays
            letter.answers[method, path] = answer[1:] if len(answer) > 1 else answer
            answer = answer[0]
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json={"data": answer})

    monkeypatch.setenv("BEEHIIV_API_KEY", "invented-key")
    monkeypatch.setattr(api.httpx, "request", respond)
    monkeypatch.setattr(beehiiv.time, "sleep", letter.slept.append)
    letter.file = tmp_path / "post.md"
    letter.file.write_text("Two **small** things.\n\n- [docs](https://example.com/docs)\n", encoding="utf-8")
    return letter


def co(*args):
    result = runner.invoke(app, ["beehiiv", *map(str, args)])
    return result.exit_code, json.loads(result.stdout) if result.exit_code == 0 else str(result.exception)


def drafted(letter, *more):
    return co("draft", "December", "--input-file", letter.file, *more)


def posted(letter):
    return [call.body for call in letter.calls if call.method == "POST"]


def test_posts_come_newest_first_with_readable_dates(letter):
    code, found = co("posts", "--status", "all", "-n", 5)
    assert code == 0 and [one["status"] for one in found] == ["draft", "confirmed"]
    assert found[0]["publish_date"] is None and found[1]["publish_date"] == "2026-11-18T11:06:40+00:00"
    assert letter.calls[-1].params == {"status": "all", "limit": 5, "order_by": "created", "direction": "desc"}


def test_a_draft_is_only_previewed_without_yes(letter):
    code, shown = drafted(letter)
    assert code == 0 and shown["target"] == {"publication": "Example Letter"} and not posted(letter)


def test_a_draft_says_draft_in_the_request_and_holds_the_markdown_as_html(letter):
    code, made = drafted(letter, "--subtitle", "Small ones", "--yes")
    assert code == 0 and made == {"draft": "post_2", "published": False, "preview": "https://example.com/preview"}
    body = posted(letter)[0]
    assert body["status"] == "draft" and body["title"] == "December" and body["subtitle"] == "Small ones"
    assert "<strong>small</strong>" in body["body_content"] and '<a href="https://example.com/docs">' in body["body_content"]


def test_an_html_file_goes_through_unchanged(letter):
    letter.file = letter.file.with_name("post.html")
    letter.file.write_text("<p>1 * 2 * 3</p>", encoding="utf-8")
    drafted(letter, "--yes")
    assert posted(letter)[0]["body_content"] == "<p>1 * 2 * 3</p>"


def test_a_post_that_is_still_being_built_is_waited_for_and_made_once(letter):
    waiting = httpx.Response(202, json={}, headers={"retry-after": "3"})
    letter.answers["GET", "publications/pub_1/posts/post_2"] = (waiting, waiting, DRAFT)
    assert drafted(letter, "--yes")[0] == 0 and letter.slept == [3, 3] and len(posted(letter)) == 1


def test_a_post_that_never_gets_built_is_not_called_a_draft(letter):
    letter.answers["GET", "publications/pub_1/posts/post_2"] = _refusal(404, "Post creation failed")
    code, said = drafted(letter, "--yes")
    assert code == 1 and "there is no draft" in said and "Post creation failed" in said


def test_a_plan_that_cannot_draft_says_which_one_can(letter):
    letter.answers["POST", "publications/pub_1/posts"] = _refusal(403, "Not available on your plan")
    code, said = drafted(letter, "--yes")
    assert code == 1 and "Pro or Enterprise" in said and "No draft was made" in said


@pytest.mark.parametrize("text", ["![shot](shot.png)", '<img alt="a" src="file:///shot.png">'])
def test_a_picture_that_only_exists_here_is_refused_before_beehiiv_is_asked(letter, text):
    letter.file.write_text(text, encoding="utf-8")
    code, said = drafted(letter, "--yes")
    assert code == 1 and "shot.png" in said and not letter.calls


def test_a_picture_on_the_web_is_kept(letter):
    letter.file.write_text("![shot](https://example.com/shot.png)", encoding="utf-8")
    assert drafted(letter, "--yes")[0] == 0 and 'src="https://example.com/shot.png"' in posted(letter)[0]["body_content"]


def test_an_empty_file_is_refused(letter):
    letter.file.write_text("\n", encoding="utf-8")
    assert "is empty" in drafted(letter, "--yes")[1] and not letter.calls


def test_a_key_for_two_publications_lists_them(letter):
    letter.answers["GET", "publications"] = [LETTER, {"id": "pub_2", "name": "Other Letter"}]
    code, said = co("posts")
    assert code == 1 and "pub_2 (Other Letter)" in said and "--publication" in said


def test_a_named_publication_is_used_without_asking_for_the_list(letter):
    assert co("posts", "--publication", "pub_1")[0] == 0 and len(letter.calls) == 1


def test_stats_name_the_links_people_clicked(letter):
    code, found = co("stats", "post_1")
    assert code == 0 and found["email"]["open_rate"] == 45 and found["web"] == {"views": 200}
    assert found["links"] == [{"url": "https://example.com/new", "clicks": 50, "people": 48}]


def test_a_draft_has_no_numbers_and_the_answer_says_why(letter):
    code, said = co("stats", "post_2")
    assert code == 1 and "whose status is draft" in said


@pytest.mark.parametrize("args", [["stats", "november"], ["posts", "--status", "sent"], ["posts", "--publication", "letter"]])
def test_wrong_ids_and_words_are_refused_before_beehiiv_is_asked(letter, args):
    assert co(*args)[0] == 1 and not letter.calls


def test_a_refused_key_stays_out_of_the_message(letter):
    letter.answers["GET", "publications"] = _refusal(401, "invented-key is not valid")
    code, said = co("posts")
    assert code == 1 and "invented-key" not in said and letter.calls[0].headers["Authorization"] == "Bearer invented-key"
