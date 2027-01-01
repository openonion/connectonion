"""co producthunt, offline: invented launches and comments in the shape of Product Hunt's published schema."""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import typer
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import producthunt
from connectonion.cli.main import app

runner = CliRunner()
NOW = datetime.now(timezone.utc)


def stamp(hours):
    return (NOW - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def page(*nodes, more=None):
    return {"pageInfo": {"hasNextPage": bool(more), "endCursor": more}, "edges": [{"node": node} for node in nodes]}


def comment(number, hours, *replies, more=None):
    return {"id": number, "createdAt": stamp(hours), "body": f"text {number}", "replies": page(*replies, more=more)}


def reply(number, hours):
    return {"id": number, "createdAt": stamp(hours), "body": f"text {number}"}


def launch(*comments, more=None):
    return {"post": {"name": "Onion Helper", "commentsCount": 9, "comments": page(*comments, more=more)}}


@pytest.fixture
def site(monkeypatch):
    said = {"asked": [], "answers": []}

    def respond(url, json=None, headers=None, **kwargs):
        said["asked"].append((json, headers))
        answer = said["answers"].pop(0)
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json={"data": answer})

    monkeypatch.setattr(httpx, "post", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: "invented-token")
    return said


def run(*args):
    return runner.invoke(app, ["producthunt", *args])


def asked(site, number=0):
    return site["asked"][number][0]["variables"]


def test_today_begins_at_midnight_pacific_and_shows_the_featured_ones(site):
    site["answers"] = [{"posts": page({"slug": "onion-helper"}, more="c1")}]
    said = json.loads(run("today").stdout)
    assert said["launches"] == [{"slug": "onion-helper"}] and said["next"] == "c1"
    since = datetime.fromisoformat(said["since"])
    assert (since.hour, since.minute) == (0, 0) and since.utcoffset() in (timedelta(hours=-8), timedelta(hours=-7))
    assert asked(site)["featured"] is True and asked(site)["order"] == "RANKING"


def test_all_launches_are_asked_for_without_a_filter(site):
    site["answers"] = [{"posts": page()}]
    assert json.loads(run("today", "--all").stdout)["featured_only"] is False
    assert asked(site)["featured"] is None


def test_an_empty_topic_points_to_the_slugs(site):
    site["answers"] = [{"posts": page()}]
    result = run("search", "--topic", "developer-tool")
    assert "co producthunt topics developer" in result.stderr
    assert json.loads(result.stdout)["launches"] == []


def test_topics_are_found_by_name(site):
    site["answers"] = [{"topics": page({"slug": "developer-tools"})}]
    assert json.loads(run("topics", "developer").stdout) == [{"slug": "developer-tools"}]


def test_a_new_reply_under_an_old_comment_is_found(site):
    site["answers"] = [launch(comment("1", 5), more="c1"), launch(comment("2", 40, reply("3", 0.2)))]
    said = json.loads(run("comments", "onion-helper", "--since", "1h").stdout)
    assert [one["id"] for one in said["comments"]] == ["3"]
    assert (said["comments_read"], said["comments_total"], said["all_read"]) == (3, 9, True)
    assert asked(site, 1)["after"] == "c1"


def test_comments_and_replies_come_newest_first(site):
    site["answers"] = [launch(comment("1", 3, reply("2", 1)), comment("3", 2))]
    assert [one["id"] for one in json.loads(run("comments", "7").stdout)["comments"]] == ["2", "3", "1"]


def test_reading_stops_after_five_pages_and_says_so(site):
    site["answers"] = [launch(comment(str(n), n), more=f"c{n}") for n in range(9)]
    assert json.loads(run("comments", "7").stdout)["all_read"] is False
    assert len(site["asked"]) == 5


def test_a_long_reply_thread_is_not_called_complete(site):
    site["answers"] = [launch(comment("1", 3, reply("2", 1), more="r1"))]
    assert json.loads(run("comments", "7").stdout)["all_read"] is False


@pytest.mark.parametrize("post,chosen", [
    ("onion-helper", {"slug": "onion-helper"}), ("123", {"id": "123"}),
    ("https://www.producthunt.com/posts/onion-helper", {"slug": "onion-helper"}),
    ("https://www.producthunt.com/posts/onion-helper/?utm=x", {"slug": "onion-helper"}),
    ("https://www.producthunt.com/products/onion?launch=onion-helper", {"slug": "onion-helper"})])
def test_a_launch_can_be_named_three_ways(post, chosen):
    assert producthunt.which(post) == chosen


@pytest.mark.parametrize("args", [
    ["show", "https://example.com/posts/onion-helper"], ["show", "https://www.producthunt.com/products/onion"],
    ["comments", "7", "--since", "yesterday"], ["search", "--topic", "ai", "--since", "2026-13-01"], ["today", "-n", "21"]])
def test_what_does_not_fit_is_refused_before_the_site_is_asked(site, args):
    assert run(*args).exit_code == 2 and not site["asked"]


def test_a_day_is_a_launch_day_and_an_age_is_counted_back():
    assert producthunt.moment("2026-07-01", NOW).utcoffset() == timedelta(hours=-7)
    assert producthunt.moment("90m", NOW) == NOW - timedelta(minutes=90)
    with pytest.raises(typer.BadParameter):
        producthunt.moment("1w", NOW)


@pytest.mark.parametrize("answer,said", [
    (httpx.Response(429, headers={"X-Rate-Limit-Reset": "540"}), "in 9 minutes"),
    (httpx.Response(429), "in 15 minutes"),
    (httpx.Response(401, json={"errors": [{"error": "invalid_oauth_token"}]}), "PRODUCTHUNT_TOKEN"),
    (httpx.Response(200, json={"errors": [{"message": "Field is gone"}]}), "Field is gone"),
    (httpx.Response(502, text="<html>"), "HTTP 502"), (httpx.Response(200, json=[]), "no reason given"),
    ({"post": None}, "No launch")])
def test_a_failure_is_one_line_with_a_next_step(site, answer, said):
    site["answers"] = [answer]
    text = str(run("show", "onion-helper").exception)
    assert said in text and "Next:" in text and "invented-token" not in text
