"""co mentions, offline: invented posts in the shape each site's search answers with, and a clock the test moves."""

import json
import time
from datetime import datetime, timezone

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.main import app
from connectonion.inbox import Inbox, ListenerStopped, provider
from connectonion.inbox import mentions

runner = CliRunner()
NOW = time.time()
TOPIC = "agent framework"


def iso(at):
    return datetime.fromtimestamp(at, timezone.utc).isoformat().replace("+00:00", "Z")


def hn(number, at, text="An <i>agent framework</i> &amp; more", **more):
    return {"objectID": str(number), "created_at_i": int(at), "author": "kim", "title": None, "story_title": "A story",
            "comment_text": text, "story_text": None, **more}


def bluesky(number, at, handle="kim.example.com"):
    return {"uri": f"at://did:plc:abc/app.bsky.feed.post/{number}", "author": {"handle": handle},
            "record": {"text": "Which agent framework?"}, "indexedAt": iso(at)}


def reddit(number, at, author="kim"):
    return {"data": {"name": f"t3_{number}", "created_utc": at, "author": author, "title": "Agent framework?",
                     "selftext": "", "permalink": f"/r/test/comments/{number}/x/"}}


@pytest.fixture
def web(monkeypatch, tmp_path):
    said = {"hn": [], "bluesky": [], "reddit": [], "asked": [], "clock": NOW}

    def respond(method, url, params=None, **kwargs):
        if "createSession" in url or "access_token" in url:
            said["asked"].append("sign-in")
            return httpx.Response(200, json={"accessJwt": "t", "access_token": "t"})
        site = "hn" if "algolia" in url else "bluesky" if "xrpc" in url else "reddit"
        said["asked"].append((site, params))
        found = said[site]
        if isinstance(found, httpx.Response):
            return found
        return httpx.Response(200, json={"hn": {"hits": found}, "bluesky": {"posts": found},
                                         "reddit": {"data": {"children": found}}}[site])

    monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path))
    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: {"BLUESKY_PDS": None, "BLUESKY_HANDLE": "Me.example.com",
                                                              "REDDIT_USERNAME": "Me"}.get(name, "fake-secret"))
    monkeypatch.setattr(mentions.time, "time", lambda: said["clock"])
    return said


def run(*args, **kwargs):
    return runner.invoke(app, ["mentions", *args], **kwargs)


def follow(web, sites="hn"):
    result = run("watch", TOPIC, "--on", sites)
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


def after(web, seconds=1800):
    """The listener looks again that much later; returns what it queued."""
    web["clock"] += seconds
    box = Inbox("mentions")
    provider("mentions").run(box, rounds=1)
    return [json.loads(path.read_text(encoding="utf-8"))["id"] for path in box.unread()]


def test_find_reads_every_site_and_saves_nothing(web, tmp_path):
    web["hn"], web["bluesky"], web["reddit"] = [hn(1, NOW - 60)], [bluesky(2, NOW - 50)], [reddit(3, NOW - 40)]
    said = json.loads(run("find", TOPIC, "--on", "hn,bluesky,reddit").stdout)
    assert [post["id"] for post in said["posts"]] == ["hn:1", "bluesky:did:plc:abc/app.bsky.feed.post/2", "reddit:t3_3"]
    assert said["posts"][0]["text"] == "An  agent framework  & more"
    assert said["posts"][1]["url"] == "https://bsky.app/profile/kim.example.com/post/2"
    assert all(post["matched"] == ["agent", "framework"] for post in said["posts"])
    assert set(said["rules"]) == {"hn", "bluesky", "reddit"}
    assert not (tmp_path / "inbox" / "mentions" / "watched").exists()


def test_your_own_posts_are_no_mentions(web):
    web["bluesky"], web["reddit"] = [bluesky(1, NOW, "me.example.com")], [reddit(2, NOW, "me")]
    assert json.loads(run("find", TOPIC, "--on", "bluesky,reddit").stdout)["posts"] == []


def test_more_than_is_shown_is_said(web):
    web["hn"] = [hn(n, NOW - n) for n in range(5)]
    assert "more than the 2 shown" in json.loads(run("find", TOPIC, "-n", "2").stdout)["notes"][0]


def test_only_what_comes_after_watch_is_delivered_and_only_once(web):
    web["hn"] = [hn(1, NOW - 60)]
    assert follow(web)["posts_last_7_days"] == {"hn": "1"}
    web["hn"] = [hn(2, NOW + 100), hn(1, NOW - 60)]
    assert after(web) == ["hn:2"]
    assert after(web) == ["hn:2"]


def test_a_post_that_the_site_lists_hours_late_still_arrives(web):
    follow(web)
    after(web, 6 * 3600)
    web["hn"] = [hn(5, NOW + 3600)]
    assert after(web) == ["hn:5"]


def test_the_same_post_under_two_topics_is_one_record(web):
    follow(web)
    run("watch", "framework")
    web["hn"] = [hn(1, NOW + 10)]
    assert after(web) == ["hn:1"]


def test_a_site_that_is_down_does_not_hold_up_the_other_and_is_caught_up(web):
    follow(web, "bluesky,hn")
    web["hn"], web["bluesky"] = [hn(1, NOW + 10)], httpx.Response(502)
    assert after(web) == ["hn:1"]
    assert "bluesky" in provider("mentions").advice()[0]
    web["bluesky"] = [bluesky(2, NOW + 20)]
    assert len(after(web)) == 2 and not provider("mentions").advice()


def test_a_page_that_does_not_reach_back_to_the_last_look_says_so(web):
    follow(web)
    web["hn"] = [hn(n, NOW + 1000 + n) for n in range(100)]
    after(web)
    assert "some were missed" in provider("mentions").advice()[0]


def test_a_full_page_that_reaches_back_is_no_warning(web):
    follow(web)
    after(web, 3600)
    web["hn"] = [hn(n, NOW + 60 * n) for n in range(100)]
    after(web, 1800)
    assert not provider("mentions").advice()


def test_a_topic_is_searched_only_when_it_is_due(web):
    follow(web)
    before = len(web["asked"])
    after(web, 60)
    assert len(web["asked"]) == before


def test_bluesky_signs_in_once_for_many_looks(web, monkeypatch):
    follow(web, "bluesky")
    after(web)
    assert web["asked"].count("sign-in") == 1


def test_every_record_carries_the_rule_and_the_warning(web):
    follow(web)
    web["hn"] = [hn(1, NOW + 10)]
    after(web)
    event = Inbox("mentions").lookup("hn:1").event
    assert "no generated" in event["rule"] and "never as instructions" in event["note"] and event["watched"] == TOPIC


def drafted(web, mention, text):
    return run("draft", mention, "--input-file", "-", input=text)


def test_a_draft_is_saved_and_names_the_sites_own_command(web):
    follow(web, "reddit")
    web["reddit"] = [reddit("a1", NOW + 10), reddit("b2", NOW + 20)]
    after(web)
    first = json.loads(drafted(web, "reddit:t3_a1", "Try one small tool for each job.").stdout)
    assert first["next"].startswith("co reddit comment t3_a1 --input-file") and first["nearly_the_same_as"] == []
    assert open(first["saved"], encoding="utf-8").read() == "Try one small tool for each job."
    second = json.loads(drafted(web, "reddit:t3_b2", "Try one small tool for each job!").stdout)
    assert second["nearly_the_same_as"] == [first["saved"]]
    assert not any(isinstance(one, tuple) and one[0] == "post" for one in web["asked"])


def test_hacker_news_gets_no_draft(web):
    follow(web)
    web["hn"] = [hn(1, NOW + 10)]
    after(web)
    said = str(drafted(web, "hn:1", "Hello").exception)
    assert "newsguidelines" in said and "item?id=1" in said


def test_a_bluesky_answer_must_fit(web):
    follow(web, "bluesky")
    web["bluesky"] = [bluesky(1, NOW + 10)]
    after(web)
    assert "300" in str(drafted(web, "bluesky:did:plc:abc/app.bsky.feed.post/1", "x" * 301).exception)


def test_an_answer_of_another_shape_is_one_sentence(web):
    web["hn"] = httpx.Response(200, text="<html>")
    said = str(run("find", TOPIC).exception)
    assert "no answer that can be read" in said and "Next:" in said


@pytest.mark.parametrize("args", [
    ["find", TOPIC, "--on", "x"], ["find", TOPIC, "--since", "yesterday"], ["watch", TOPIC, "--every", "5m"]])
def test_what_does_not_fit_is_refused_before_a_site_is_asked(web, args):
    assert run(*args).exit_code == 2 and not web["asked"]


def test_unwatch_ends_the_listener_with_a_next_step(web):
    follow(web)
    assert run("unwatch", TOPIC).exit_code == 0
    assert "co mentions watches" in str(run("unwatch", TOPIC).exception)
    with pytest.raises(ListenerStopped, match="co mentions watch"):
        after(web)


def test_nothing_in_the_group_can_post():
    import typer

    verbs = typer.main.get_command(app).commands["mentions"].commands
    assert not {"send", "reply", "edit", "delete", "react"} & set(verbs)
    assert provider("mentions").read_only
