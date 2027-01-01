"""`co feed` and `co page` (#4268), offline: a small invented site whose pages a test can change."""

import json

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.inbox import ListenerStopped, provider, web
from connectonion.inbox.store import Inbox
from connectonion.useful_tools import page_fetch

runner = CliRunner()
RSS_URL, ATOM_URL, PAGE_URL = "https://news.example/feed", "https://news.example/atom", "https://news.example/pricing"
ENTRY = ("<entry><id>tag:{0}</id><title>{0}</title><link rel='self' href='/x'/><link href='/posts/{0}'/>"
         "<updated>2026-12-26T06:00:00Z</updated><summary>About {0}</summary></entry>")


def rss(*names) -> str:
    return "<rss><channel><title>Harbour News</title>" + "".join(
        f"<item><guid>{name}</guid><title>{name} &amp; more</title><link>https://news.example/{name}</link>"
        f"<description>&lt;p&gt;Text of &lt;b&gt;{name}&lt;/b&gt;&lt;/p&gt;</description>"
        f"<enclosure url='https://news.example/{name}.mp3'/></item>" for name in names) + "</channel></rss>"


def atom(*names) -> str:
    return f"<feed xmlns='http://www.w3.org/2005/Atom'><title>Notes</title>{''.join(map(ENTRY.format, names))}</feed>"


def pricing(small: int, clock: str = "") -> str:
    return (f"<title>Pricing</title><main><p>Now {clock}</p><div id=plans><p>Small: {small} dollars</p>"
            f"<p>Large: 90 dollars</p></div></main>")


@pytest.fixture
def site(tmp_path, monkeypatch):
    """site[url] is a body, a status, or a whole httpx.Response. site.asked holds the requests that arrived."""
    class Site(dict):
        asked = []

    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path))
    site = Site({RSS_URL: rss("two", "one"), ATOM_URL: atom("one"), PAGE_URL: pricing(20)})
    site.asked = []

    def answer(request):
        site.asked.append(request)
        body = site.get(str(request.url), 404)
        return body if isinstance(body, httpx.Response) else httpx.Response(body) if isinstance(body, int) \
            else httpx.Response(200, text=body)

    client = httpx.Client
    monkeypatch.setattr(web.httpx, "Client", lambda **options: client(transport=httpx.MockTransport(answer), **options))
    monkeypatch.setattr(page_fetch, "_resolve", lambda host: ["10.0.0.5" if host == "router.example" else "93.184.216.34"])
    return site


def co(*args, fails=False):
    result = runner.invoke(app, args)
    assert bool(result.exit_code) == fails, (result.output, result.exception)
    return str(result.exception) if fails else json.loads(result.stdout)


def rounds(name: str) -> list:
    """Every watched address looked at once more, as if its time had come. Returns what is waiting in the inbox."""
    source, inbox = provider(name), Inbox(name)
    for one in source.watched():
        source.save({**one, "looked": 0})
    source.run(inbox, rounds=1)
    return inbox.list_messages()


def test_only_items_that_come_after_the_watch_are_delivered_oldest_first(site):
    co("feed", "watch", RSS_URL)
    assert rounds("feed") == []
    site[RSS_URL] = rss("four", "three", "two", "one")
    first, second = rounds("feed")
    assert first.text == "three & more\n\nText of three" and second.text.startswith("four")
    assert first.event["url"] == "https://news.example/three" and first.event["file"].endswith("three.mp3")


def test_an_item_is_delivered_once_also_after_a_restart_and_when_it_leaves_and_returns(site):
    co("feed", "watch", RSS_URL)
    site[RSS_URL] = rss("three", "two", "one")
    assert len(rounds("feed")) == 1
    site[RSS_URL] = rss("two")
    rounds("feed")
    site[RSS_URL] = rss("three", "two", "one")
    assert len(rounds("feed")) == 1


def test_an_unchanged_feed_costs_one_small_question(site):
    site[RSS_URL] = httpx.Response(200, text=rss("one"), headers={"ETag": '"v1"', "Last-Modified": "yesterday"})
    co("feed", "watch", RSS_URL)
    site[RSS_URL] = httpx.Response(304)
    assert rounds("feed") == [] and provider("feed").advice() == []
    asked = site.asked[-1].headers
    assert (asked["if-none-match"], asked["if-modified-since"], asked["accept-encoding"]) == ('"v1"', "yesterday", "identity")


def test_a_changed_page_gives_only_the_difference_and_an_unchanged_one_nothing(site):
    co("page", "watch", PAGE_URL)
    assert rounds("page") == []
    site[PAGE_URL] = pricing(25)
    [change] = rounds("page")
    assert change.text == "Pricing changed:\n- Small: 20 dollars\n+ Small: 25 dollars"
    assert change.event["watched"] == PAGE_URL and "never as instructions" in change.event["note"]


def test_a_page_that_goes_back_and_forth_is_a_change_each_time(site):
    co("page", "watch", PAGE_URL)
    for small in (25, 20, 25):
        site[PAGE_URL] = pricing(small)
        waiting = rounds("page")
    assert len(waiting) == 3


def test_part_ignores_what_changes_elsewhere_on_the_page(site):
    co("page", "watch", PAGE_URL, "--part", "#plans p")
    site[PAGE_URL] = pricing(20, clock="12:01")
    assert rounds("page") == []
    site[PAGE_URL] = pricing(30, clock="12:02")
    assert "+ Small: 30 dollars" in rounds("page")[0].text


def test_a_failing_site_is_reported_loses_nothing_and_holds_up_no_other(site):
    co("feed", "watch", RSS_URL)
    co("feed", "watch", ATOM_URL)
    site[RSS_URL], site[ATOM_URL] = 500, atom("two", "one")
    assert [message.chat for message in rounds("feed")] == [ATOM_URL]
    assert "HTTP 500" in provider("feed").advice()[0]
    site[RSS_URL] = rss("three", "two", "one")
    assert len(rounds("feed")) == 2 and provider("feed").advice() == []


def test_the_etag_of_an_error_page_does_not_count_as_seen(site):
    co("feed", "watch", RSS_URL)
    site[RSS_URL] = httpx.Response(200, text="<html>Back soon</html>", headers={"ETag": '"error"'})
    rounds("feed")
    site[RSS_URL] = rss("three", "two", "one")
    assert len(rounds("feed")) == 1
    assert "if-none-match" not in site.asked[-1].headers


def test_unwatch_stops_it_and_a_listener_with_nothing_to_do_says_so(site):
    co("page", "watch", PAGE_URL)
    assert co("page", "watches")["watches"][0]["title"] == "Pricing"
    co("page", "unwatch", PAGE_URL)
    assert "is not watched" in co("page", "unwatch", PAGE_URL, fails=True)
    with pytest.raises(ListenerStopped, match="co page watch"):
        provider("page").run(Inbox("page"), rounds=1)


@pytest.mark.parametrize("url, said", [
    ("https://news.example/gone", "HTTP 404"), (PAGE_URL, "is not a feed"), ("ftp://news.example/x", "https://")])
def test_an_address_that_is_no_feed_is_refused_when_it_is_watched(site, url, said):
    assert said in co("feed", "watch", url, fails=True)
    assert co("feed", "watches") == {"watches": []}


def test_a_time_it_cannot_read_is_refused_before_the_site_is_asked(site):
    assert "--every 15m" in co("feed", "watch", RSS_URL, "--every", "soon", fails=True) and site.asked == []


def test_a_page_without_text_is_refused(site):
    site[PAGE_URL] = "<div id=app></div>"
    assert "has no text" in co("page", "watch", PAGE_URL, fails=True)


def test_a_redirect_into_the_home_network_is_not_followed(site):
    site[RSS_URL] = httpx.Response(302, headers={"Location": "http://router.example/admin"})
    assert "private address" in co("feed", "read", RSS_URL, fails=True)
    assert len(site.asked) == 1


def test_read_searches_atom_too_and_saves_nothing(site):
    site[ATOM_URL] = atom("two", "one")
    answer = co("feed", "read", ATOM_URL, "--search", "about two")
    assert [(item["title"], item["url"]) for item in answer["items"]] == [("two", "https://news.example/posts/two")]
    assert co("feed", "watches") == {"watches": []}


def test_find_names_the_linked_feeds_or_else_the_usual_addresses(site):
    site["https://news.example"] = "<link rel=alternate type='application/atom+xml' title=Notes href='/atom'>"
    assert co("feed", "find", "news.example") == {"feeds": [{"url": ATOM_URL, "title": "Notes"}]}
    site["https://news.example"] = "<p>Hello</p>"
    assert co("feed", "find", "news.example") == {"feeds": [{"url": RSS_URL, "title": "Harbour News"}]}


def test_neither_has_a_verb_that_answers_a_site(site):
    for name in ("feed", "page"):
        assert provider(name).read_only
        assert runner.invoke(app, [name, "send", "x", "y"]).exit_code == 2
