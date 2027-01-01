"""`co rentahuman` and `co uupt` (#4323), offline: hiring a person, with every step that costs money seen before it runs."""

import hashlib
import json

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api, rentahuman, uupt
from connectonion.cli.main import app

runner = CliRunner()
TASK = ["rentahuman", "post", "Photograph a shop front", "--what", "Take three daylight photos of the bakery.",
        "--done", "Three sharp photos with the sign", "--pay", "25", "--hours", "1", "--category", "creative-gigs"]
ROUTE = ["--from", "农业路1号", "--to", "德化街100号", "--city", "郑州市"]
ORDER = ["uupt", "order", *ROUTE, "--phone", "13800138000"]


def usd(amount):
    return {"amount": amount, "currency": "usd"}


COST = {"dryRun": {"cost": {"spots": 1, "total": usd(2950), "perSpot": {"pay": usd(2500), "serviceFee": usd(450)}}}}
QUOTE = {"status": "confirmation_required", "quote": {"quotedTotal": usd(2950)}, "confirmationToken": "ct_1"}


@pytest.fixture
def service(monkeypatch):
    """What was sent, in service.sent, and the answers still to give, in service.answers."""
    class Service:
        sent, answers = [], []

    service = Service()
    service.sent, service.answers = [], []

    def respond(method, url, **kwargs):
        service.sent.append((method, url, kwargs))
        answer = service.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)

    for name in ("RENTAHUMAN_API_KEY", "UUPT_APP_ID", "UUPT_APP_SECRET", "UUPT_OPEN_ID"):
        monkeypatch.setenv(name, f"invented-{name}")
    monkeypatch.setattr(api.httpx, "request", respond)
    return service


def run(*args):
    return runner.invoke(app, list(args))


def test_the_preview_asks_the_service_for_the_cost_and_posts_nothing(service):
    service.answers = [COST]
    shown = json.loads(run(*TASK).stdout)
    assert shown["target"] == {"total": "29.50 USD", "worker_gets": "25.00 USD", "fee": "4.50 USD", "people": 1}
    assert [call[2]["json"]["dryRun"] for call in service.sent] == [True]


def test_dollars_are_sent_as_whole_cents(service):
    service.answers = [{"bountyId": "b1"}]
    args = [*TASK, "--yes"]
    args[args.index("25")] = "19.99"
    assert run(*args).exit_code == 0
    assert service.sent[0][2]["json"]["pay"] == {"type": "fixed", "amount": 1999, "estimatedHours": 1.0}


def test_the_public_text_says_that_an_agent_is_asking(service):
    service.answers = [{"bountyId": "b1"}]
    run(*TASK, "--yes")
    assert service.sent[0][2]["json"]["description"].endswith(rentahuman.ASKED_BY)


def test_repeating_a_post_carries_the_same_key_and_another_task_a_new_one(service):
    service.answers = [{"bountyId": "b1"}] * 3
    run(*TASK, "--yes")
    run(*TASK, "--yes")
    run(*TASK, "--spots", "2", "--yes")
    first, second, third = [call[2]["headers"]["Idempotency-Key"] for call in service.sent]
    assert first == second != third


@pytest.mark.parametrize("change", [
    ("--pay", "0"), ("--pay", "nan"), ("--hours", "0"), ("--category", "spying"), ("--proof", "photo,passport"),
    ("--spots", "0"), ("--what", "Too short"), ("--done", "ok"), ("--city", "Sydney"),
])
def test_a_wrong_task_is_refused_before_anything_is_sent(service, change):
    assert run(*TASK, *change).exit_code != 0
    assert service.sent == []


def test_a_lost_answer_to_a_post_says_where_to_look(service):
    service.answers = [httpx.ReadTimeout("gone")]
    assert "co rentahuman bounties" in str(run(*TASK, "--yes").exception)


def test_an_answer_that_is_no_json_is_one_line(service):
    service.answers = [httpx.Response(200, text="<html>")]
    assert "run the same command again" in str(run("rentahuman", "applicants", "b1").exception)


def test_a_preview_without_a_price_is_an_error(service):
    service.answers = [{"dryRun": {}}]
    assert "gave no price" in str(run(*TASK).exception)


def test_an_id_cannot_reach_another_address(service):
    assert run("rentahuman", "applicants", "../wallet").exit_code != 0
    assert service.sent == []


def test_release_shows_the_work_and_names_the_submission_to_pay_for(service):
    service.answers = [{"id": "h1", "pay": usd(2500), "submission": {"id": "s1"}}]
    shown = json.loads(run("rentahuman", "release", "h1").stdout)
    assert shown["target"] == {"worker_gets": "25.00 USD", "work_sent_in": True}
    assert shown["next"] == "co rentahuman release h1 --submission s1 --yes"
    assert service.sent[0][0] == "GET"


def test_release_pays_only_for_the_submission_that_was_seen(service):
    service.answers = [{"status": "paid"}]
    run("rentahuman", "release", "h1", "--submission", "s1", "--yes")
    method, url, sent = service.sent[0]
    assert (method, url, sent["json"]) == ("POST", f"{rentahuman.RENTAHUMAN}/hires/h1/pay", {"submissionId": "s1"})


def test_cancel_shows_what_comes_back_and_then_uses_that_very_quote(service):
    service.answers = [QUOTE, {"status": "cancelled"}]
    shown = json.loads(run("rentahuman", "cancel", "b1").stdout)
    assert shown["target"] == {"comes_back": "29.50 USD"}
    assert service.sent[0][2]["json"]["preview"] is True
    run(*shown["next"].split()[1:])
    assert service.sent[1][2]["json"] == {"confirmationToken": "ct_1"}


def test_cancel_with_yes_alone_is_refused(service):
    assert "co rentahuman cancel b1" in str(run("rentahuman", "cancel", "b1", "--yes").exception)
    assert service.sent == []


def test_a_message_waits_for_yes(service):
    assert json.loads(run("rentahuman", "message", "c1", "The door opens at 9.").stdout)["preview"]
    assert service.sent == []


@pytest.mark.parametrize("answer", [
    {"needPayMoney": "1250", "priceToken": "t1"},
    {"code": 1, "msg": "success", "body": {"needPayMoney": 1250, "priceToken": "t1"}},
])
def test_a_price_in_fen_is_shown_in_yuan(service, answer):
    service.answers = [answer]
    assert json.loads(run("uupt", "quote", *ROUTE).stdout)["yuan"] == 12.5


def test_the_signature_covers_the_text_that_is_sent(service):
    service.answers = [{"needPayMoney": 1250, "priceToken": "t1"}]
    run("uupt", "quote", *ROUTE)
    sent = service.sent[0][2]["json"]
    expected = hashlib.md5(f"{sent['biz']}invented-UUPT_APP_SECRET{sent['timestamp']}".encode()).hexdigest().upper()
    assert sent["sign"] == expected


def test_an_order_previews_price_address_and_phone(service):
    service.answers = [{"needPayMoney": 1250, "priceToken": "t1"}]
    shown = json.loads(run(*ORDER).stdout)
    assert shown["target"] == {"yuan": 12.5, "from": "农业路1号", "to": "德化街100号", "phone": "13800138000"}
    assert "--most 12.50 --yes" in shown["next"]
    assert len(service.sent) == 1


def test_an_order_stops_when_the_price_has_risen(service):
    service.answers = [{"needPayMoney": 2050, "priceToken": "t1"}]
    assert "Nothing was ordered" in str(run(*ORDER, "--most", "12.5", "--yes").exception)
    assert len(service.sent) == 1


def test_an_order_uses_the_quote_it_just_checked(service):
    service.answers = [{"needPayMoney": 1250, "priceToken": "t1"}, {"body": {"orderCode": "25"}}]
    assert run(*ORDER, "--most", "12.5", "--yes").exit_code == 0
    assert service.sent[1][1] == uupt.UUPT + "addOrder"
    assert json.loads(service.sent[1][2]["json"]["biz"])["priceToken"] == "t1"


def test_an_order_without_a_number_is_not_called_a_success(service):
    service.answers = [{"needPayMoney": 1250, "priceToken": "t1"}, {"code": -1, "msg": "余额不足"}]
    assert "余额不足" in str(run(*ORDER, "--most", "12.5", "--yes").exception)


@pytest.mark.parametrize("change", [("--city", "郑州"), ("--phone", "123"), ("--yes",)])
def test_a_wrong_order_is_refused_before_anything_is_sent(service, change):
    assert run(*ORDER, *change).exit_code != 0
    assert service.sent == []
