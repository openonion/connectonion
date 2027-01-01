"""`co energy` (#4391), offline: an invented home's meter file, invented bills, and invented plans in the Consumer Data Right's format."""

import json

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
ALL = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"]


def day(date, at=None, kwh="1", quality="A"):
    """One day of half hours with a load in each hour of `at`, which is Eastern Standard Time as in every meter file."""
    values = [kwh if at is not None and half // 2 in at else "0" for half in range(48)]
    return ["300", date, *values, quality, "", "", "20260301000000", ""]


def meter(tmp_path, *rows, name="meter.csv"):
    """rows are 300 records, or a channel's name, which starts its 200 record."""
    lines = [["100", "NEM12", "202603010000", "MDA", "Ret"]]
    for row in rows:
        lines.append(["200", "6001000000", "E1B1", "1", row, "N1", "SERIAL1", "kWh", "30", ""] if isinstance(row, str) else row)
    (tmp_path / name).write_text("\n".join(",".join(line) for line in [*lines, ["900"]]), encoding="utf-8")
    return str(tmp_path / name)


def flat(price="0.30", daily="1.00", **more):
    return {"pricingModel": "SINGLE_RATE", "tariffPeriod": [{
        "startDate": "01-01", "endDate": "12-31", "dailySupplyCharge": daily, "rateBlockUType": "singleRate",
        "singleRate": {"rates": [{"unitPrice": price}]}}], **more}


def by_hour(zone, start="15:00", end="21:00"):
    rates = [{"type": "PEAK", "rates": [{"unitPrice": "0.50"}], "timeOfUse": [{"days": ALL, "startTime": start, "endTime": end}]},
             {"type": "OFF_PEAK", "rates": [{"unitPrice": "0.20"}], "timeOfUse": [{"days": ALL, "startTime": end[:4] + "0" if end.endswith("9") else end,
                                                                                    "endTime": start}]}]
    return {"pricingModel": "TIME_OF_USE", **({"timeZone": zone} if zone else {}), "tariffPeriod": [{
        "startDate": "01-01", "endDate": "12-31", "dailySupplyCharge": "1.00", "rateBlockUType": "timeOfUseRates", "timeOfUseRates": rates}]}


@pytest.fixture
def regulator(monkeypatch):
    """regulator.sell(name, contract, ...) adds a plan of the retailer "sun"; regulator.asked lists (version, path)."""
    class Regulator:
        plans, contracts, asked = [], {}, []

        def sell(self, name, contract, distributors=("Ausgrid",), included=("2000-2100",), **more):
            self.plans.append({"planId": name, "displayName": name, "brandName": "Sun", "customerType": "RESIDENTIAL",
                               "geography": {"distributors": list(distributors), "includedPostcodes": list(included)}, **more})
            self.contracts[name] = contract

    one = Regulator()
    one.plans, one.contracts, one.asked = [], {}, []

    def send(method, url, params=None, headers=None, **_):
        path = httpx.URL(url).path
        one.asked.append((headers["x-v"], path))
        if not path.startswith("/sun/"):
            return httpx.Response(404, json={})
        if path.endswith("/plans"):
            page = params["page"]
            return httpx.Response(200, json={"data": {"plans": one.plans[page - 1:page]}, "meta": {"totalPages": len(one.plans)}})
        contract = one.contracts[path.split("/")[-1]]
        return httpx.Response(200, json={"data": {"electricityContract": contract}}) if contract else httpx.Response(404, json={})

    monkeypatch.setattr(httpx, "request", send)
    return one


def energy(*args):
    result = runner.invoke(app, ["energy", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["energy", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def plans(path, *more):
    return energy("plans", path, "--postcode", "2000", "--retailer", "sun", *more)


def test_gst_is_added_and_every_sum_is_shown(regulator, tmp_path):
    regulator.sell("flat", flat())
    [plan] = plans(meter(tmp_path, "E1", day("20260701", at=[7, 8])))["plans"]
    assert plan["dollars"] == "2.42"  # (1.00 + 4 x 0.30) x 1.1
    assert plan["sums"] == ["E1: 4.000 kWh x 0.30 = 1.20", "daily charge: 1 days x 1.00 = 1.00", "GST: 10 percent of the above = 0.22"]


@pytest.mark.parametrize("zone, date, dollars", [
    ("LOCAL", "20260115", "2.20"),  # summer: 14:00 on the meter is 15:00 on the clock, so it is peak
    ("AEST", "20260115", "1.54"), (None, "20260115", "1.54"),  # the standard's default is AEST
    ("LOCAL", "20260715", "1.54")])  # winter: both clocks agree
def test_peak_hours_follow_the_plans_own_clock(regulator, tmp_path, zone, date, dollars):
    regulator.sell("hours", by_hour(zone))
    assert plans(meter(tmp_path, "E1", day(date, at=[14])))["plans"][0]["dollars"] == dollars


def test_an_end_can_be_written_as_20_59_or_21_00(regulator, tmp_path):
    regulator.sell("minute before", by_hour("AEST", end="20:59"))
    regulator.contracts["minute before"]["tariffPeriod"][0]["timeOfUseRates"][1]["timeOfUse"][0]["startTime"] = "21:00"
    regulator.sell("full hour", by_hour("AEST", end="21:00"))
    first, second = plans(meter(tmp_path, "E1", day("20260715", at=[20, 21])))["plans"]
    assert first["dollars"] == second["dollars"] == "2.64"


def test_steps_are_counted_per_period(regulator, tmp_path):
    contract = flat()
    contract["tariffPeriod"][0]["singleRate"] = {"period": "P1D", "rates": [{"unitPrice": "0.40", "volume": 3}, {"unitPrice": "0.10"}]}
    regulator.sell("steps", contract)
    [plan] = plans(meter(tmp_path, "E1", day("20260701", at=range(5)), day("20260702")))["plans"]
    assert plan["sums"][:2] == ["E1: 6.000 kWh x 0.40 = 2.40", "E1: 4.000 kWh x 0.10 = 0.40"]


def test_solar_is_paid_back_without_gst(regulator, tmp_path):
    regulator.sell("solar", flat(solarFeedInTariff=[{"payerType": "RETAILER", "singleTariff": {"rates": [{"unitPrice": "0.05"}]}}]))
    [plan] = plans(meter(tmp_path, "E1", day("20260701"), "B1", day("20260701", at=range(10, 14))))["plans"]
    assert plan["sums"][-1] == "solar sold: 8.000 kWh x 0.05 = -0.40" and plan["dollars"] == "0.70"


def test_a_controlled_load_has_its_own_price_and_daily_charge(regulator, tmp_path):
    regulator.sell("with", flat(controlledLoad=[{"singleRate": {"dailySupplyCharge": "0.10", "rates": [{"unitPrice": "0.15"}]}}]))
    regulator.sell("without", flat())
    path = meter(tmp_path, "E1", day("20260701"), "E2", day("20260701", at=[1]))
    first, second = plans(path)["plans"]
    assert first["dollars"] == "1.54" and "controlled load" in second["not_computed"]


def test_each_day_uses_the_price_list_of_its_season(regulator, tmp_path):
    contract = flat(daily="1.00")
    winter, summer = contract["tariffPeriod"][0], {**contract["tariffPeriod"][0], "dailySupplyCharge": "2.00"}
    contract["tariffPeriod"] = [{**winter, "startDate": "04-01", "endDate": "10-31"}, {**summer, "startDate": "11-01", "endDate": "03-31"}]
    regulator.sell("seasons", contract)
    assert plans(meter(tmp_path, "E1", day("20260331"), day("20260401")))["plans"][0]["dollars"] == "3.30"


def test_what_cannot_be_computed_is_said_and_comes_last(regulator, tmp_path):
    demand = flat()
    demand["tariffPeriod"].append({**demand["tariffPeriod"][0], "rateBlockUType": "demandCharges"})
    regulator.sell("demand", demand)
    regulator.sell("wholesale", {**flat(), "pricingModel": "FLEXIBLE"})
    regulator.sell("gone", None)
    regulator.sell("flat", flat())
    rows = plans(meter(tmp_path, "E1", day("20260701")))["plans"]
    assert [row["plan"] for row in rows] == ["flat", "demand", "wholesale", "gone"]
    assert "demand charge" in rows[1]["not_computed"] and "FLEXIBLE" in rows[2]["not_computed"] and "404" in rows[3]["not_computed"]


def test_discounts_fees_and_conditions_are_named_and_left_out(regulator, tmp_path):
    regulator.sell("club", flat(discounts=[{"displayName": "Pay on time", "type": "CONDITIONAL"}], eligibility=[{"type": "SENIOR_CARD"}],
                                fees=[{"type": "MEMBERSHIP", "term": "MONTHLY", "amount": "15.00"}]))
    [plan] = plans(meter(tmp_path, "E1", day("20260701")))["plans"]
    assert plan["dollars"] == "1.10"
    assert plan["not_in_the_sum"] == ["discount, conditional: Pay on time", "fee, membership: 15.00 monthly", "only for: senior_card"]


def test_only_household_plans_for_the_postcode_and_network_are_read(regulator, tmp_path):
    regulator.sell("mine", flat())
    regulator.sell("shop", flat(), customerType="BUSINESS")
    regulator.sell("elsewhere", flat(), included=["2300"])
    regulator.sell("left out", flat(), geography={"distributors": ["Ausgrid"], "excludedPostcodes": ["2000"]})
    regulator.sell("other wires", flat(), distributors=["Endeavour"])
    answer = plans(meter(tmp_path, "E1", day("20260701")), "--network", "ausgrid")
    assert [plan["plan"] for plan in answer["plans"]] == ["mine"]
    assert [asked for asked in regulator.asked if "/plans/" in asked[1]] == [("3", "/sun/cds-au/v1/energy/plans/mine")]


def test_the_limit_says_how_many_plans_were_not_read(regulator, tmp_path):
    for name in "abc":
        regulator.sell(name, flat())
    answer = plans(meter(tmp_path, "E1", day("20260701")), "-n", "1")
    assert len(answer["plans"]) == 1 and answer["plans_not_read"] == 2


def test_a_day_that_comes_twice_counts_once_and_days_can_be_chosen(regulator, tmp_path):
    regulator.sell("flat", flat())
    path = meter(tmp_path, "E1", day("20260701", at=[1], quality="S14"), day("20260701", at=[1, 2]), day("20260702", at=[1]))
    assert plans(path)["kwh"] == {"E1": 6.0} and plans(path)["days_with_estimates"] == 1
    answer = plans(path, "--from", "2026-07-02", "--to", "2026-07-02")
    assert (answer["days"], answer["kwh"]) == (1, {"E1": 2.0})


@pytest.mark.parametrize("rows", [["E1", day("20260701")[:30]], ["E1", [*day("20260701")[:40], "", *day("20260701")[41:]]],
                                  ["E1", ["300", "20260701", *["1"] * 96, "A"]], ["Q1", day("20260701")]])
def test_a_broken_meter_file_is_refused_before_anything_is_asked(regulator, tmp_path, rows):
    assert "Next:" in failure("plans", meter(tmp_path, *rows), "--postcode", "2000", "--retailer", "sun") and regulator.asked == []


def test_a_wrong_postcode_retailer_or_file_says_what_to_do(regulator, tmp_path):
    path = meter(tmp_path, "E1", day("20260701"))
    (tmp_path / "other.csv").write_text("date,kwh\n", encoding="utf-8")
    assert "four digits" in failure("plans", path, "--postcode", "6000", "--retailer", "sun")
    assert "NEM12" in failure("plans", str(tmp_path / "other.csv"), "--postcode", "2000", "--retailer", "sun")
    assert "list of retailers" in failure("plans", path, "--postcode", "2000", "--retailer", "moon")


BEFORE = {"days": 90, "daily": 1.05, "usage": [{"name": "any", "kwh": 900, "price": 0.31}], "total": 373.50}
AFTER = {"days": 99, "daily": 1.20, "usage": [{"name": "any", "kwh": 1188, "price": 0.34}], "total": 502.72}


def explain(tmp_path, before=BEFORE, after=AFTER, run=energy):
    (tmp_path / "bills.json").write_text(json.dumps({"before": before, "after": after}), encoding="utf-8")
    return run("explain", str(tmp_path / "bills.json"))


def test_the_parts_add_up_to_the_change(tmp_path):
    """9 more days cost 9 x 1.05 and 90 kWh; 12 kWh a day in place of 10 is 198 kWh; the prices rose by 0.15 a day and 0.03 a kWh."""
    answer = explain(tmp_path)
    assert (answer["more_days"], answer["more_use_a_day"], answer["higher_prices"]) == ("37.35", "61.38", "50.49")
    assert answer["change"] == "129.22" and answer["rest"] == "-20.00"
    assert answer["sums"]["more_use_a_day"] == ["any: (1188 - 900 / 90 x 99) kWh x 0.31 = 61.38"]


def test_two_equal_bills_have_nothing_to_explain(tmp_path):
    answer = explain(tmp_path, after=BEFORE)
    assert [answer[part] for part in ("change", "more_days", "more_use_a_day", "higher_prices", "rest")] == ["0.00"] * 5


@pytest.mark.parametrize("after", [{**AFTER, "usage": [{"name": "peak", "kwh": 1, "price": 1}]}, {"days": 90}, {**AFTER, "daily": "a lot"}, []])
def test_bills_that_do_not_fit_are_refused(tmp_path, after):
    assert "Next:" in explain(tmp_path, after=after, run=failure)
