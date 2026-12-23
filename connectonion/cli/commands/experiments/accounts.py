"""QuickBooks Online (#4099) and KakaoTalk (#4106), two sign-ins that work with refresh tokens."""

from enum import Enum
from urllib.parse import quote, urlencode

import typer

from .api import (ExperimentError, cache_name, cached_token, emit, forget_token, group, key, mutation, request, segment,
                  text_file, with_refresh_token)

quickbooks_app = group(
    "quickbooks",
    "QuickBooks Online: customers, invoices, expenses, reports and queries.",
    "in Intuit's OAuth 2.0 Playground get a refresh token for your app, then save QUICKBOOKS_CLIENT_ID, "
    "QUICKBOOKS_CLIENT_SECRET, QUICKBOOKS_REFRESH_TOKEN and QUICKBOOKS_REALM_ID (the company ID) with co env set "
    "--secret; for a sandbox company also co env set QUICKBOOKS_HOST sandbox-quickbooks.api.intuit.com",
    "invoices",
)
kakaotalk_app = group(
    "kakaotalk",
    "KakaoTalk: send a message to your own chat (나와의 채팅).",
    "create an app at developers.kakao.com with the talk_message permission and the redirect address "
    "http://localhost:8765/kakao, save its REST API key and client secret as KAKAO_REST_API_KEY and "
    "KAKAO_CLIENT_SECRET with co env set --secret, then run co kakaotalk login-url. Kakao has no API for reading "
    "chats or writing to friends' chats as you",
    "login-url",
)
KAKAO_REDIRECT = "http://localhost:8765/kakao"
LIMIT = typer.Option(50, "--limit", "-n", min=1, max=1000, help="How many to return")
START = typer.Option(1, min=1, help="Position of the first one, for the next page")


# -- QuickBooks Online --------------------------------------------------------------

def quickbooks(path: str, **params):
    from ....environment import setting
    import httpx

    first = key("QUICKBOOKS_REFRESH_TOKEN")
    company = key("QUICKBOOKS_REALM_ID")
    auth = httpx.BasicAuth(key("QUICKBOOKS_CLIENT_ID"), key("QUICKBOOKS_CLIENT_SECRET"))
    host = setting("QUICKBOOKS_HOST") or "quickbooks.api.intuit.com"
    return with_refresh_token(
        cache_name("quickbooks", first), lambda: first,
        lambda refresh: request("https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer", method="POST", auth=auth,
                                form={"grant_type": "refresh_token", "refresh_token": refresh}),
        lambda token: request(f"https://{host}/v3/company/{segment(company)}/{path}", token=token, params=params,
                              headers={"Accept": "application/json"}),
        retry=True)


def quickbooks_list(entity: str, limit: int, start: int):
    emit(quickbooks("query", query=f"select * from {entity} startposition {start} maxresults {limit}"))


@quickbooks_app.command("customers", epilog="Example: co quickbooks customers -n 20")
def quickbooks_customers(limit: int = LIMIT, start: int = START):
    """Read customers. Read-only."""
    quickbooks_list("Customer", limit, start)


@quickbooks_app.command("customer", epilog="Example: co quickbooks customer 58")
def quickbooks_customer(customer: str = typer.Argument(..., help="Customer Id from co quickbooks customers")):
    """Read one customer. Read-only."""
    emit(quickbooks(f"customer/{segment(customer)}"))


@quickbooks_app.command("invoices", epilog="Example: co quickbooks invoices -n 20 --start 21")
def quickbooks_invoices(limit: int = LIMIT, start: int = START):
    """Read invoices. Read-only."""
    quickbooks_list("Invoice", limit, start)


@quickbooks_app.command("invoice", epilog="Example: co quickbooks invoice 130")
def quickbooks_invoice(invoice: str = typer.Argument(..., help="Invoice Id, not the number printed on it")):
    """Read one invoice with its lines. Read-only."""
    emit(quickbooks(f"invoice/{segment(invoice)}"))


@quickbooks_app.command("expenses", epilog="Example: co quickbooks expenses -n 20")
def quickbooks_expenses(limit: int = LIMIT, start: int = START):
    """Read expenses, which QuickBooks calls purchases. Bills are separate: use query. Read-only."""
    quickbooks_list("Purchase", limit, start)


@quickbooks_app.command("expense", epilog="Example: co quickbooks expense 252")
def quickbooks_expense(expense: str = typer.Argument(..., help="Purchase Id from co quickbooks expenses")):
    """Read one expense. Read-only."""
    emit(quickbooks(f"purchase/{segment(expense)}"))


class Report(str, Enum):
    pnl = "pnl"
    balance_sheet = "balance-sheet"


@quickbooks_app.command("report", epilog="Example: co quickbooks report pnl 2026-07-01 2026-12-31")
def quickbooks_report(
    report: Report = typer.Argument(..., help="pnl (profit and loss) or balance-sheet"),
    from_date: str = typer.Argument(..., help="Start date, YYYY-MM-DD"),
    to_date: str = typer.Argument(..., help="End date, YYYY-MM-DD"),
):
    """Read the profit and loss or the balance sheet report. Read-only."""
    name = {"pnl": "ProfitAndLoss", "balance-sheet": "BalanceSheet"}[report.value]
    emit(quickbooks(f"reports/{name}", start_date=from_date, end_date=to_date))


@quickbooks_app.command("query", epilog="Example: co quickbooks query \"select * from Bill where Balance > '0'\"")
def quickbooks_query(query: str = typer.Argument(..., help="A select statement in QuickBooks' query language")):
    """Read any record type with a select statement. Read-only."""
    emit(quickbooks("query", query=query))


# -- KakaoTalk ----------------------------------------------------------------------

def kakao_token(**form):
    return request("https://kauth.kakao.com/oauth/token", method="POST", form={
        "client_id": key("KAKAO_REST_API_KEY"), "client_secret": key("KAKAO_CLIENT_SECRET"), **form})


def _not_connected():
    raise ExperimentError("KakaoTalk is not connected yet. Next: co kakaotalk login-url")


@kakaotalk_app.command("login-url", epilog="Example: co kakaotalk login-url")
def kakaotalk_login_url():
    """Print the page where you allow messages to yourself. Read-only."""
    query = urlencode({"response_type": "code", "client_id": key("KAKAO_REST_API_KEY"),
                       "redirect_uri": KAKAO_REDIRECT, "scope": "talk_message"}, quote_via=quote)
    emit({"url": f"https://kauth.kakao.com/oauth/authorize?{query}",
          "next": "Open it and agree. The browser then fails to load a localhost page: copy the code= value from its "
                  "address and run co kakaotalk connect <code>"})


@kakaotalk_app.command("connect", epilog="Example: co kakaotalk connect <code>")
def kakaotalk_connect(code: str = typer.Argument(..., help="The code= value from the address after you agree")):
    """Writes the sign-in to co's token file on this computer."""
    name = cache_name("kakaotalk", key("KAKAO_REST_API_KEY"))
    answer = kakao_token(grant_type="authorization_code", redirect_uri=KAKAO_REDIRECT, code=code)
    forget_token(name)
    cached_token(name, lambda: answer)
    emit({"connected": True, "next": "co kakaotalk send --help"})


@kakaotalk_app.command("send", epilog="Example: co kakaotalk send --input-file note.txt --link https://example.com --yes")
def kakaotalk_send(
    input_file: str = typer.Option(..., "--input-file", help="Message as a UTF-8 file, or - for stdin; up to 200 characters"),
    link: str = typer.Option(..., help="Page the message opens; Kakao requires one, on a domain registered in your app"),
    yes: bool = typer.Option(False, help="Send the message; otherwise preview"),
):
    """Sends a text message to your own KakaoTalk chat only with --yes."""
    import json

    text = text_file(input_file)
    if len(text) > 200:
        raise ExperimentError(f"The message has {len(text)} characters; KakaoTalk allows 200.")
    template = {"object_type": "text", "text": text, "link": {"web_url": link, "mobile_web_url": link}}
    if mutation(yes, "Send to my own KakaoTalk chat", template):
        emit(with_refresh_token(
            cache_name("kakaotalk", key("KAKAO_REST_API_KEY")), _not_connected,
            lambda refresh: kakao_token(grant_type="refresh_token", refresh_token=refresh),
            lambda token: request("https://kapi.kakao.com/v2/api/talk/memo/default/send", method="POST", token=token,
                                  form={"template_object": json.dumps(template, ensure_ascii=False)}),
            retry=False))
