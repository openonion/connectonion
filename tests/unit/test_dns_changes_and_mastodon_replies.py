"""#4212: Cloudflare could only be read, and nobody could be answered on Mastodon."""

import json

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.main import app

runner = CliRunner()
ZONE = "0" * 32
RECORD = {"id": "r1", "type": "A", "name": "shop.example.com", "content": "203.0.113.10", "ttl": 300, "proxied": True}
POST = {"id": "9", "url": "https://social.example/@ada/9", "visibility": "private", "spoiler_text": "",
        "account": {"acct": "ada@social.example"}}


@pytest.fixture
def asked(monkeypatch):
    requests = []

    def respond(method, url, **kwargs):
        requests.append((method, url.split("/v4/")[-1].split("/api/v1/")[-1], kwargs))
        answer = POST if "statuses/" in url else {"success": True, "result": RECORD}
        return httpx.Response(200, json=answer)

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: {"MASTODON_URL": "https://social.example"}.get(name, "secret"))
    return requests


def run(*args):
    return runner.invoke(app, list(args))


def test_adding_a_record_previews_without_asking_cloudflare(asked):
    add = ("cloudflare", "dns-add", ZONE, "A", "shop.example.com", "203.0.113.10")
    body = json.loads(run(*add).stdout)["body"]
    assert body == {"type": "A", "name": "shop.example.com", "content": "203.0.113.10", "ttl": 1} and asked == []
    assert run(*add, "--no-proxied", "--yes").exit_code == 0
    assert asked[0][:2] == ("POST", f"zones/{ZONE}/dns_records")
    assert asked[0][2]["json"] == {**body, "proxied": False}


def test_a_mail_record_without_a_priority_is_not_sent(asked):
    assert run("cloudflare", "dns-add", ZONE, "MX", "example.com", "mail.example.com", "--yes").exit_code != 0
    assert asked == []
    assert run("cloudflare", "dns-add", ZONE, "MX", "example.com", "mail.example.com", "--priority", "0", "--yes").exit_code == 0
    assert asked[0][2]["json"]["priority"] == 0


def test_the_preview_of_a_change_names_the_record_and_its_present_value(asked):
    preview = json.loads(run("cloudflare", "dns-change", ZONE, "r1", "--content", "203.0.113.20").stdout)
    assert preview["target"]["now"] == {name: RECORD[name] for name in ("type", "name", "content", "ttl", "proxied")}
    assert [method for method, *_ in asked] == ["GET"]


def test_a_change_touches_only_what_was_asked_and_prints_what_it_was(asked):
    result = run("cloudflare", "dns-change", ZONE, "r1", "--content", "203.0.113.20", "--yes")
    assert json.loads(result.stdout)["before"]["content"] == "203.0.113.10"
    assert asked[1][:2] == ("PATCH", f"zones/{ZONE}/dns_records/r1")
    assert asked[1][2]["json"] == {"type": "A", "name": "shop.example.com", "ttl": 300, "content": "203.0.113.20"}


def test_the_proxy_can_be_turned_off(asked):
    assert run("cloudflare", "dns-change", ZONE, "r1", "--no-proxied", "--yes").exit_code == 0
    assert asked[1][2]["json"]["proxied"] is False


def test_a_change_of_nothing_asks_nothing(asked):
    assert run("cloudflare", "dns-change", ZONE, "r1", "--yes").exit_code != 0
    assert asked == []


@pytest.mark.parametrize("args,path", [([], "accounts/a1/pages/projects"),
                                       (["my-site"], "accounts/a1/pages/projects/my-site/deployments")])
def test_pages_lists_projects_or_one_project_s_deployments(asked, args, path):
    assert run("cloudflare", "pages", *args, "--account", "a1").exit_code == 0
    assert asked[0][:2] == ("GET", path)


def test_a_reply_names_the_author_and_keeps_the_audience(asked):
    preview = json.loads(run("mastodon", "reply", "9", "Thanks!").stdout)
    assert preview["body"] == {"status": "@ada@social.example Thanks!", "in_reply_to_id": "9", "visibility": "private"}
    assert [method for method, *_ in asked] == ["GET"]
    assert run("mastodon", "reply", "9", "Thanks!", "--yes").exit_code == 0
    assert asked[-1][:2] == ("POST", "statuses") and asked[-1][2]["json"] == preview["body"]


def test_a_content_warning_is_kept(asked, monkeypatch):
    monkeypatch.setitem(POST, "spoiler_text", "food")
    assert json.loads(run("mastodon", "reply", "9", "Yum").stdout)["body"]["spoiler_text"] == "food"


def test_replies_asks_for_mentions_only(asked):
    assert run("mastodon", "replies", "-n", "5", "--before", "88").exit_code == 0
    assert asked[0][1] == "notifications"
    assert asked[0][2]["params"] == {"types[]": "mention", "limit": 5, "max_id": "88"}
