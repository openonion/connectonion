"""#4212: an address in a Bluesky post is a link, and a reply lands in the right thread."""

import json

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments.social import _bluesky_record
from connectonion.cli.main import app

URI = "at://did:plc:them/app.bsky.feed.post/3kabc"
runner = CliRunner()


def _links(text):
    """What each facet covers, cut out of the text the way Bluesky does it, and where it points."""
    raw = text.encode("utf-8")
    return [(raw[f["index"]["byteStart"]:f["index"]["byteEnd"]].decode("utf-8"), f["features"][0]["uri"])
            for f in _bluesky_record(text).get("facets", [])]


@pytest.mark.parametrize("text,addresses", [
    ("新版本 🎉 https://docs.example.com/a?b=1#c 看看", ["https://docs.example.com/a?b=1#c"]),
    ("See https://a.example, and (https://b.example/x).", ["https://a.example", "https://b.example/x"]),
    ("https://en.example/wiki/Onion_(film)", ["https://en.example/wiki/Onion_(film)"]),
    ("no address here, only example.com", []),
])
def test_each_address_is_marked_in_bytes_without_the_punctuation(text, addresses):
    assert _links(text) == [(address, address) for address in addresses]


def test_a_post_without_an_address_carries_no_facets():
    assert "facets" not in _bluesky_record("hello")


@pytest.fixture
def bluesky(monkeypatch):
    """Bluesky's four endpoints; `posts` is what getPosts answers."""
    monkeypatch.setattr(environment, "setting", lambda name: None if name == "BLUESKY_PDS" else "value")
    calls, posts = [], []

    def respond(method, url, **kwargs):
        calls.append((url.rsplit("/", 1)[1], kwargs))
        if url.endswith("createSession"):
            return httpx.Response(200, json={"did": "did:plc:me", "accessJwt": "token"})
        return httpx.Response(200, json={"posts": posts} if url.endswith("getPosts") else {"notifications": []})
    monkeypatch.setattr(httpx, "request", respond)
    return calls, posts


def test_a_reply_to_a_first_post_starts_the_thread_there(bluesky):
    calls, posts = bluesky
    posts.append({"uri": URI, "cid": "c1", "record": {"text": "Question"}})
    assert runner.invoke(app, ["bluesky", "reply", URI, "Thanks", "--yes"]).exit_code == 0
    here = {"uri": URI, "cid": "c1"}
    assert calls[-1][1]["json"]["record"]["reply"] == {"root": here, "parent": here}
    assert calls[-1][1]["json"]["repo"] == "did:plc:me"


def test_a_reply_deeper_down_keeps_the_threads_first_post(bluesky):
    calls, posts = bluesky
    root = {"uri": "at://did:plc:me/app.bsky.feed.post/1", "cid": "c0"}
    posts.append({"uri": URI, "cid": "c1", "record": {"reply": {"root": root, "parent": root}}})
    assert runner.invoke(app, ["bluesky", "reply", URI, "Thanks", "--yes"]).exit_code == 0
    assert calls[-1][1]["json"]["record"]["reply"] == {"root": root, "parent": {"uri": URI, "cid": "c1"}}


def test_a_post_that_is_gone_publishes_nothing(bluesky):
    calls, _ = bluesky
    result = runner.invoke(app, ["bluesky", "reply", URI, "Thanks", "--yes"])
    assert result.exit_code == 1
    assert "createRecord" not in [name for name, _ in calls]


def test_a_reply_previews_without_credentials_and_names_the_post(bluesky):
    calls, _ = bluesky
    preview = json.loads(runner.invoke(app, ["bluesky", "reply", URI, "Thanks"]).stdout)
    assert preview["target"] == {"uri": URI} and not calls


def test_a_web_address_is_refused_before_any_request(bluesky):
    calls, _ = bluesky
    result = runner.invoke(app, ["bluesky", "reply", "https://bsky.app/profile/a/post/3k", "Thanks", "--yes"])
    assert result.exit_code == 2 and not calls


def test_replies_asks_only_for_replies_and_mentions(bluesky):
    calls, _ = bluesky
    assert runner.invoke(app, ["bluesky", "replies"]).exit_code == 0
    assert calls[-1][0] == "app.bsky.notification.listNotifications"
    assert calls[-1][1]["params"]["reasons"] == ["reply", "mention"]
