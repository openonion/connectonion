"""Statement files for co bank (#4327): OFX and QFX by the standard, CSV by the names banks give their columns.

A reader returns (transactions, facts). A transaction has account, date, amount (Decimal, below zero is money out),
currency, description and identity, which is the bank's own id in OFX and the description in CSV.
What a file cannot say, such as whether 05/06 is June or May, is asked for and never guessed.
"""

import csv
import hashlib
import html
import io
import re
import unicodedata
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Optional

from .api import ExperimentError

# Column names, first choice first. Every description column in a file is used, not only the first.
COLUMNS = {
    "date": "transaction date|date|posting date|posted date|post date|date posted|booking date|value date|completed date"
            "|datetime|buchungstag|datum|fecha|交易日期|交易时间|交易创建时间|交易日|记账日期|记账日|入账日期",
    "amount": "amount|transaction amount|billing amount|betrag|umsatz|montant|importe|bedrag|交易金额|金额|实付金额|入账金额"
              "|记账金额|人民币金额",
    "debit": "debit|debit amount|withdrawal|withdrawals|withdrawal amount|money out|paid out|支出|支出金额|借方金额"
             "|记账金额(支出)|交易金额(支出)",
    "credit": "credit|credit amount|deposit|deposits|deposit amount|money in|paid in|存入|收入|收入金额|贷方金额"
              "|记账金额(收入)|交易金额(收入)",
    "currency": "currency|billing currency|currency code|währung|devise|记账币种|入账货币|币种|币别|货币|交易币种|交易货币",
    "balance": "balance|running balance|runningbalance|account balance|saldo|余额|本次余额|联机余额|账户余额",
    "description": "description|transaction description|details|narrative|payee|merchant|merchant name|name|memo|note"
                   "|reference|verwendungszweck|libellé|concepto|交易对方|商品|商品说明|摘要|交易摘要|交易说明|交易描述"
                   "|交易场所|交易地点|对方户名|对方账户名|对手信息|商户名称|订单标题|附言|交易附言|客户摘要",
}
FIELDS = {field: names.split("|") for field, names in COLUMNS.items()}
OUT = {"debit", "dr", "d", "out", "withdrawal", "支出", "借"}
IN = {"credit", "cr", "c", "in", "deposit", "收入", "贷"}
NEITHER = {"/", "不计收支", "中性交易"}
CHINESE_MONEY = {"人民币": "CNY", "人民币元": "CNY", "RMB": "CNY", "美元": "USD", "港币": "HKD", "日元": "JPY", "欧元": "EUR"}
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()


def read(path: str, account: Optional[str], currency: Optional[str], options: dict) -> tuple:
    try:
        data = Path(path).expanduser().read_bytes()
    except OSError as error:
        raise ExperimentError(f"Cannot read {path} ({type(error).__name__}). Next: check the path of the downloaded file")
    if data[:4] in (b"PK\x03\x04", b"%PDF", b"\xd0\xcf\x11\xe0"):
        raise ExperimentError("This is a spreadsheet, zip or PDF file. Next: download the statement as OFX, QFX or CSV, "
                              "or open it and save it as CSV")
    text = _decode(data)
    if re.search(r"<OFX>", text, re.I):
        if account:
            raise ExperimentError("An OFX file names its own accounts. Next: run it again without --account")
        return _ofx(text)
    return _csv(text, account, currency, options)


def _decode(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        chinese = data.decode("gb18030", "replace")  # any bytes can look Chinese; a column name settles it
        return chinese if "金额" in chinese or "日期" in chinese else data.decode("cp1252", "replace")


def hide_numbers(text: str) -> str:
    """An account or card number inside a description keeps its last four digits only."""
    return re.sub(r"(?:\d{5,}|(?:\d{4}[ -]){3})(\d{4})", r"…\1", " ".join(text.split()))


def money(text: str, mark: str) -> Optional[Decimal]:
    """The one amount in text, where mark is the decimal mark; None when there is no amount or more than one."""
    text = unicodedata.normalize("NFKC", text).replace("\u2212", "-").strip()
    if refunded := re.fullmatch(r"(.+)\(已退款(.+)\)", text):  # JD: 131.77(已退款89.84) is 131.77 of which 89.84 came back
        paid, back = money(refunded[1], mark), money(refunded[2], mark)
        return None if paid is None or back is None else paid - back
    found = re.findall(r"[.,]?\d(?:[\d.,' ]*\d)?", text)
    other = "," if mark == "." else "."
    if len(found) != 1:
        return None
    whole = rf"\d+|\d{{1,3}}(?:[{other}' ]\d{{2,3}})*[{other}' ]\d{{3}}"  # India groups by two: 1,23,456.00
    number = re.fullmatch(rf"({whole})?(?:[{mark}](\d+))?", found[0])
    if not number:
        return None
    value = Decimal(re.sub(r"\D", "", number[1] or "0") + (f".{number[2]}" if number[2] else ""))
    below = "-" in text or text.startswith("(") or re.search(r"dr\b", text, re.I)
    return -value if below and value else value


def day(text: str, order: str) -> Optional[str]:
    """The date a cell starts with, as YYYY-MM-DD. order says how to read 05/06/2026: dmy or mdy."""
    text = re.sub("[年月]", "-", unicodedata.normalize("NFKC", text)).strip()
    if found := re.match(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", text) or re.match(r"(\d{4})(\d\d)(\d\d)", text):
        year, month, number = found.groups()
    elif found := re.match(r"(\d{1,2})[-/. ](\d{1,2})[-/. ](\d{4}|\d{2})(?!\d)", text):
        number, month, year = found.groups() if order == "dmy" else (found[2], found[1], found[3])
    elif found := re.match(r"(?:(\d{1,2})[- ])?([a-z]{3})[a-z]*[- .,]+(?:(\d{1,2}),? )?(\d{4}|\d{2})(?!\d)", text, re.I):
        number, month, year = found[1] or found[3] or 0, _month(found[2]), found[4]
    else:
        return None
    try:
        return date(int(year) + (2000 if len(year) == 2 else 0), int(month), int(number)).isoformat()
    except ValueError:
        return None


def _month(name: str) -> int:
    return MONTHS.index(name.lower()) + 1 if name.lower() in MONTHS else 0


def _ofx(text: str) -> tuple:
    """OFX 1 leaves most tags open and OFX 2 is XML; in both, statements and transactions are closed."""
    text = re.sub(r"<!\[CDATA\[(.*?)\]\]>", lambda found: html.escape(found[1]), text, flags=re.S)
    for tag in ("(?:CC)?STMTRS", "STMTTRN"):  # an open payment would swallow the next one
        if len(re.findall(f"<{tag}>", text, re.I)) != len(re.findall(f"</{tag}>", text, re.I)):
            raise ExperimentError("This OFX file stops in the middle of a statement or payment. Next: download it again")
    statements = re.findall(r"<(?:CC)?STMTRS>(.*?)</(?:CC)?STMTRS>", text, re.S | re.I)
    if not statements:
        raise ExperimentError("This OFX file holds no bank or credit card statement; investment accounts are not read. "
                              "Next: download the statement of a bank or card account")
    rows, skipped = [], []
    bank = _tag(text, "ORG")
    for statement in statements:
        account = _ofx_account(statement, bank)
        for block in re.findall(r"<STMTTRN>(.*?)</STMTTRN>", statement, re.S | re.I):
            row = _ofx_row(block, _tag(statement, "CURDEF"), account)
            rows.append(row) if row["date"] and row["amount"] is not None else skipped.append(" ".join(block.split()))
    return rows, {"not_imported": skipped}


def _tag(block: str, name: str) -> str:
    found = re.search(rf"<{name}>([^<\r\n]*)", block, re.I)
    return re.sub(r"&#?\w+;", lambda entity: html.unescape(entity[0]), found[1]).strip() if found else ""


def _ofx_account(statement: str, bank: str) -> tuple:
    """(what to show, what tells accounts apart). The number itself is not kept, only its last four digits."""
    number = _tag(statement, "ACCTID")
    shown = " ".join(filter(None, [bank, (_tag(statement, "ACCTTYPE") or "card").lower(), "…" + number[-4:]]))
    return shown, hashlib.sha256(f"{_tag(statement, 'BANKID')} {number}".encode()).hexdigest()[:16]


def _ofx_row(block: str, currency: str, account: tuple) -> dict:
    amount, name, memo = _tag(block, "TRNAMT"), _tag(block, "NAME"), _tag(block, "MEMO")
    own = re.search(r"<CURRENCY>.*?<CURSYM>(\w{3})", block, re.S | re.I)
    mark = "," if amount.rfind(",") > amount.rfind(".") else "."  # the standard allows both as the decimal mark
    words = [memo] if memo.startswith(name) and memo else [name, memo] if memo else [name]
    described = " | ".join(filter(None, words)) or " ".join([_tag(block, "TRNTYPE"), _tag(block, "CHECKNUM")]).strip()
    return {"account": account[0], "account_id": account[1], "date": day(_tag(block, "DTPOSTED"), "dmy"),
            "amount": money(amount, mark), "currency": (own[1] if own else currency).upper(),
            "description": hide_numbers(described), "identity": _tag(block, "FITID") or described}


def _csv(text: str, account: Optional[str], currency: Optional[str], options: dict) -> tuple:
    start, columns, rows = _table(text, options["columns"])
    header = rows[start][1] if start >= 0 else []
    rows = [(line, row) for line, row in rows[start + 1:] if any(cell.strip() for cell in row)]
    way = columns.pop("direction", None) or _direction(rows, columns)
    columns["description"] = [index for index in columns["description"] if index != way]
    order, mark, needs = _settle(rows, columns, options)
    needs += [] if account else ['the account: --account "a name you choose, the same one every time"']
    needs += [] if currency or "currency" in columns else ["the currency: --currency AUD"]
    needs += [] if columns["description"] else ["which column describes the payment: --column description=NAME, one of "
                                                + ", ".join(filter(None, map(str.strip, header or ["1", "2", "3"])))]
    signs = [money(_cell(row, columns["amount"]), mark or ".") for _, row in rows] if "amount" in columns else []
    if way is None and signs and not options["positive"] and all((sign or 0) >= 0 for sign in signs):
        needs.append("what an amount without a minus is, here all of them: --positive in, or --positive out as many "
                     "credit card files mean it")
    if needs:
        raise ExperimentError("Nothing was imported. The file does not say:\n- " + "\n- ".join(needs)
                              + "\nNext: run it again with those options; ask your user where you cannot know")
    read_row = _row_reader(columns, way, order, mark, account, currency, options["positive"] == "out")
    return _collect(rows, read_row, lambda row: money(_cell(row, columns.get("balance")), mark), _named(header, columns, way))


def _named(header: list, columns: dict, way: Optional[int]) -> dict:
    """Which column was read as what, by the bank's own names, or by position in a file without a header."""
    def name(index):
        return header[index].strip() if index < len(header) else index + 1
    named = {field: [name(one) for one in index] if isinstance(index, list) else name(index)
             for field, index in columns.items()}
    return named if way is None else {**named, "direction": name(way)}


def _collect(rows: list, read_row, balance_of, named: dict) -> tuple:
    """The rows that can be read, and what the person should know about the others."""
    kept, balances, skipped, neither = [], [], [], 0
    for line, row in rows:
        one = read_row(row)
        if one and one["amount"] == "neither":
            neither += 1
        elif one:
            kept.append(one)
            balances.append(balance_of(row))
        else:
            skipped.append(f"line {line}: " + ", ".join(cell.strip() for cell in row if cell.strip()))
    facts = {"columns": named, "not_imported": skipped, "balance_fits": _balance_fits(kept, balances)}
    return kept, {**facts, **({"neither_in_nor_out": neither} if neither else {})}


def _balance_fits(rows: list, balances: list) -> Optional[str]:
    """How much of the file's balance column the amounts explain: all of it means signs and decimal marks are right."""
    steps = [(earlier, later, rows[at]["amount"], rows[at + 1]["amount"])
             for at, (earlier, later) in enumerate(zip(balances, balances[1:])) if None not in (earlier, later)]
    if not steps:
        return None
    oldest_first = sum(later - earlier == second for earlier, later, _, second in steps)
    newest_first = sum(earlier - later == first for earlier, later, first, _ in steps)
    return f"{max(oldest_first, newest_first)} of {len(steps)} balances follow from the one before"


def _cell(row: list, index: Optional[int]) -> str:
    return row[index].strip() if index is not None and index < len(row) else ""


def _normal(name: str) -> str:
    """A column name without its unit: 金额(元), Withdrawal (-), Amount (USD)."""
    name = unicodedata.normalize("NFKC", name).replace("_", " ").strip().lower()
    return re.sub(r"\s*\((元|total|[-+]|[a-z]{3}|[$€£¥])\)$", "", name)


def _recognise(row: list, chosen: dict) -> Optional[dict]:
    """Column positions by field, when this row is the header: a date, and an amount or a debit and credit pair."""
    names, found = [_normal(cell) for cell in row], {}
    for field, known in FIELDS.items():
        places = [names.index(one) for one in known if one in names]
        found[field] = places if field == "description" else places[0] if places else None
    for field, wanted in chosen.items():
        if _normal(wanted) not in names:
            return None
        place = names.index(_normal(wanted))
        found[field] = [place] if field == "description" else place
    if "amount" in chosen or None in (found["debit"], found["credit"]):
        found["debit"] = found["credit"] = None
    else:
        found["amount"] = None
    if found["date"] is None or (found["amount"] is None and found["debit"] is None):
        return None
    return {field: place for field, place in found.items() if place is not None}


def _table(text: str, chosen: dict) -> tuple:
    """(header position, columns, numbered rows). Lines above the header, as Alipay and WeChat write, are passed over."""
    tables = [list(_rows(text, mark)) for mark in ",;\t|"]
    if chosen and all(place.isdecimal() and int(place) for place in chosen.values()):
        columns = {field: int(place) - 1 for field, place in chosen.items()}
        if "date" not in columns or not {"amount", "debit", "credit"} & set(columns):
            raise ExperimentError("Name at least the date and the amount. Next: --column date=1 --column amount=3")
        columns["description"] = [columns["description"]] if "description" in columns else []
        return -1, columns, _widest(tables)
    for rows in tables:
        for at, (_, row) in enumerate(rows):
            if columns := _recognise(row, chosen):
                return at, columns, rows
    raise ExperimentError(f"No header with a date and an amount was recognised.\n{_look(_widest(tables))}\nNext: name the "
                          "columns, by name or by number: --column date=1 --column amount=3 --column description=2 "
                          "(or debit= and credit= in place of amount=)")


def _rows(text: str, mark: str):
    csv.field_size_limit(len(text) + 1)
    reader = csv.reader(io.StringIO(text.replace("\0", "")), delimiter=mark)
    for row in reader:
        yield reader.line_num, row


def _widest(tables: list) -> list:
    """The reading of the file with the most cells."""
    return max(tables, key=lambda rows: sum(len(row) for _, row in rows if len(row) > 2))


def _look(rows: list) -> str:
    """The first lines with several cells, each cell numbered, so the reader can say which is which."""
    shown = [row for _, row in rows if sum(bool(cell.strip()) for cell in row) > 2][:3]
    return "\n".join("  ".join(f"{at}={hide_numbers(cell)[:30]}" for at, cell in enumerate(row, 1)) for row in shown)


def _direction(rows: list, columns: dict) -> Optional[int]:
    """The column that says in or out for each row, known by its values: 支出, DEBIT, 贷 Cr."""
    taken = {place for field, place in columns.items() if field != "description"}
    for at in set(range(max((len(row) for _, row in rows), default=0))) - taken:
        words = {word for _, row in rows for word in _cell(row, at).lower().split()}
        if words & (OUT | IN) and words <= OUT | IN | NEITHER:
            return at
    return None


def _settle(rows: list, columns: dict, options: dict) -> tuple:
    """The date order and decimal mark that the whole file agrees with, and what to ask when two readings are as good."""
    dates = [_cell(row, columns["date"]) for _, row in rows]
    amounts = [_cell(row, columns[field]) for _, row in rows for field in ("amount", "debit", "credit", "balance")
               if field in columns]
    order, same_dates = _best(day, dates, [options["date_order"]] if options["date_order"] else ["dmy", "mdy"])
    mark, same_amounts = _best(money, amounts, [options["decimal"]] if options["decimal"] else [".", ","])
    example = next((one for one in dates if day(one, "dmy") != day(one, "mdy")), "")
    needs = [] if same_dates else [f"whether {example} starts with the day or the month: --date-order dmy or mdy"]
    unclear = next((one for one in amounts if money(one, ".") != money(one, ",")), "")
    needs += [] if same_amounts else [f"whether the mark in {unclear} is a decimal mark: --decimal . or ,"]
    return order, mark, needs


def _best(read_as, cells: list, ways: list) -> tuple:
    """The way that reads the most cells, and False when the other reads as many and differently."""
    results = {way: [read_as(cell, way) for cell in cells] for way in ways}
    counts = {way: sum(one is not None for one in results[way]) for way in ways}
    best = max(ways, key=counts.get)
    return best, all(results[way] == results[best] for way in ways if counts[way] == counts[best])


def _row_reader(columns: dict, way: Optional[int], order: str, mark: str, account: str, currency: Optional[str], flip: bool):
    def read_row(row: list) -> Optional[dict]:
        when, amount = day(_cell(row, columns["date"]), order), _amount(row, columns, way, mark, flip)
        named = _cell(row, columns.get("currency")).upper()
        unit = CHINESE_MONEY.get(named, named) if "currency" in columns else ""
        unit = unit if re.fullmatch("[A-Z]{3}", unit) else (currency or "").upper()
        if when is None or amount is None or not unit:
            return None
        words = dict.fromkeys(_cell(row, index) for index in columns["description"])
        described = hide_numbers(" | ".join(word for word in words if word.strip("/- ")))
        return {"account": account, "account_id": account, "date": when, "amount": amount, "currency": unit,
                "description": described, "identity": described}
    return read_row


def _amount(row: list, columns: dict, way: Optional[int], mark: str, flip: bool):
    """Below zero is money out. A row the file itself calls neither in nor out gives 'neither'."""
    if "amount" not in columns:
        out, into = (money(_cell(row, columns.get(field)), mark) for field in ("debit", "credit"))
        return None if out is None and into is None else abs(into or 0) - abs(out or 0)
    value = money(_cell(row, columns["amount"]), mark)
    words = set(_cell(row, way).lower().split())
    if value is None or way is None:
        return value if value is None or not flip else -value
    return "neither" if words & NEITHER else -abs(value) if words & OUT else abs(value) if words & IN else None
