"""QuickBooks (#4099), KakaoTalk (#4106) and iCloud Drive (#4104), offline."""

import json

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import icloud
from connectonion.cli.main import app

runner = CliRunner()
QB = "https://quickbooks.api.intuit.com/v3/company/123/"
SECRETS = {"QUICKBOOKS_REFRESH_TOKEN": "first-refresh", "QUICKBOOKS_REALM_ID": "123", "QUICKBOOKS_HOST": None}


def run(*args):
    return runner.invoke(app, list(args))


@pytest.fixture
def calls(monkeypatch, tmp_path):
    """Every request made; the token endpoint hands out a new refresh token each time, as Intuit may."""
    made, issued = [], []

    def respond(method, url, **kwargs):
        made.append((method, url, kwargs))
        if "oauth" in url:
            issued.append(1)
            return httpx.Response(200, json={"access_token": f"access-{len(issued)}", "expires_in": 3600,
                                             "refresh_token": f"refresh-{len(issued)}"})
        return httpx.Response(respond.status.pop(0) if respond.status else 200, json={"result_code": 0})

    respond.status = made_status = []
    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "global_config_dir", lambda: tmp_path)
    monkeypatch.setattr(environment, "setting", lambda name: SECRETS.get(name, "fake-secret"))
    made_status.clear()
    return made, made_status


@pytest.mark.parametrize("args,path,params", [
    (["customers", "-n", "5"], "query", {"query": "select * from Customer startposition 1 maxresults 5"}),
    (["customer", "58"], "customer/58", {}),
    (["invoices", "--start", "51"], "query", {"query": "select * from Invoice startposition 51 maxresults 50"}),
    (["invoice", "130"], "invoice/130", {}),
    (["expenses"], "query", {"query": "select * from Purchase startposition 1 maxresults 50"}),
    (["expense", "9"], "purchase/9", {}),
    (["report", "pnl", "2026-07-01", "2026-12-31"], "reports/ProfitAndLoss",
     {"start_date": "2026-07-01", "end_date": "2026-12-31"}),
    (["report", "balance-sheet", "2026-07-01", "2026-12-31"], "reports/BalanceSheet",
     {"start_date": "2026-07-01", "end_date": "2026-12-31"}),
    (["query", "select * from Bill"], "query", {"query": "select * from Bill"}),
])
def test_quickbooks_reads(calls, args, path, params):
    made, _ = calls
    result = run("quickbooks", *args)
    assert result.exit_code == 0, result.output
    assert [call[0] for call in made] == ["POST", "GET"]
    method, url, kwargs = made[1]
    assert url == QB + path and kwargs["params"] == params
    assert kwargs["headers"]["Authorization"] == "Bearer access-1"


def test_quickbooks_keeps_the_replaced_refresh_token(calls):
    """The first refresh token is used once; after a 401 the newest one is used, not the saved setting."""
    made, status = calls
    assert run("quickbooks", "customers").exit_code == 0
    status.append(401)
    assert run("quickbooks", "customers").exit_code == 0
    exchanged = [kwargs["data"]["refresh_token"] for _, url, kwargs in made if "oauth" in url]
    assert exchanged == ["first-refresh", "refresh-1"]


def test_kakaotalk_send_needs_a_connection(calls, tmp_path):
    made, _ = calls
    note = tmp_path / "note.txt"
    note.write_text("장보기", encoding="utf-8")
    result = run("kakaotalk", "send", "--input-file", str(note), "--link", "https://example.com", "--yes")
    assert result.exit_code == 1 and "co kakaotalk login-url" in str(result.exception) and not made


def test_kakaotalk_connects_previews_and_sends(calls, tmp_path):
    made, _ = calls
    note = tmp_path / "note.txt"
    note.write_text("장보기", encoding="utf-8")
    send = ["kakaotalk", "send", "--input-file", str(note), "--link", "https://example.com"]
    connected = run("kakaotalk", "connect", "the-code")
    assert connected.exit_code == 0 and "access-1" not in connected.output
    assert made[0][2]["data"]["code"] == "the-code"
    preview = run(*send)
    assert json.loads(preview.stdout)["preview"] and len(made) == 1
    assert run(*send, "--yes").exit_code == 0
    method, url, kwargs = made[1]
    assert (method, url) == ("POST", "https://kapi.kakao.com/v2/api/talk/memo/default/send")
    assert json.loads(kwargs["data"]["template_object"])["text"] == "장보기"


def test_kakaotalk_refuses_a_long_message(calls, tmp_path):
    note = tmp_path / "note.txt"
    note.write_text("a" * 201, encoding="utf-8")
    result = run("kakaotalk", "send", "--input-file", str(note), "--link", "https://example.com", "--yes")
    assert result.exit_code == 1 and "201 characters" in str(result.exception) and not calls[0]


@pytest.fixture
def drive(monkeypatch, tmp_path):
    root = tmp_path / "home/Library/Mobile Documents/com~apple~CloudDocs"
    (root / "Plans").mkdir(parents=True)
    (root / "Plans/Budget 2027.txt").write_text("rent", encoding="utf-8")
    (root / ".DS_Store").write_text("", encoding="utf-8")
    (tmp_path / "home/secret.txt").write_text("no", encoding="utf-8")
    monkeypatch.setattr(icloud.Path, "home", classmethod(lambda cls: tmp_path / "home"))
    return tmp_path


def test_icloud_lists_searches_and_copies(drive):
    assert [row["path"] for row in json.loads(run("icloud", "list").stdout)] == ["Plans"]
    found = json.loads(run("icloud", "search", "budget").stdout)
    assert found[0]["path"].endswith("Budget 2027.txt") and found[0]["downloaded"]
    get = ["icloud", "get", "Plans/Budget 2027.txt", "--out", str(drive)]
    assert run(*get).exit_code == 0 and (drive / "Budget 2027.txt").read_text(encoding="utf-8") == "rent"
    again = run(*get)
    assert again.exit_code == 1 and "already exists" in str(again.exception)


@pytest.mark.parametrize("path", ["../../../secret.txt", "/etc/hosts"])
def test_icloud_stays_inside_the_folder(drive, path):
    result = run("icloud", "get", path, "--out", str(drive))
    assert result.exit_code == 1 and "outside iCloud Drive" in str(result.exception)


def test_icloud_says_what_it_needs(monkeypatch, tmp_path):
    monkeypatch.setattr(icloud.Path, "home", classmethod(lambda cls: tmp_path))
    result = run("icloud", "list")
    assert result.exit_code == 1 and "iCloud Drive turned on" in str(result.exception)
