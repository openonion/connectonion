"""Cloudflare, GitLab, ClickUp, ServiceNow, Salesforce, GA4, LINE, QQ, Anki and TickTick (#4091-#4105).

Offline, like the other experimental connector tests: the request each read
makes, the preview/--yes boundary on every write, and where a token may go.
"""

import json

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, enterprise
from connectonion.cli.main import app

runner = CliRunner()
SETTINGS = {
    "GITLAB_HOST": None, "TICKTICK_HOST": None,
    "SERVICENOW_URL": "https://example.service-now.com",
    "SALESFORCE_URL": "https://example.my.salesforce.com",
}
ANSWER = {"access_token": "issued-token", "expires_in": "7200", "result": [{"id": "only-one", "name": "Example"}],
          "error": None}
CF = "https://api.cloudflare.com/client/v4/"
GL = "https://gitlab.com/api/v4/projects/team%2Fapp"
CU = "https://api.clickup.com/api/v2/"
SN = "https://example.service-now.com/api/now/table/"
SF = "https://example.my.salesforce.com/services/data/v62.0/"
GA = "https://analyticsdata.googleapis.com/v1beta/properties/123:runReport"


@pytest.fixture
def calls(monkeypatch):
    captured = []

    def respond(method, url, **kwargs):
        captured.append((method, url, kwargs))
        return httpx.Response(200, json=ANSWER)

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: SETTINGS.get(name, "fake-secret"))
    monkeypatch.setattr(enterprise, "_analytics_login", lambda: ("google-token", "billing-project"))
    return captured


@pytest.mark.parametrize("args,method,url", [
    ("cloudflare check", "GET", CF + "user/tokens/verify"),
    ("cloudflare zones", "GET", CF + "zones"),
    ("cloudflare dns example.com", "GET", CF + "zones/only-one/dns_records"),
    ("cloudflare dns 0123456789abcdef0123456789abcdef", "GET", CF + "zones/0123456789abcdef0123456789abcdef/dns_records"),
    ("cloudflare workers", "GET", CF + "accounts/only-one/workers/scripts"),
    ("cloudflare deployments site --account acc", "GET", CF + "accounts/acc/workers/scripts/site/deployments"),
    ("gitlab projects list", "GET", "https://gitlab.com/api/v4/projects"),
    ("gitlab projects get team/app", "GET", GL),
    ("gitlab mr list team/app", "GET", GL + "/merge_requests"),
    ("gitlab mr get team/app 4", "GET", GL + "/merge_requests/4"),
    ("gitlab mr diff team/app 4", "GET", GL + "/merge_requests/4/diffs"),
    ("gitlab mr comments team/app 4", "GET", GL + "/merge_requests/4/notes"),
    ("gitlab issue list team/app", "GET", GL + "/issues"),
    ("gitlab issue get team/app 7", "GET", GL + "/issues/7"),
    ("gitlab pipeline list team/app", "GET", GL + "/pipelines"),
    ("gitlab pipeline status team/app 9", "GET", GL + "/pipelines/9/jobs"),
    ("clickup workspaces", "GET", CU + "team"),
    ("clickup spaces 1", "GET", CU + "team/1/space"),
    ("clickup lists 2", "GET", CU + "space/2/list"),
    ("clickup tasks 3", "GET", CU + "list/3/task"),
    ("clickup task abc", "GET", CU + "task/abc"),
    ("clickup comments abc", "GET", CU + "task/abc/comment"),
    ("servicenow incidents", "GET", SN + "incident"),
    ("servicenow incident INC1", "GET", SN + "incident"),
    ("servicenow changes", "GET", SN + "change_request"),
    ("servicenow change CHG1", "GET", SN + "change_request"),
    ("servicenow cmdb mail", "GET", SN + "cmdb_ci"),
    ("servicenow kb password", "GET", SN + "kb_knowledge"),
    ("salesforce objects", "GET", SF + "sobjects"),
    ("salesforce record Account 001", "GET", SF + "sobjects/Account/001"),
    ("ga4 properties", "GET", "https://analyticsadmin.googleapis.com/v1beta/accountSummaries"),
    ("ga4 report 123", "POST", GA),
    ("ga4 pages properties/123", "POST", GA),
    ("ga4 sources 123", "POST", GA),
    ("line bot", "GET", "https://api.line.me/v2/bot/info"),
    ("line webhook", "GET", "https://api.line.me/v2/bot/channel/webhook/endpoint"),
    ("line profile U1", "GET", "https://api.line.me/v2/bot/profile/U1"),
    ("qq bot", "GET", "https://api.sgroup.qq.com/users/@me"),
    ("qq guilds", "GET", "https://api.sgroup.qq.com/users/@me/guilds"),
    ("qq channels g1", "GET", "https://api.sgroup.qq.com/guilds/g1/channels"),
    ("anki decks", "POST", "http://127.0.0.1:8765"),
    ("ticktick projects", "GET", "https://api.ticktick.com/open/v1/project"),
    ("ticktick tasks p1", "GET", "https://api.ticktick.com/open/v1/project/p1/data"),
])
def test_each_read_reaches_its_documented_endpoint(args, method, url, calls):
    result = runner.invoke(app, args.split())
    assert result.exit_code == 0, result.output
    assert calls[-1][:2] == (method, url)
    json.loads(result.stdout)
    assert "fake-secret" not in result.output


WRITES = [
    (["gitlab", "mr", "comment", "team/app", "4", "--input-file", "-"], "POST", GL + "/merge_requests/4/notes"),
    (["gitlab", "mr", "create", "team/app", "fix", "Fix it"], "POST", GL + "/merge_requests"),
    (["gitlab", "issue", "create", "team/app", "Broken"], "POST", GL + "/issues"),
    (["gitlab", "issue", "comment", "team/app", "7", "--input-file", "-"], "POST", GL + "/issues/7/notes"),
    (["clickup", "create", "3", "Follow up"], "POST", CU + "list/3/task"),
    (["clickup", "update", "abc", "--status", "done"], "PUT", CU + "task/abc"),
    (["clickup", "comment", "abc", "--input-file", "-"], "POST", CU + "task/abc/comment"),
    (["servicenow", "create", "--input-file", "-"], "POST", SN + "incident"),
    (["servicenow", "update", "sys1", "--input-file", "-"], "PATCH", SN + "incident/sys1"),
    (["salesforce", "create", "Contact", "--input-file", "-"], "POST", SF + "sobjects/Contact"),
    (["salesforce", "update", "Contact", "003", "--input-file", "-"], "PATCH", SF + "sobjects/Contact/003"),
    (["line", "push", "U1", "--input-file", "-"], "POST", "https://api.line.me/v2/bot/message/push"),
    (["line", "reply", "token1", "--input-file", "-"], "POST", "https://api.line.me/v2/bot/message/reply"),
    (["qq", "send", "channel", "c1", "--input-file", "-"], "POST", "https://api.sgroup.qq.com/channels/c1/messages"),
    (["qq", "send", "group", "g1", "--input-file", "-"], "POST", "https://api.sgroup.qq.com/v2/groups/g1/messages"),
    (["ticktick", "create", "Pay rent", "--project", "p1"], "POST", "https://api.ticktick.com/open/v1/task"),
    (["ticktick", "complete", "p1", "t1"], "POST", "https://api.ticktick.com/open/v1/project/p1/task/t1/complete"),
    (["anki", "add", "Japanese", "犬", "dog"], "POST", "http://127.0.0.1:8765"),
    (["anki", "sync"], "POST", "http://127.0.0.1:8765"),
]


@pytest.mark.parametrize("args,method,url", WRITES, ids=lambda value: " ".join(value[:3]) if isinstance(value, list) else None)
def test_every_write_previews_without_credentials_and_needs_yes(args, method, url, calls, monkeypatch):
    with monkeypatch.context() as context:
        context.setattr(environment, "setting", lambda name: pytest.fail("A preview must not read credentials"))
        preview = runner.invoke(app, args, input='{"note": "hello"}')
    assert preview.exit_code == 0, preview.output
    body = json.loads(preview.stdout)["body"]
    assert not calls
    applied = runner.invoke(app, args + ["--yes"], input='{"note": "hello"}')
    assert applied.exit_code == 0, applied.output
    assert calls[-1][:2] == (method, url)
    if args[0] != "anki" and args[:2] != ["ticktick", "complete"]:
        assert calls[-1][2]["json"] == body


def test_gitlab_uses_the_self_hosted_address_and_refuses_plain_http(calls, monkeypatch):
    monkeypatch.setitem(SETTINGS, "GITLAB_HOST", "gitlab.example.com")
    assert runner.invoke(app, ["gitlab", "projects", "list"]).exit_code == 0
    assert calls[-1][1] == "https://gitlab.example.com/api/v4/projects"
    monkeypatch.setitem(SETTINGS, "GITLAB_HOST", "http://gitlab.example.com")
    calls.clear()
    assert isinstance(runner.invoke(app, ["gitlab", "projects", "list"]).exception, api.ExperimentError)
    assert not calls


def test_a_gitlab_job_log_is_printed_as_text(monkeypatch, calls):
    monkeypatch.setattr(httpx, "request", lambda *a, **k: httpx.Response(200, text="line one\nline two"))
    assert runner.invoke(app, ["gitlab", "pipeline", "logs", "team/app", "5"]).stdout == "line one\nline two\n"


def test_several_cloudflare_accounts_are_named_not_guessed(calls, monkeypatch):
    accounts = {"result": [{"id": "a1", "name": "Home"}, {"id": "a2", "name": "Work"}]}
    monkeypatch.setattr(httpx, "request", lambda *a, **k: httpx.Response(200, json=accounts))
    failure = runner.invoke(app, ["cloudflare", "workers"]).exception
    assert "Home (a1), Work (a2)" in str(failure)


def test_clickup_sends_its_token_without_bearer(calls):
    runner.invoke(app, ["clickup", "workspaces"])
    assert calls[-1][2]["headers"]["Authorization"] == "fake-secret"


def test_servicenow_search_text_cannot_add_a_condition(calls):
    assert runner.invoke(app, ["servicenow", "kb", "x^workflow_state=draft"]).exit_code == 2
    assert not calls


def test_salesforce_limits_the_query_and_reuses_its_token(calls):
    for _ in range(2):
        assert runner.invoke(app, ["salesforce", "query", "SELECT Id FROM Account;", "-n", "5"]).exit_code == 0
    assert calls[-1][2]["params"] == {"q": "SELECT Id FROM Account LIMIT 5"}
    assert calls[-1][2]["headers"]["Authorization"] == "Bearer issued-token"
    assert len([c for c in calls if c[1].endswith("/oauth2/token")]) == 1


def test_ga4_bills_the_login_project_and_refuses_a_measurement_id(calls):
    assert runner.invoke(app, ["ga4", "pages", "123", "-n", "3"]).exit_code == 0
    sent = calls[-1][2]
    assert sent["headers"]["x-goog-user-project"] == "billing-project"
    assert sent["json"]["dimensions"] == [{"name": "pagePath"}] and sent["json"]["limit"] == 3
    assert runner.invoke(app, ["ga4", "pages", "G-ABC123"]).exit_code == 2


def test_qq_signs_with_its_own_scheme_and_an_echoed_token_is_removed(calls, monkeypatch):
    assert runner.invoke(app, ["qq", "bot"]).exit_code == 0
    assert calls[-1][2]["headers"]["Authorization"] == "QQBot issued-token"
    monkeypatch.setattr(httpx, "request", lambda *a, **k: httpx.Response(400, json={"message": "bad issued-token"}))
    failure = runner.invoke(app, ["qq", "bot"]).exception
    assert "[redacted]" in str(failure) and "issued-token" not in str(failure)


@pytest.mark.parametrize("entry", ["co", "connectonion", "python -m connectonion.cli.main"])
@pytest.mark.parametrize("args,group", [(["line", "profile", "U1"], "line"), (["gitlab", "mr", "get", "team/app", "4"], "gitlab")])
def test_a_refused_request_names_the_help_of_its_own_group(calls, monkeypatch, args, group, entry):
    """With a Typer that carries its own Click, every connection answered "Next: co --help"."""
    monkeypatch.setattr(httpx, "request", lambda *a, **k: httpx.Response(404, json={}))
    assert str(runner.invoke(app, args, prog_name=entry).exception).endswith(f"\nNext: co {group} --help")


def test_anki_reports_its_own_error_and_a_closed_anki(calls, monkeypatch):
    monkeypatch.setattr(httpx, "request", lambda *a, **k: httpx.Response(200, json={"result": None, "error": "duplicate"}))
    assert "duplicate" in str(runner.invoke(app, ["anki", "add", "D", "f", "b", "--yes"]).exception)

    def closed(*args, **kwargs):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(httpx, "request", closed)
    assert "Open Anki" in str(runner.invoke(app, ["anki", "decks"]).exception)


def test_anki_stats_never_creates_the_deck_it_was_asked_about(calls, monkeypatch):
    """AnkiConnect's getDeckStats adds a deck for every name it does not know."""
    decks = {"Default": 1, "Japanese": 2}

    def ankiconnect(method, url, json=None, **kwargs):
        if json["action"] == "deckNames":
            return httpx.Response(200, json={"result": list(decks), "error": None})
        name = next((deck for deck in decks if deck.lower() == json["params"]["decks"][0].lower()), None)
        number = decks.setdefault(name or json["params"]["decks"][0], len(decks) + 1)
        return httpx.Response(200, json={"result": {str(number): {"total_in_deck": 7}}, "error": None})

    monkeypatch.setattr(httpx, "request", ankiconnect)
    assert json.loads(runner.invoke(app, ["anki", "stats", "japanese"]).stdout) == {"2": {"total_in_deck": 7}}
    refused = runner.invoke(app, ["anki", "stats", "Japanse"]).exception
    assert "Japanse" in str(refused) and str(refused).endswith("Next: co anki decks")
    assert list(decks) == ["Default", "Japanese"]


def test_anki_search_counts_every_match_and_reads_one_page(calls, monkeypatch):
    def respond(method, url, json=None, **kwargs):
        answer = [1, 2, 3] if json["action"] == "findCards" else [{"cardId": n} for n in json["params"]["cards"]]
        return httpx.Response(200, json={"result": answer, "error": None})

    monkeypatch.setattr(httpx, "request", respond)
    page = json.loads(runner.invoke(app, ["anki", "search", "deck:D", "-n", "2", "--offset", "1"]).stdout)
    assert page == {"total": 3, "cards": [{"cardId": 2}, {"cardId": 3}]}


def test_ticktick_sends_its_token_only_to_its_two_services(calls, monkeypatch):
    monkeypatch.setitem(SETTINGS, "TICKTICK_HOST", "dida365.com")
    assert runner.invoke(app, ["ticktick", "projects"]).exit_code == 0
    assert calls[-1][1] == "https://api.dida365.com/open/v1/project"
    monkeypatch.setitem(SETTINGS, "TICKTICK_HOST", "evil.example")
    assert isinstance(runner.invoke(app, ["ticktick", "projects"]).exception, api.ExperimentError)
