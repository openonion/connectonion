"""`co hn` (#4237), offline. The people and stories are invented; the answers have the shape both services send."""

import json
import time
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
ITEMS = {
    1: {"id": 1, "type": "story", "by": "maya", "title": "Show HN: A kite that maps wind", "url": "https://kite.example/a",
        "score": 90, "descendants": 5, "kids": [12, 11, 13, 14]},
    2: {"id": 2, "type": "job", "by": "acme", "title": "Acme is hiring", "score": 1},
    11: {"id": 11, "type": "comment", "by": "omar", "parent": 1, "text": "Second.", "kids": [15]},
    12: {"id": 12, "type": "comment", "by": "lin", "parent": 1, "kids": [16, 17],
         "text": 'Isn&#x27;t it &lt;loud&gt;?<p>See <a href="https:&#x2F;&#x2F;kite.example&#x2F;a&#x2F;long&#x2F;page" '
                 'rel="nofollow">https:&#x2F;&#x2F;kite.example&#x2F;a&#x2F;lo...</a>'},
    13: {"id": 13, "type": "comment", "deleted": True, "parent": 1},
    14: {"id": 14, "type": "comment", "by": "bot", "parent": 1, "text": "spam", "dead": True},
}
STORY = {"objectID": "1", "author": "maya", "created_at": "2026-12-20T09:00:00Z", "title": "Show HN: A kite that maps wind",
         "url": "https://kite.example/a", "points": 90, "num_comments": 5}
COMMENT = {"objectID": "12", "author": "lin", "created_at": "2026-12-20T10:00:00Z", "story_title": "A kite", "story_id": 1,
           "comment_text": "I like <i>kites</i>"}


@pytest.fixture
def web(monkeypatch):
    """Both Hacker News services. web.hits is what a search finds; web.asked holds each request."""
    web = SimpleNamespace(hits=[STORY], asked=[])

    def respond(method, url, params=None, **kwargs):
        web.asked.append((method, url, params))
        if "algolia" in url:
            return httpx.Response(200, json={"nbHits": len(web.hits), "hits": web.hits})
        if url.endswith("topstories.json"):
            return httpx.Response(200, json=[2, 99, 1])
        number = int(url.rsplit("/", 1)[1].removesuffix(".json"))
        return httpx.Response(200, content=json.dumps(ITEMS.get(number)))  # an unknown item is a 200 saying null

    monkeypatch.setattr(httpx, "request", respond)
    return web


def hn(*args):
    result = runner.invoke(app, ["hn", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def test_top_keeps_the_front_page_order_and_skips_an_item_that_is_gone(web):
    stories = hn("top")["stories"]
    assert [story["id"] for story in stories] == [2, 1]
    assert stories[0]["comments"] == 0 and stories[0]["url"] is None
    assert stories[1]["points"] == 90 and stories[1]["discussion"].endswith("item?id=1")


def test_top_asks_only_for_the_stories_it_prints(web):
    hn("top", "-n", "1")
    assert len(web.asked) == 2


def test_search_never_guesses_at_spelling(web):
    """With its default, a search for connectonion answered 102 comments about connections, and none about us."""
    hn("search", "connectonion")
    _, url, params = web.asked[0]
    assert params["typoTolerance"] == "false" and params["advancedSyntax"] == "true"
    assert url.endswith("/search") and params["tags"] == "story" and "numericFilters" not in params


def test_since_limits_the_time_and_puts_the_newest_first(web):
    hn("search", "kite", "--since", "7d", "--page", "2")
    _, url, params = web.asked[0]
    assert url.endswith("/search_by_date") and params["page"] == 1
    assert abs(int(params["numericFilters"].split(">")[1]) - (time.time() - 7 * 86400)) < 60


@pytest.mark.parametrize("since", ["yesterday", "7", "0d", "-1d", "3m"])
def test_a_since_that_is_not_a_time_is_refused_before_any_request(web, since):
    assert runner.invoke(app, ["hn", "search", "kite", f"--since={since}"]).exit_code == 2
    assert not web.asked


def test_comments_say_which_story_they_are_on(web):
    web.hits = [COMMENT]
    [found] = hn("search", "kites", "--comments")["results"]
    assert web.asked[0][2]["tags"] == "comment"
    assert (found["id"], found["on_story"], found["story_id"], found["text"]) == (12, "A kite", 1, "I like kites")


def test_nothing_found_says_so(web):
    web.hits = []
    answer = hn("search", "kite", "--since", "1d")
    assert answer["found"] == 0 and answer["results"] == [] and "longer --since" in answer["note"]


@pytest.mark.parametrize("item", ["1", "https://news.ycombinator.com/item?id=1", "https://news.ycombinator.com/item?id=1#12"])
def test_show_reads_a_discussion_in_the_order_of_the_page(web, item):
    story = hn("show", item)
    assert story["title"] == "Show HN: A kite that maps wind" and story["comments_in_total"] == 5
    assert [comment["id"] for comment in story["comments"]] == [12, 11], "deleted and dead ones have nothing to read"
    assert story["comments"][0]["replies"] == 2 and story["top_level_left_out"] == 0


def test_text_is_plain_and_links_are_whole(web):
    text = hn("show", "1")["comments"][0]["text"]
    assert text == "Isn't it <loud>?\n\nSee https://kite.example/a/long/page"


def test_a_long_discussion_says_how_much_was_left_out(web):
    story = hn("show", "1", "-n", "1")
    assert [comment["id"] for comment in story["comments"]] == [12] and story["top_level_left_out"] == 3


def test_a_comment_can_be_opened_to_read_its_replies(web):
    comment = hn("show", "11")
    assert comment["type"] == "comment" and comment["text"] == "Second." and comment["title"] is None


def test_an_unknown_item_names_the_next_command(web):
    error = runner.invoke(app, ["hn", "show", "999"]).exception
    assert isinstance(error, api.ExperimentError) and "no item 999" in str(error) and "co hn search" in str(error)


@pytest.mark.parametrize("item", ["https://evil.example/item?id=1", "../1", "one"])
def test_what_is_not_an_item_is_refused_before_any_request(web, item):
    assert runner.invoke(app, ["hn", "show", item]).exit_code == 2
    assert not web.asked
