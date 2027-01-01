"""`co mailchimp` (#4207), offline: a pretend mcapi holds one audience of three and the campaigns made in a test."""

import json
import subprocess
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import mailchimp
from connectonion.cli.main import app

runner = CliRunner()
AUDIENCE = {"id": "a1b2c3d4e5", "name": "Test readers", "stats": {"member_count": 3},
            "campaign_defaults": {"from_name": "Example Shop", "from_email": "shop@example.com"}}
REPORT = {"subject_line": "January news", "list_name": "Test readers", "send_time": "2026-01-05T09:00:00+00:00",
          "emails_sent": 3, "unsubscribed": 0, "opens": {"unique_opens": 2, "open_rate": 0.6667},
          "clicks": {"unique_clicks": 1}, "bounces": {"hard_bounces": 0}, "share_report": {"share_password": "hidden-word"}}


class Mcapi:
    """Answers like mcapi 0.1.0: JSON on stdout, errors too, with an exit code."""

    def __init__(self):
        self.calls, self.campaigns, self.html, self.fail, self.ready = [], {}, {}, {}, True

    def __call__(self, command, input="", **kwargs):
        words, body = command[1:command.index("--format")], json.loads(input) if input else None
        self.calls.append(SimpleNamespace(verb=words[1], words=command[1:], body=body, env=kwargs["env"]))
        error = self.fail.get(words[1])
        if isinstance(error, Exception):
            raise error
        if error:
            return SimpleNamespace(returncode=1, stdout=json.dumps({"error": error}), stderr="")
        answer = getattr(self, words[1].replace("-", "_"))(words[3] if len(words) > 3 else None, body, words[0])
        return SimpleNamespace(returncode=0, stdout="" if answer is None else json.dumps(answer), stderr="")

    def list(self, _, body, resource):
        return {"lists": [AUDIENCE]} if resource == "lists" else {"campaigns": list(self.campaigns.values())}

    def get(self, wanted, body, resource):
        return {"lists": AUDIENCE, "reports": REPORT}.get(resource) or self.campaigns[wanted]

    def create(self, _, body, resource):
        self.campaigns["c1"] = {"id": "c1", "type": "regular", "status": "save", "emails_sent": 0, "send_time": "",
                                "recipients": {"list_name": "Test readers", "recipient_count": 3, "segment_text": ""},
                                "settings": dict(body["settings"])}
        return self.campaigns["c1"]

    def upsert_content(self, wanted, body, resource):
        self.html[wanted] = body["html"]
        return {"html": body["html"]}

    def get_content(self, wanted, body, resource):
        return {"html": self.html.get(wanted), "plain_text": "News."}

    def list_send_checklist(self, wanted, body, resource):
        return {"is_ready": self.ready, "items": [{"type": "error", "details": "Your address is missing."},
                                                  {"type": "success", "details": "Tracking is on."}]}

    def create_action_test(self, wanted, body, resource):
        return None

    def create_action_send(self, wanted, body, resource):
        self.campaigns[wanted]["status"] = "sending"

    def did(self, verb):
        return [call for call in self.calls if call.verb == verb]


@pytest.fixture
def mcapi(monkeypatch, tmp_path):
    fake = Mcapi()
    monkeypatch.setenv("MCAPI_TOKEN", "invented-key-us21")
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path / "co"))
    monkeypatch.setattr(mailchimp.shutil, "which", lambda name: name)
    monkeypatch.setattr(mailchimp.subprocess, "run", fake)
    fake.file = tmp_path / "news.html"
    fake.file.write_text("<p>News.</p>", encoding="utf-8")
    return fake


def co(*args):
    result = runner.invoke(app, ["mailchimp", *map(str, args)])
    return result.exit_code, result.stdout if result.exit_code == 0 else str(result.exception)


def drafted(mcapi, *more):
    return co("draft", "--audience", "a1b2c3d4e5", "--subject", "January news", "--input-file", mcapi.file, *more)


def answer(output):
    return json.loads(output)


def test_a_draft_is_only_previewed_without_yes(mcapi):
    code, output = drafted(mcapi)
    assert code == 0 and answer(output)["target"] == {"audience": "Test readers", "people": 3}
    assert not mcapi.did("create")


def test_a_draft_takes_the_sender_from_the_audience_and_the_mail_from_the_file(mcapi):
    code, output = drafted(mcapi, "--yes")
    assert code == 0 and answer(output)["draft"] == "c1"
    assert mcapi.did("create")[0].body["settings"] == {
        "subject_line": "January news", "from_name": "Example Shop", "reply_to": "shop@example.com"}
    assert mcapi.html["c1"] == "<p>News.</p>" and not mcapi.did("create-action-send")


def test_a_mail_that_is_not_html_is_refused_before_mailchimp_is_asked(mcapi):
    mcapi.file.write_text("# News", encoding="utf-8")
    code, output = drafted(mcapi, "--yes")
    assert code == 1 and "HTML" in output and not mcapi.calls


def test_a_draft_whose_content_is_refused_says_that_an_empty_one_exists(mcapi):
    mcapi.fail["upsert-content"] = {"code": 400, "message": "Too large."}
    code, output = drafted(mcapi, "--yes")
    assert code == 1 and "Draft c1 exists but is empty" in output and "Too large." in output


def test_two_addresses_are_not_a_test_address(mcapi):
    code, output = co("test", "c1", "a@example.com,b@example.com", "--yes")
    assert code == 1 and "not one email address" in output and not mcapi.calls


def test_a_campaign_without_a_test_email_is_not_sent(mcapi):
    drafted(mcapi, "--yes")
    code, output = co("send", "c1", "--yes")
    assert code == 1 and "co mailchimp test c1" in output and not mcapi.did("create-action-send")


def test_the_preview_of_a_send_says_how_many_people_get_it(mcapi):
    drafted(mcapi, "--yes")
    co("test", "c1", "you@example.com", "--yes")
    code, output = co("send", "c1")
    shown = answer(output)
    assert code == 0 and "3 people" in shown["preview"] and "cannot be called back" in shown["note"]
    assert shown["target"]["subject"] == "January news" and shown["target"]["test_email_went_to"] == "you@example.com"
    assert not mcapi.did("create-action-send")


def test_a_tested_campaign_is_sent_once(mcapi):
    drafted(mcapi, "--yes")
    co("test", "c1", "you@example.com", "--yes")
    assert mcapi.did("create-action-test")[0].body == {"test_emails": ["you@example.com"], "send_type": "html"}
    assert co("send", "c1", "--yes")[0] == 0
    code, output = co("send", "c1", "--yes")
    assert code == 1 and "status sending" in output and len(mcapi.did("create-action-send")) == 1


@pytest.mark.parametrize("change", ["content", "subject"])
def test_a_campaign_changed_after_its_test_is_not_sent(mcapi, change):
    drafted(mcapi, "--yes")
    co("test", "c1", "you@example.com", "--yes")
    if change == "content":
        mcapi.html["c1"] = "<p>Other news.</p>"
    else:
        mcapi.campaigns["c1"]["settings"]["subject_line"] = "Other news"
    code, output = co("send", "c1", "--yes")
    assert code == 1 and "changed after its last test" in output and not mcapi.did("create-action-send")


def test_a_test_email_that_failed_does_not_open_the_way_to_a_send(mcapi):
    drafted(mcapi, "--yes")
    mcapi.fail["create-action-test"] = {"code": 400, "message": "Test limit reached."}
    assert co("test", "c1", "you@example.com", "--yes")[0] == 1
    assert co("send", "c1", "--yes")[0] == 1 and not mcapi.did("create-action-send")


def test_mailchimps_own_checklist_stops_a_send_with_its_reason(mcapi):
    drafted(mcapi, "--yes")
    co("test", "c1", "you@example.com", "--yes")
    mcapi.ready = False
    code, output = co("send", "c1", "--yes")
    assert code == 1 and "Your address is missing." in output and "Tracking" not in output
    assert not mcapi.did("create-action-send")


def test_a_send_without_an_answer_says_to_look_before_trying_again(mcapi):
    drafted(mcapi, "--yes")
    co("test", "c1", "you@example.com", "--yes")
    mcapi.fail["create-action-send"] = subprocess.TimeoutExpired("mcapi", 60)
    code, output = co("send", "c1", "--yes")
    assert code == 1 and "may have gone through" in output and "co mailchimp campaigns" in output
    assert "--no-retry" in mcapi.did("create-action-send")[0].words


def test_a_report_gives_totals_and_leaves_out_the_share_password(mcapi):
    code, output = co("report", "c1")
    assert code == 0 and answer(output)["opens"]["unique_opens"] == 2 and "hidden-word" not in output


def test_a_draft_has_no_report(mcapi):
    mcapi.fail["get"] = {"code": 404, "message": "The requested resource could not be found."}
    code, output = co("report", "c1")
    assert code == 1 and "only a sent campaign" in output


def test_a_refused_key_names_the_setting_and_keeps_the_key_quiet(mcapi):
    mcapi.fail["list"] = {"code": 401, "message": "Your API key may be invalid."}
    code, output = co("audiences")
    assert code == 1 and "co env set MCAPI_TOKEN" in output and "invented-key" not in output
    assert mcapi.calls[0].env["MCAPI_TOKEN"] == "invented-key-us21"


def test_a_missing_mcapi_says_where_to_get_it(mcapi, monkeypatch):
    monkeypatch.setattr(mailchimp.shutil, "which", lambda name: None)
    code, output = co("audiences")
    assert code == 1 and "mailchimp-marketing-cli" in output and not mcapi.calls


def test_an_unknown_status_is_refused_before_mailchimp_is_asked(mcapi):
    assert co("campaigns", "--status", "draft")[0] == 1 and not mcapi.calls
