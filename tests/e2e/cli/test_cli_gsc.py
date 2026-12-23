"""Exercise the real CLI and Google discovery document without credentials or network."""
import json
from unittest.mock import patch

import pytest
from google.auth.credentials import AnonymousCredentials
from googleapiclient.errors import HttpError
from httplib2 import Response
from typer.testing import CliRunner

from connectonion.cli.main import app

SITE = "https://docs.example.com/"
DOMAIN = "sc-domain:example.com"
DATES = ["--start", "2026-01-01", "--end", "2026-01-31"]


@pytest.fixture
def google():
    with patch("google.auth.default", return_value=(AnonymousCredentials(), None)) as auth, \
            patch("googleapiclient.http.HttpRequest.execute", autospec=True, return_value={}) as execute:
        yield auth, execute


def run(*args):
    return CliRunner().invoke(app, ["gsc", *args])


@pytest.mark.parametrize("args,endpoint", [
    (["sites"], "/sites?"),
    (["sitemaps", SITE], "/sites/https%3A%2F%2Fdocs.example.com%2F/sitemaps?"),
    (["inspect", DOMAIN, SITE], "/urlInspection/index:inspect?"),
    (["performance", DOMAIN, *DATES, "--by", "page,query", "--offset", "25"],
     "/sites/sc-domain%3Aexample.com/searchAnalytics/query?"),
])
def test_read(google, args, endpoint):
    auth, execute = google
    execute.return_value = {"rows": [{"keys": ["文档"]}]}
    result = run(*args)
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == execute.return_value
    auth.assert_called_once_with(scopes=["https://www.googleapis.com/auth/webmasters.readonly"])
    request = execute.call_args.args[0]
    assert endpoint in request.uri
    if args[0] == "inspect":
        assert json.loads(request.body) == {"siteUrl": DOMAIN, "inspectionUrl": SITE}
    if args[0] == "performance":
        assert json.loads(request.body) == {"dimensions": ["page", "query"], "startRow": 25,
            "rowLimit": 25, "startDate": "2026-01-01", "endDate": "2026-01-31"}


@pytest.mark.parametrize("args", [
    ["submit", SITE, SITE + "sitemap.xml"],
    ["inspect", SITE, "file:///test"],
    ["performance", SITE, *DATES, "--by", "query,query"],
    ["performance", SITE, *DATES, "--by", "unknown"],
    ["performance", SITE, *DATES, "--limit", "25001"],
    ["performance", SITE, "--start", "2026-02-30", "--end", "2026-03-01"],
    ["performance", SITE, "--start", "2026-02-01", "--end", "2026-01-31"],
])
def test_invalid_input_never_authenticates(google, args):
    assert run(*args).exit_code == 2
    google[0].assert_not_called()


def test_submit(google):
    auth, execute = google
    execute.return_value = None
    result = run("submit", DOMAIN, SITE + "sitemap.xml", "--yes")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == {}
    auth.assert_called_once_with(scopes=["https://www.googleapis.com/auth/webmasters"])
    request = execute.call_args.args[0]
    assert request.method == "PUT"
    assert "/sitemaps/https%3A%2F%2Fdocs.example.com%2Fsitemap.xml" in request.uri


def test_api_error(google):
    google[1].side_effect = HttpError(Response({"status": "403"}), b"private response")
    result = run("sites")
    assert result.exit_code == 1
    assert "403" in result.output and "private response" not in result.output


def test_missing_credentials(google):
    from google.auth.exceptions import DefaultCredentialsError

    google[0].side_effect = DefaultCredentialsError("private detail")
    result = run("sites")
    assert result.exit_code == 1
    assert "webmasters.readonly" in result.output and "private detail" not in result.output
    google[1].assert_not_called()
