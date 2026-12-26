"""`co expensify` (#4383), offline: one mail for one receipt, nothing guessed, and nothing that submits."""

import json
from datetime import date, timedelta
from types import SimpleNamespace
from urllib.parse import urlparse

import httpx
import pytest
from PIL import Image
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands import gmail_commands
from connectonion.cli.commands.experiments import api, expensify
from connectonion.cli.main import app

runner = CliRunner()
DAY = (date.today() - timedelta(days=3)).isoformat()


def expense(shop="13CABS", cents=4250, day=DAY):
    return {"date": day, "shop": shop, "cents": cents, "currency": "AUD", "category": "", "comment": "", "receipt": True,
            "report": "December", "state": "OPEN"}


@pytest.fixture
def desk(monkeypatch, tmp_path):
    """Expensify's server, Gmail and a folder. desk.jobs holds what was asked, desk.mails what was sent."""
    desk = SimpleNamespace(jobs=[], mails=[], expenses=[expense()], refusal=None, folder=tmp_path, settings={
        "EXPENSIFY_USER_ID": "uid", "EXPENSIFY_USER_SECRET": "very-secret"})

    def respond(method, url, *, data, **kwargs):
        assert urlparse(url).hostname == "integrations.expensify.com"
        job = json.loads(data["requestJobDescription"])
        assert job.pop("credentials") == {"partnerUserID": "uid", "partnerUserSecret": "very-secret"}
        desk.jobs.append(job)
        if desk.refusal:
            return httpx.Response(200, text=desk.refusal)
        if job["type"] == "file":
            return httpx.Response(200, text="export1.txt")
        return httpx.Response(200, text="\n".join(json.dumps(one) for one in desk.expenses) + "\n\n")

    gmail = SimpleNamespace(send=lambda to, subject, body, attachments: desk.mails.append((to, body, attachments)))
    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(gmail_commands, "_gmail", lambda send: gmail)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: desk.settings.get(name))
    monkeypatch.setattr(expensify, "_sent_file", lambda: tmp_path / "co" / "sent.json")
    Image.new("RGB", (600, 800), "white").save(tmp_path / "taxi.jpg")
    desk.photo = str(tmp_path / "taxi.jpg")
    return desk


def run(*args):
    result = runner.invoke(app, ["expensify", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def refused(*args) -> str:
    result = runner.invoke(app, ["expensify", *args])
    assert isinstance(result.exception, api.ExperimentError), (result.output, result.exception)
    assert "Next:" in str(result.exception)
    return str(result.exception)


def test_list_shows_amounts_in_the_currency_and_the_newest_first(desk):
    desk.expenses = [expense("Hotel", 1234567, (date.today() - timedelta(days=9)).isoformat()), expense()]
    found = run("list")
    assert [(one["shop"], one["amount"]) for one in found["expenses"]] == [("13CABS", "42.50"), ("Hotel", "12345.67")]
    assert "on no report" in found["note"]


def test_an_older_report_with_a_newer_expense_is_asked_for_too(desk):
    run("list", "--since", DAY)
    begun = desk.jobs[0]["inputSettings"]["filters"]["startDate"]
    assert date.fromisoformat(begun) <= date.fromisoformat(DAY) - timedelta(days=60)


def test_expenses_before_the_day_are_left_out(desk):
    desk.expenses.append(expense("Old", 100, (date.today() - timedelta(days=40)).isoformat()))
    assert run("list")["found"] == 1


def test_more_than_is_shown_is_said(desk):
    desk.expenses *= 3
    found = run("list", "-n", "1")
    assert (len(found["expenses"]), found["found"]) == (1, 3)


def test_a_preview_mails_nothing_and_names_what_is_unclear(desk):
    shown = run("add", desk.photo, "--date", DAY, "--currency", "AUD")
    assert shown["target"]["unclear"] == ["amount"]
    assert shown["target"]["looked_in_expensify"] is False
    assert "never guess" in shown["note"]
    assert desk.mails == []


def test_with_yes_one_mail_goes_to_expensify_and_the_note_comes_back(desk):
    done = run("add", desk.photo, "--date", DAY, "--amount", "9.90", "--currency", "AUD", "--note", "Client visit", "--yes")
    assert desk.mails == [("receipts@expensify.com", "", [desk.photo])]
    assert done["for_the_user"] == ["Type this note into the expense: Client visit", "Look at the report and submit it."]


def test_the_same_day_and_amount_stops_before_a_second_one(desk):
    args = ["add", desk.photo, "--date", DAY, "--amount", "42.50", "--currency", "AUD", "--yes"]
    assert "13CABS" in refused(*args)
    assert desk.mails == []
    run(*args, "--again")
    assert len(desk.mails) == 1


def test_the_same_file_is_not_mailed_twice_even_without_a_key(desk):
    desk.settings.clear()
    run("add", desk.photo, "--yes")
    assert "was mailed" in refused("add", desk.photo, "--yes")
    assert len(desk.mails) == 1 and desk.jobs == []


def test_a_mail_that_failed_is_not_remembered_as_sent(desk, monkeypatch):
    def broken(send):
        raise api.ExperimentError("no mail. Next: co auth google")
    with monkeypatch.context() as patched:
        patched.setattr(gmail_commands, "_gmail", broken)
        refused("add", desk.photo, "--yes")
    run("add", desk.photo, "--yes")


@pytest.mark.parametrize("name, content, says", [
    ("IMG.heic", b"\0\0\0\x18ftypheic" + b"0" * 99, "sips"), ("notes.txt", b"taxi 42.50", "is not a JPG"), (None, b"", "no such file")])
def test_a_file_that_expensify_cannot_read_is_refused(desk, name, content, says):
    file = desk.folder / (name or "missing.jpg")
    if name:
        file.write_bytes(content)
    assert says in refused("add", str(file), "--yes")
    assert desk.mails == []


def test_a_picture_too_small_to_read_is_refused(desk):
    Image.new("RGB", (120, 900)).save(desk.folder / "small.png")
    assert "160 x 160" in refused("add", str(desk.folder / "small.png"))


def test_a_pdf_is_taken(desk):
    (desk.folder / "hotel.pdf").write_bytes(b"%PDF-1.7\n")
    assert run("add", str(desk.folder / "hotel.pdf"))["target"]["to"] == "receipts@expensify.com"


def test_a_refusal_inside_an_ordinary_answer_is_said_without_the_secret(desk):
    desk.refusal = '{"responseMessage":"Authentication error very-secret","responseCode":500}'
    said = refused("list")
    assert "Authentication error" in said and "very-secret" not in said


def test_a_list_that_is_no_list_is_no_traceback(desk):
    desk.refusal = "<html>maintenance</html>"
    assert "cannot be read" in refused("list")


def test_no_job_that_changes_something_is_ever_sent(desk):
    run("list")
    run("add", desk.photo, "--date", DAY, "--amount", "9.90", "--currency", "AUD", "--yes")
    assert {job["type"] for job in desk.jobs} == {"file", "download"}
    assert all("onFinish" not in job for job in desk.jobs)
