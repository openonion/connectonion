"""`co bank` and `co up` (#4327), offline: statements in the shapes banks export them, with invented payments."""

import json
import os
import stat
from decimal import Decimal

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, bank_files
from connectonion.cli.main import app

runner = CliRunner()
SGML = """OFXHEADER:100
DATA:OFXSGML
CHARSET:1252

<OFX><SIGNONMSGSRSV1><SONRS><FI><ORG>EXAMPLE BANK<FID>1</FI></SONRS></SIGNONMSGSRSV1>
<BANKMSGSRSV1><STMTTRNRS><STMTRS><CURDEF>AUD
<BANKACCTFROM><BANKID>999<ACCTID>123456789<ACCTTYPE>SAVINGS</BANKACCTFROM>
<BANKTRANLIST>{}</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"""
CSV = "Date,Description,Amount\n2026-12-03,Coffee,-4.50\n2026-12-03,Coffee,-4.50\n2026-12-15,Salary,1000.00\n"
NAMED = ["--account", "everyday", "--currency", "AUD"]


def payment(day, amount, number, name="Shop"):
    return f"<STMTTRN><TRNTYPE>DEBIT\n<DTPOSTED>{day}120000[-5:EST]\n<TRNAMT>{amount}\n<FITID>{number}\n<NAME>{name}\n</STMTTRN>"


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path / "co"))
    return tmp_path / "co" / "bank.json"


@pytest.fixture
def file(tmp_path, store):
    def write(content, name="statement.csv"):
        path = tmp_path / name
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
        return str(path)
    return write


def co(*args):
    result = runner.invoke(app, [*args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, [*args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_an_ofx_file_with_unclosed_tags_is_read_with_its_account_shown_as_four_digits(file, store):
    answer = co("bank", "import", file(SGML.format(payment("20261203", "-16.85", 1, "AT&T &amp; Co") +
                                                   payment("20261204", "20,00", 2))))
    [(name, account)] = answer["accounts"].items()
    assert name == "EXAMPLE BANK savings …6789"
    assert account["totals"] == {"AUD": {"money_in": "20.00", "money_out": "16.85", "net": "3.15", "count": 2}}
    assert answer["first"][0]["description"] == "AT&T & Co"
    assert "123456789" not in store.read_text(encoding="utf-8")


def test_a_bank_that_numbers_payments_from_one_in_every_file_loses_none(file):
    november = file(SGML.format(payment("20261103", "-5.00", 1)), "november.ofx")
    december = file(SGML.format(payment("20261203", "-7.00", 1)), "december.ofx")
    assert co("bank", "import", november)["new"] == 1
    assert co("bank", "import", december)["new"] == 1
    assert co("bank", "import", december)["new"] == 0


def test_ofx_xml_takes_the_currency_of_the_payment_and_reports_what_it_cannot_read(file):
    own = ("<STMTTRN><DTPOSTED>20261203</DTPOSTED><TRNAMT>-9.00</TRNAMT><FITID>1</FITID><MEMO><![CDATA[Café <1>]]></MEMO>"
           "<CURRENCY><CURRATE>1.6</CURRATE><CURSYM>EUR</CURSYM></CURRENCY></STMTTRN>")
    answer = co("bank", "import", file('<?OFX OFXHEADER="200"?>' + SGML[SGML.index("<OFX>"):].format(
        own + payment("20261340", "-1.00", 2))))
    assert (answer["first"][0]["currency"], answer["first"][0]["description"]) == ("EUR", "Café <1>")
    assert answer["read"] == 1 and answer["not_imported"]["lines"] == 1


@pytest.mark.parametrize("content, says", [
    (SGML.format(payment("20261203", "-5.00", 1))[:300], "stops in the middle"),
    (SGML.format(payment("20261203", "-5.00", 1)[:-10] + payment("20261204", "-7.00", 2)), "stops in the middle"),
    ("<OFX><INVSTMTRS></INVSTMTRS></OFX>", "no bank or credit card statement"),
    (b"PK\x03\x04rest", "spreadsheet"),
    ("a,b,c\nx,y,z\n", "1=a  2=b  3=c"),
    ("Date,Description,Amount\nnever,Coffee,-1.00\n", "No line of this file"),
])
def test_a_file_that_is_not_a_readable_statement_says_what_to_do(file, store, content, says):
    message = failure("bank", "import", file(content), *([] if "<OFX>" in str(content) else NAMED))
    assert says in message and "Next:" in message
    assert not store.exists()


def test_two_equal_coffees_stay_two_and_an_overlapping_file_adds_only_what_is_new(file):
    assert co("bank", "import", file(CSV), *NAMED)["new"] == 3
    assert co("bank", "import", file(CSV), *NAMED)["new"] == 0
    longer = CSV + "2026-12-03,Coffee,-4.50\n2026-12-20,Books,-30.00\n"
    assert co("bank", "import", file(longer), "--account", "Everyday", "--currency", "AUD")["new"] == 2
    answer = co("bank", "summary")
    assert list(answer["accounts"]) == ["everyday"]
    assert answer["totals"]["AUD"] == {"money_in": "1000.00", "money_out": "43.50", "net": "956.50", "count": 5}


def test_everything_a_file_does_not_say_is_asked_for_at_once_and_nothing_is_saved(file, store):
    unclear = file("Date,Details,Amount\n05/06/2026,Coffee,4.500\n")
    message = failure("bank", "import", unclear)
    for asked in ("--account", "--currency", "--date-order", "--decimal", "--positive"):
        assert asked in message
    assert not store.exists()
    answer = co("bank", "import", unclear, *NAMED, "--date-order", "dmy", "--decimal", ".", "--positive", "out")
    assert (answer["first"][0]["date"], answer["first"][0]["amount"]) == ("2026-06-05", "-4.500")


def test_one_date_that_fits_only_one_order_settles_the_whole_file(file):
    rows = "Date,Details,Debit,Credit,Balance\n05/06/2026,Rent,900.00,,100.00\n13/06/2026,Pay,,\"1,234.56\",\"1,334.56\"\n"
    answer = co("bank", "import", file(rows), *NAMED)
    assert [row["date"] for row in answer["first"]] == ["2026-06-05", "2026-06-13"]
    assert [row["amount"] for row in answer["first"]] == ["-900.00", "1234.56"]
    assert answer["balance_fits"].startswith("1 of 1 ")


def test_a_german_file_in_utf_16_reads_its_decimal_comma(file):
    rows = "Buchungstag;Verwendungszweck;Betrag;Währung\n01.02.2026;Miete;-1.234,56;EUR\n15.02.2026;Gehalt;2.500,00;EUR\n"
    answer = co("bank", "import", file(rows.encode("utf-16")), "--account", "giro")
    assert answer["accounts"]["giro"]["totals"]["EUR"]["net"] == "1265.44"


def test_a_chinese_wallet_file_is_read_below_its_preamble_and_neutral_rows_are_counted_apart(file):
    rows = ("支付宝账户：someone\n共4笔记录\n\n交易时间 ,交易对方 ,商品说明 ,收/支 ,金额 ,交易状态 \n"
            "2026-12-03 09:00:00 ,面馆 ,午饭 ,支出 ,28.16 ,交易成功 \n2026-12-04 09:00:00 ,朋友 ,/ ,收入 ,¥5.00 ,交易成功 \n"
            "2026-12-05 09:00:00 ,余额宝 ,转入 ,不计收支 ,99.00 ,交易成功 \n"
            "2026-12-06 09:00:00 ,书店 ,书 ,支出 ,30.00(已退款10.00) ,交易成功 \n")
    answer = co("bank", "import", file(rows.encode("gb18030")), "--account", "支付宝", "--currency", "CNY")
    assert answer["columns"]["direction"].strip() == "收/支"
    assert answer["first"][0]["description"] == "面馆 | 午饭"
    assert answer["neither_in_nor_out"] == 1
    assert answer["accounts"]["支付宝"]["totals"]["CNY"] == {"money_in": "5.00", "money_out": "48.16", "net": "-43.16", "count": 3}


def test_a_file_without_a_header_is_read_with_columns_named_by_number(file):
    answer = co("bank", "import", file("12/31/2026,Coffee,4.50,,95.50\n12/31/2026,Refund,,2.00,97.50\n"), *NAMED,
                "--column", "date=1", "--column", "description=2", "--column", "debit=3", "--column", "credit=4")
    assert [row["amount"] for row in answer["first"]] == ["-4.50", "2.00"]
    assert "--column takes" in failure("bank", "import", file(CSV), "--column", "colour=1")


def test_preview_saves_nothing(file, store):
    assert co("bank", "import", file(CSV), *NAMED, "--preview")["saved"] is False
    assert not store.exists()


@pytest.mark.parametrize("text, mark, amount", [
    ("1,234.56", ".", "1234.56"), ("1.234,56", ",", "1234.56"), ("(45.00)", ".", "-45.00"), ("45.00 DR", ".", "-45.00"),
    ("45.00 CR", ".", "45.00"), ("- $220.00", ".", "-220.00"), ("12.00-", ".", "-12.00"), ("\u221212.00", ".", "-12.00"),
    ("1 234,50 €", ",", "1234.50"), ("1,23,456.00", ".", "123456.00"), ("12,34", ".", None), ("5.00 of 9.00", ".", None),
    ("", ".", None),
])
def test_the_ways_banks_write_an_amount(text, mark, amount):
    assert bank_files.money(text, mark) == (None if amount is None else Decimal(amount))


@pytest.mark.parametrize("text, day", [
    ("2026-12-03 10:00", "2026-12-03"), ("20261203", "2026-12-03"), ("2026年12月3日", "2026-12-03"), ("03.12.26", "2026-12-03"),
    ("3-Dec-2026", "2026-12-03"), ("Dec 3, 2026", "2026-12-03"), ("31/02/2026", None), ("合计", None),
])
def test_the_ways_banks_write_a_date(text, day):
    assert bank_files.day(text, "dmy") == day


def test_list_filters_and_hides_card_numbers_and_summary_shows_no_payment(file):
    co("bank", "import", file(CSV + "2026-11-01,Card 4111111111111111 KIOSK,-2.00\n"), *NAMED)
    answer = co("bank", "list", "--from", "2026-12-01", "--search", "coffee", "-n", "1")
    assert (len(answer["transactions"]), answer["more"], answer["totals"]["AUD"]["money_out"]) == (1, 1, "9.00")
    assert co("bank", "list", "--month", "2026-11")["transactions"][0]["description"] == "Card …1111 KIOSK"
    assert "Coffee" not in json.dumps(co("bank", "summary", "--month", "2026-12"))
    assert "is not a date" in failure("bank", "list", "--from", "2026-13-01")
    assert "everyday" in failure("bank", "list", "--account", "savings")


def test_check_reports_a_double_charge_a_subscription_with_a_new_price_and_an_outlier(file):
    rows = ["2026-01-02,Rent,-900.00", "2026-11-02,Cinema,-31.00", "2026-11-03,Cinema,-31.00"]
    rows += [f"2026-{month:02d}-17,STREAM {month}99,{price}" for month, price in ((9, "-9.99"), (10, "-9.99"), (11, "-12.99"))]
    rows += [f"2026-0{month}-0{month},Grocer {month},-{40 + month}.00" for month in range(1, 6)] + ["2026-06-20,Grocer 9,-400.00"]
    co("bank", "import", file("Date,Payee,Amount\n" + "\n".join(rows)), *NAMED)
    answer = co("bank", "check")
    assert [found["dates"] for found in answer["charged_twice"]] == [["2026-11-02", "2026-11-03"]]
    [stream] = answer["repeating"]
    assert (stream["every"], stream["amount"], stream["amount_before"], stream["new"]) == ("month", "-12.99", "-9.99", True)
    assert [found["amount"] for found in answer["stand_out"]] == ["-400.00"]


def test_forget_previews_then_leaves_no_file_behind(file, store):
    co("bank", "import", file(CSV), *NAMED)
    if os.name != "nt":
        assert stat.S_IMODE(store.stat().st_mode) == 0o600
    assert co("bank", "forget")["body"] == {"accounts": ["everyday"], "transactions": 3}
    assert "exactly every" in failure("bank", "forget", "--account", "every", "--yes")
    assert store.exists()
    assert co("bank", "forget", "--yes") == {"deleted": 3, "accounts": ["everyday"], "left": 0}
    assert list(store.parent.iterdir()) == []
    assert "co bank import" in failure("bank", "list")


@pytest.fixture
def up(monkeypatch):
    calls = []
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: "up:yeah:invented" if name == "UP_TOKEN" else None)
    monkeypatch.setattr(httpx, "request", lambda method, url, **sent: calls.append((method, url, sent)) or
                        httpx.Response(200, json={"data": [], "links": {"prev": None, "next": None}}))
    return calls


def test_up_reads_one_account_from_a_day_with_the_token_in_the_header_only(up):
    co("up", "transactions", "--account", "a/b", "--since", "2026-12-01", "-n", "5")
    [(method, url, sent)] = up
    assert (method, url) == ("GET", "https://api.up.com.au/api/v1/accounts/a%2Fb/transactions")
    assert sent["headers"] == {"Authorization": "Bearer up:yeah:invented"}
    assert sent["params"]["page[size]"] == 5
    assert sent["params"]["filter[since]"].startswith("2026-12-01T00:00:00") and len(sent["params"]["filter[since]"]) == 25


def test_up_follows_only_its_own_next_page_so_the_token_goes_nowhere_else(up):
    page = "https://api.up.com.au/api/v1/transactions"
    assert co("up", "transactions", "--next", page + "?page[size]=2&filter[since]=2026-12-01T00:00:00%2B11:00&page[after]=abc")["data"] == []
    # httpx drops the query of an address when params is given, so the cursor has to travel in params
    assert up[0][2]["params"] == {"page[size]": "2", "filter[since]": "2026-12-01T00:00:00+11:00", "page[after]": "abc"}
    assert "links.next" in failure("up", "transactions", "--next", "https://api.up.com.au.example.com/api/v1/x")
    assert [url for _, url, _ in up] == [page]
