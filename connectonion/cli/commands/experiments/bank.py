"""Bank statements the user downloaded (#4327), kept in one private file on this computer, and Up, the Australian bank
that gives its own customers a token which only reads."""

import json
import re
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from statistics import median
from typing import List, Optional
from urllib.parse import parse_qsl

import typer

from . import bank_files
from .api import ExperimentError, emit, group, key, mutation, request, segment

bank_app = group(
    "bank",
    "Bank statements: import a downloaded OFX, QFX or CSV file, then list, total and check it.",
    "no sign-in and no key. The user downloads a statement from their own bank's site; never ask for a bank password or a "
    "one-time code. What a command prints goes to the model the user chose, and co bank summary prints totals only, "
    "no single payment",
    "import statement.ofx",
    writes="Nothing here can move money. import keeps a copy of the transactions on this computer, in a file only this "
           "user can read, and forget deletes it.",
)
up_app = group(
    "up",
    "Up, the Australian bank: read your own accounts and transactions.",
    "make a personal access token in the Up app under Data Sharing, then co env set UP_TOKEN <token> --secret. Up allows "
    "personal use only and says never to share the token. What a command prints goes to the model the user chose",
    "transactions --since 2026-12-01",
    writes="Read-only, and Up's API has no way to make a payment.",
)

UP = "https://api.up.com.au/api/v1"
MONTH = typer.Option(None, help="One month, such as 2026-12")
START = typer.Option(None, "--from", help="First day, such as 2026-12-01")
END = typer.Option(None, "--to", help="Last day, such as 2026-12-31")
ACCOUNT = typer.Option(None, help="Only accounts whose name contains this")


def _store() -> Path:
    from ....environment import global_config_dir

    return global_config_dir() / "bank.json"


def _load() -> dict:
    """Every imported transaction by its key, or an error that names the first step."""
    if not _store().exists():
        raise ExperimentError("No statement is imported yet. Next: co bank import <the OFX, QFX or CSV file>")
    return json.loads(_store().read_text(encoding="utf-8"))


def _save(saved: dict) -> None:
    from ....useful_tools.synology_profiles import private_json

    private_json(_store(), saved)


def _keyed(rows: list) -> dict:
    """A key for each transaction that is the same in every file that holds it.

    A bank's id is not enough: some banks count 1, 2, 3 again in each file. Two equal rows in one file are two payments,
    so the second one gets its own key, and a later file with the same two gives the same two keys.
    """
    keyed, seen = {}, defaultdict(int)
    for row in rows:
        amount = row["amount"].normalize()
        same = f"{row['account_id']}|{row['date']}|{amount:f}|{row['currency']}|{row['identity']}"
        seen[same] += 1
        kept = {field: row[field] for field in ("account", "date", "currency", "description")}
        keyed[f"{same}|{seen[same]}"] = {**kept, "amount": str(row["amount"])}
    return keyed


def _totals(rows: list) -> dict:
    """Money in, out and net for each currency, as text so that no cent is rounded away."""
    totals = {}
    for currency in sorted({row["currency"] for row in rows}):
        amounts = [Decimal(row["amount"]) for row in rows if row["currency"] == currency]
        into, out = sum(one for one in amounts if one > 0), -sum(one for one in amounts if one < 0)
        totals[currency] = {"money_in": str(into), "money_out": str(out), "net": str(into - out), "count": len(amounts)}
    return totals


def _day(value: Optional[str], option: str) -> Optional[str]:
    if value and bank_files.day(value, "dmy") != value:
        raise ExperimentError(f"{option} {value} is not a date. Next: write it as 2026-12-01")
    return value


def _pick(account: Optional[str], month: Optional[str] = None, start: Optional[str] = None, end: Optional[str] = None,
          search: Optional[str] = None) -> list:
    """The saved transactions that fit, newest first."""
    if month and not re.fullmatch(r"\d{4}-\d\d", month):
        raise ExperimentError(f"--month {month} is not a month. Next: write it as 2026-12")
    start, end = _day(start, "--from") or "", _day(end, "--to") or "9999"
    rows = list(_load().values())
    names = sorted({row["account"] for row in rows})
    if account and not any(account.casefold() in name.casefold() for name in names):
        raise ExperimentError(f"No imported account is called {account}. Next: use one of these: {', '.join(names)}")
    rows = [row for row in rows if (account or "").casefold() in row["account"].casefold()
            and row["date"].startswith(month or "") and start <= row["date"] <= end
            and (search or "").casefold() in row["description"].casefold()]
    return sorted(rows, key=lambda row: row["date"], reverse=True)


def _options(columns: List[str], date_order: Optional[str], decimal: Optional[str], positive: Optional[str]) -> dict:
    chosen = dict(one.partition("=")[::2] for one in columns)
    fields = [*bank_files.FIELDS, "direction"]
    if any(field not in fields or not name for field, name in chosen.items()):
        raise ExperimentError(f"--column takes FIELD=NAME, and FIELD is one of {', '.join(fields)}. "
                              'Next: --column date="Booking day" --column amount=3')
    for option, value, allowed in (("--date-order", date_order, ["dmy", "mdy"]), ("--decimal", decimal, [".", ","]),
                                   ("--positive", positive, ["in", "out"])):
        if value not in (None, *allowed):
            raise ExperimentError(f"{option} {value} is not known. Next: use {' or '.join(allowed)}")
    return {"columns": chosen, "date_order": date_order, "decimal": decimal, "positive": positive}


@bank_app.command("import", epilog='Example: co bank import statement.ofx  |  co bank import december.csv --account '
                                   '"everyday" --currency AUD')
def import_(
    file: str = typer.Argument(..., help="The OFX, QFX or CSV file downloaded from the bank"),
    account: Optional[str] = typer.Option(None, help="CSV: a name for the account, the same one every time"),
    currency: Optional[str] = typer.Option(None, help="CSV: the currency when no column has it, such as AUD"),
    column: List[str] = typer.Option([], "--column", help="CSV: FIELD=NAME or FIELD=NUMBER for a column that was not "
                                     "recognised; repeat it. Fields: date, amount, debit, credit, direction, currency, "
                                     "description, balance"),
    date_order: Optional[str] = typer.Option(None, help="CSV: dmy or mdy, when the file fits both"),
    decimal: Optional[str] = typer.Option(None, help="CSV: the decimal mark, . or , when the file fits both"),
    positive: Optional[str] = typer.Option(None, help="CSV: in or out, what an amount without a minus is"),
    preview: bool = typer.Option(False, "--preview", help="Show how the file is read and save nothing"),
):
    """Read one statement file. Writes its transactions to one private file on this computer; importing it twice adds nothing. Prints totals to compare with the statement, and asks for what the file does not say."""
    if currency and not re.fullmatch("[A-Za-z]{3}", currency):
        raise ExperimentError(f"--currency {currency} is not a currency code. Next: use three letters, such as AUD")
    saved = _load() if _store().exists() else {}
    if account:  # Everyday and everyday are one account
        account = next((row["account"] for row in saved.values() if row["account"].casefold() == account.casefold()), account)
    rows, facts = bank_files.read(file, account, currency, _options(column, date_order, decimal, positive))
    skipped = facts.pop("not_imported")
    lines = [bank_files.hide_numbers(line)[:160] for line in skipped[:5]]
    if not rows and skipped:
        raise ExperimentError("No line of this file has a date and an amount that can be read. The first ones:\n"
                              + "\n".join(lines) + "\nNext: co bank import --help")
    found = _keyed(rows)
    new = {name: row for name, row in found.items() if name not in saved}
    if new and not preview:
        _save({**saved, **new})
    emit({"accounts": _by(rows, "account"), "read": len(rows), "new": len(new), "already_here": len(rows) - len(new),
          "saved": not preview, **{name: fact for name, fact in facts.items() if fact is not None},
          "first": [_shown(row) for row in list(found.values())[:3]],
          **({"not_imported": {"lines": len(skipped), "first": lines}} if skipped else {}),
          "note": "Compare the totals with the statement. If they are wrong, co bank forget --account <name>, then import "
                  "again with other options; many credit card CSVs write a purchase without a minus: --positive out."})


def _by(rows: list, field: str) -> dict:
    groups = {name: [row for row in rows if row[field] == name] for name in dict.fromkeys(row[field] for row in rows)}
    return {name: {"from": min(row["date"] for row in rows), "to": max(row["date"] for row in rows),
                   "totals": _totals(rows)} for name, rows in groups.items()}


def _shown(row: dict) -> dict:
    return {field: row[field] for field in ("date", "amount", "currency", "description", "account")}


@bank_app.command("list", epilog='Example: co bank list --from 2026-12-01 --search "coffee"')
def list_(
    account: Optional[str] = ACCOUNT, month: Optional[str] = MONTH, start: Optional[str] = START, end: Optional[str] = END,
    search: Optional[str] = typer.Option(None, help="Only descriptions that contain this"),
    limit: int = typer.Option(50, "--limit", "-n", min=1, max=1000, help="How many, newest first"),
):
    """List imported transactions, newest first; an amount below zero is money out. The totals cover all that fit, not only those shown. Read-only."""
    rows = _pick(account, month, start, end, search)
    emit({"transactions": [_shown(row) for row in rows[:limit]], "more": max(0, len(rows) - limit), "totals": _totals(rows)})


@bank_app.command("summary", epilog="Example: co bank summary --month 2026-12")
def summary(account: Optional[str] = ACCOUNT, month: Optional[str] = MONTH, start: Optional[str] = START,
            end: Optional[str] = END):
    """Total the money in and out by account and by month, for each currency. Prints no single payment and no description. Read-only."""
    rows = _pick(account, month, start, end)
    months = {name: _totals([row for row in rows if row["date"].startswith(name)])
              for name in sorted({row["date"][:7] for row in rows})}
    note = {"note": "Money moved between two of these accounts counts as out in one and in in the other."}
    accounts = _by(rows, "account")
    emit({"totals": _totals(rows), "accounts": accounts, "months": months, **(note if len(accounts) > 1 else {})})


@bank_app.command("check", epilog="Example: co bank check --from 2026-07-01")
def check(account: Optional[str] = ACCOUNT, start: Optional[str] = START, end: Optional[str] = END):
    """List charges that came twice within three days, payments that repeat every week, month or year, and payments far above the usual for the same payee. It reports; whether something is wrong is for the user to say. Read-only."""
    payees = defaultdict(list)
    for row in reversed(_pick(account, None, start, end)):
        if Decimal(row["amount"]) < 0:
            payees[row["account"], row["currency"], _payee(row["description"])].append(row)
    first = min((rows[0]["date"] for rows in payees.values()), default=None)
    emit({"charged_twice": [found for rows in payees.values() for found in _twice(rows)],
          "repeating": [found for rows in payees.values() for found in _repeating(rows, first)],
          "stand_out": [found for rows in payees.values() for found in _stand_out(rows)]})


def _payee(description: str) -> str:
    """The words of a description without the numbers and dates that change with each payment."""
    return " ".join(re.sub(r"[\W\d_]+", " ", description.casefold()).split())


def _days(earlier: dict, later: dict) -> int:
    return (date.fromisoformat(later["date"]) - date.fromisoformat(earlier["date"])).days


def _found(rows: list, **more) -> dict:
    return {"description": rows[-1]["description"], "account": rows[-1]["account"], "currency": rows[-1]["currency"],
            "amount": rows[-1]["amount"], **more}


def _twice(rows: list) -> list:
    """Equal charges by one payee at most three days apart."""
    found, amounts = [], defaultdict(list)
    for row in rows:
        amounts[row["amount"]].append(row)
    for equal in amounts.values():
        close = [row for at, row in enumerate(equal) if (at and _days(equal[at - 1], row) <= 3)
                 or (at + 1 < len(equal) and _days(row, equal[at + 1]) <= 3)]
        found += [_found(close, dates=[row["date"] for row in close])] if close else []
    return found


def _repeating(rows: list, first: str) -> list:
    """At least three payments at a steady distance, two for a year, with at most one change of price."""
    gaps = [_days(earlier, later) for earlier, later in zip(rows, rows[1:])]
    prices = list(dict.fromkeys(row["amount"] for row in rows))
    every = next((name for name, low, high, least in (("week", 6, 8, 2), ("month", 26, 35, 2), ("year", 350, 380, 1))
                  if len(gaps) >= least and all(low <= gap <= high for gap in gaps)), None)
    if not every or len(prices) > 2:
        return []
    started = _days({"date": first}, rows[0]) > 45  # nothing like it in the first weeks of the statements
    return [_found(rows, every=every, times=len(rows), first=rows[0]["date"], last=rows[-1]["date"], new=started,
                   **({"amount_before": prices[0]} if len(prices) == 2 else {}))]


def _stand_out(rows: list) -> list:
    """Payments of more than three times the usual, where the payee was paid at least five times."""
    usual = median(Decimal(row["amount"]) for row in rows)
    return [_found([row], date=row["date"], usual=str(usual)) for row in rows
            if len(rows) >= 5 and Decimal(row["amount"]) < 3 * usual]


@bank_app.command("forget", epilog='Example: co bank forget --yes  |  co bank forget --account "everyday" --yes')
def forget(account: Optional[str] = typer.Option(None, help="Only the account with exactly this name"),
           yes: bool = typer.Option(False, help="Delete; otherwise preview")):
    """Delete the imported transactions from this computer, all of them or one account's. Deletes only co's copy, with --yes; the downloaded files stay."""
    going = [row for row in _pick(account) if account in (None, row["account"])]
    names = sorted({row["account"] for row in going})
    if not going:
        raise ExperimentError(f"No imported account is called exactly {account}. Next: co bank summary lists the names")
    if not mutation(yes, "Delete imported transactions", {"accounts": names, "transactions": len(going)},
                    note="Only co's copy goes. The downloaded statement files stay and can be imported again."):
        return
    left = {name: row for name, row in _load().items() if row["account"] not in names}
    _save(left) if left else _store().unlink()
    emit({"deleted": len(going), "accounts": names, "left": len(left)})


@up_app.command("accounts", epilog="Example: co up accounts")
def up_accounts():
    """List the customer's Up accounts with their balances. Read-only."""
    emit(request(f"{UP}/accounts", token=key("UP_TOKEN"), params={"page[size]": 100}))


@up_app.command("transactions", epilog="Example: co up transactions --since 2026-12-01 -n 20")
def up_transactions(
    since: Optional[str] = typer.Option(None, help="First day, such as 2026-12-01"),
    until: Optional[str] = typer.Option(None, help="Up to the start of this day"),
    account: Optional[str] = typer.Option(None, help="Account id from co up accounts; all accounts when left out"),
    limit: int = typer.Option(30, "--limit", "-n", min=1, max=100, help="Page size"),
    next_page: Optional[str] = typer.Option(None, "--next", help="links.next from the previous answer, in quotes"),
):
    """List transactions, newest first. An amount below zero is money out; HELD is still pending. Read-only."""
    if next_page:
        if not next_page.startswith(UP + "/"):
            raise ExperimentError(f"--next is not an address of Up's API. Next: copy links.next, which starts with {UP}/")
        page, _, query = next_page.partition("?")  # httpx drops a query in the address when it is given params
        emit(request(page, token=key("UP_TOKEN"), params=dict(parse_qsl(query))))
        return
    path = f"accounts/{segment(account)}/transactions" if account else "transactions"
    params = {"page[size]": limit, "filter[since]": _moment(since, "--since"), "filter[until]": _moment(until, "--until")}
    emit(request(f"{UP}/{path}", token=key("UP_TOKEN"), params=params))


def _moment(value: Optional[str], option: str) -> Optional[str]:
    """The start of that day on this computer's clock, with its offset, as Up asks for."""
    return datetime.fromisoformat(value).astimezone().isoformat() if _day(value, option) else None
