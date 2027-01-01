"""`co klaviyo` (#4378), offline: invented segments, results and drafts in the shapes of Klaviyo's OpenAPI file."""

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api, klaviyo
from connectonion.cli.main import app

runner = CliRunner()


def _segment(number):
    return {"type": "segment", "id": f"Seg{number:02}",
            "attributes": {"name": f"Segment {number}", "updated": "2026-11-01T00:00:00+00:00", "is_active": True}}


def _campaign(wanted, name):
    return {"type": "campaign", "id": wanted, "attributes": {"created_at": "2026-12-01T00:00:00+00:00", "definition": {"name": name}}}


def _result(campaign, opened):
    return {"groupings": {"campaign_id": campaign, "campaign_message_id": "m", "send_channel": "email"},
            "statistics": {"opens_unique": opened}}


@pytest.fixture
def shop(monkeypatch, tmp_path):
    """Klaviyo, with answers a test can replace. shop.calls holds (method, path, params, body, headers)."""
    sender = {"default_sender_name": "Example Shop", "default_sender_email": "shop@example.com"}
    shop = SimpleNamespace(calls=[], fail={}, segments=[_segment(n) for n in range(12)], answers={
        "accounts": {"data": [{"attributes": {"contact_information": sender}}]},
        "segments/Seg03": {"data": {"attributes": {"name": "Segment 3", "profile_count": 42}}},
        "metrics": {"data": [{"id": "M1", "attributes": {"name": "Opened Email"}}, {"id": "M2", "attributes": {"name": "Placed Order"}}]},
        "campaign-values-reports": {"data": {"attributes": {"results": [_result("A", 5.0), _result("C", 7.0), _result("C", 8.0)]}}},
        "campaigns": {"data": [_campaign("C", "Newest"), _campaign("B", "Never sent"), _campaign("A", "Oldest")]},
        "templates": {"data": {"id": "T1"}}})

    def respond(method, url, headers=None, params=None, json=None, **kwargs):
        path = url.removeprefix(klaviyo.API + "/")
        shop.calls.append(SimpleNamespace(method=method, path=path, params=params, body=json, headers=headers))
        if (method, path) in shop.fail:
            code, detail = shop.fail[method, path]
            return httpx.Response(code, json={"errors": [{"detail": detail}]})
        if path == "segments":
            start = int(params.get("page[cursor]", 0))
            more = f"{url}?sort=-updated&page%5Bcursor%5D={start + 10}" if start + 10 < len(shop.segments) else None
            return httpx.Response(200, json={"data": shop.segments[start:start + 10], "links": {"next": more}})
        if (method, path) == ("POST", "campaigns"):
            return httpx.Response(201, json={"data": {"id": "01NEW"}})
        return httpx.Response(200, json=shop.answers[path])

    monkeypatch.setenv("KLAVIYO_API_KEY", "pk_invented")
    monkeypatch.setattr(api.httpx, "request", respond)
    shop.file = tmp_path / "mail.html"
    shop.file.write_text("<p>Back in stock. {% unsubscribe %}</p>", encoding="utf-8")
    return shop


def co(*args):
    result = runner.invoke(app, ["klaviyo", *map(str, args)])
    return result.exit_code, json.loads(result.stdout) if result.exit_code == 0 else str(result.exception)


def drafted(shop, *more, segment="Seg03"):
    return co("draft", "--segment", segment, "--subject", "Back in stock", "--input-file", shop.file, *more)


def test_segments_are_read_past_the_first_page(shop):
    code, found = co("segments", "-n", 11)
    assert code == 0 and [one["id"] for one in found] == [f"Seg{n:02}" for n in range(11)]
    assert [call.params.get("page[cursor]") for call in shop.calls] == [None, "10"]


def test_a_report_is_asked_once_and_gets_its_names_from_the_campaign_list(shop):
    code, found = co("report", "--last", 5)
    assert code == 0 and [one["name"] for one in found["campaigns"]] == ["Newest", "Oldest"]
    assert [row["opens_unique"] for row in found["campaigns"][0]["results"]] == [7.0, 8.0]
    assert len([call for call in shop.calls if call.path == "campaign-values-reports"]) == 1


def test_a_report_holds_only_as_many_campaigns_as_asked(shop):
    assert [one["id"] for one in co("report", "--last", 1)[1]["campaigns"]] == ["C"]


def _asked(shop):
    return next(call.body for call in shop.calls if call.path == "campaign-values-reports")["data"]["attributes"]


def test_orders_are_counted_with_the_placed_order_metric(shop):
    co("report")
    assert _asked(shop)["conversion_metric_id"] == "M2" and "conversion_value" in _asked(shop)["statistics"]


def test_an_account_without_orders_still_gets_opens_and_is_told_why(shop):
    shop.answers["metrics"]["data"].pop()
    code, found = co("report")
    assert code == 0 and "orders are left out" in found["note"]
    assert "opens_unique" in _asked(shop)["statistics"] and "conversion_value" not in _asked(shop)["statistics"]


def test_an_account_without_any_metric_has_no_report(shop):
    shop.answers["metrics"]["data"].clear()
    code, said = co("report")
    assert code == 1 and "no results to read" in said


def test_a_draft_is_only_previewed_without_yes(shop):
    code, shown = drafted(shop)
    assert code == 0 and shown["target"] == {"segment": "Segment 3", "people_in_it": 42}
    assert shown["body"]["from_email"] == "shop@example.com" and {call.method for call in shop.calls} == {"GET"}


def test_a_draft_holds_the_mail_unchanged_and_one_segment_and_prints_its_link(shop):
    code, made = drafted(shop, "--yes")
    assert code == 0 and made == {"draft": "01NEW", "sent": False, "open": "https://www.klaviyo.com/campaign/01NEW/wizard"}
    template, campaign = (call.body["data"]["attributes"] for call in shop.calls if call.method == "POST")
    assert template["html"] == shop.file.read_text(encoding="utf-8")
    assert campaign["audiences"] == [{"temporary_id": "readers", "included": ["Seg03"]}]
    details = campaign["messages"][0]["variations"][0]["definition"]["details"]
    assert details["template_id"] == "T1" and details["subject"] == "Back in stock"


def test_nothing_in_the_source_can_send_or_schedule():
    source = Path(klaviyo.__file__).read_text(encoding="utf-8")
    assert "send-job" not in source and "schedule" not in source


def test_a_mail_that_is_not_html_is_refused_before_klaviyo_is_asked(shop):
    shop.file.write_text("# Back in stock", encoding="utf-8")
    code, said = drafted(shop, "--yes")
    assert code == 1 and "HTML" in said and not shop.calls


def test_an_unknown_segment_is_refused_before_anything_is_made(shop):
    shop.fail["GET", "segments/nope"] = (404, "A segment with id nope does not exist.")
    code, said = drafted(shop, "--yes", segment="nope")
    assert code == 1 and "co klaviyo segments" in said and {call.method for call in shop.calls} == {"GET"}


def test_a_refused_campaign_says_which_template_was_left_behind(shop):
    shop.fail["POST", "campaigns"] = (400, "The sender is not verified.")
    code, said = drafted(shop, "--yes")
    assert code == 1 and "template T1" in said and "The sender is not verified." in said


def test_a_refused_key_names_the_setting_and_keeps_the_key_quiet(shop):
    shop.fail["GET", "segments"] = (401, "Incorrect authentication credentials.")
    code, said = co("segments")
    assert code == 1 and "co env set KLAVIYO_API_KEY" in said and "pk_invented" not in said
    assert shop.calls[0].headers["Authorization"] == "Klaviyo-API-Key pk_invented"
