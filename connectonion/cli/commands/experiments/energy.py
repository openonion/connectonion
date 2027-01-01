"""Power bills (#4391): why one went up, and what other Australian plans would have cost for the same use.

Plans come from the Australian Energy Regulator's public data, in the Consumer Data Right's format. Its prices leave out
the 10 percent GST of a bill. A meter file keeps Eastern Standard Time all year; a plan's peak hours can be in local time.
"""

import csv
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import List, Optional
from zoneinfo import ZoneInfo

import typer

from .api import ExperimentError, emit, group, json_file, request, segment

energy_app = group(
    "energy", "Power bills: why one went up, and what other Australian plans would have cost for the same use.",
    "none, no key and no account. The meter file (NEM12) is one you ask your supplier or network for; it stays on this computer",
    "explain bills.json", writes="Read-only.")

PLANS = "https://cdr.energymadeeasy.gov.au"
EST = timezone(timedelta(hours=10))
ZONES = {"2": "Sydney", "3": "Melbourne", "4": "Brisbane", "5": "Adelaide", "7": "Hobart"}  # by a postcode's first digit
UNITS = {"WH": Decimal("0.001"), "KWH": Decimal(1), "MWH": Decimal(1000)}
PERIODS = {"P1D": 1, "P1M": Decimal(365) / 12, "P3M": Decimal(365) / 4, "P1Y": 365}  # days; price steps count per period
CONTROLLED = "E2"  # the channel that a separately switched hot water system is usually on


class NotComputed(Exception):
    """Why one plan's cost cannot be worked out here. The plan is listed with the reason in place of a wrong number."""


def _cents(dollars: Decimal) -> str:
    return str(dollars.quantize(Decimal("0.01"), ROUND_HALF_UP) + 0)  # + 0 makes -0.00 plain


def _meter_rows(path: str) -> list:
    try:
        rows = list(csv.reader(Path(path).expanduser().read_text(encoding="utf-8-sig").splitlines()))
    except (OSError, UnicodeDecodeError) as error:
        raise ExperimentError(f"{path} cannot be read ({type(error).__name__}). Next: check the path of the meter file") from None
    if not rows or rows[0][:2] != ["100", "NEM12"] or len({row[1] for row in rows if row[:1] == ["200"]}) > 1:
        raise ExperimentError(f"{path} is no NEM12 file of one home: it must start with 100,NEM12 and hold one NMI. Next: ask your "
                              "supplier or network for your interval data in NEM12 format")
    return rows


def read_meter(path: str, first: Optional[datetime], last: Optional[datetime]) -> tuple:
    """({channel: {start of the interval: kWh}}, days with estimates). A day that comes twice counts once, the later one."""
    used, estimated, unit = defaultdict(dict), set(), None
    for number, row in enumerate(_meter_rows(path), 1):
        if row[:1] == ["200"]:
            channel, unit, length = row[4], UNITS.get(row[7].upper()), int(row[8] or 30)
        if row[:1] != ["300"] or unit is None or channel[:1] not in "EB":
            continue  # other records, and channels that count no energy
        day, count = datetime.strptime(row[1], "%Y%m%d"), 1440 // length
        if (first and day < first) or (last and day > last):
            continue
        values, quality = row[2:2 + count], row[2 + count:3 + count]
        if not all(values) or not quality or quality[0][:1] not in tuple("AEFNSV"):
            raise ExperimentError(f"{path}, line {number}: {day:%Y-%m-%d} does not hold {count} values. Next: ask for the file again")
        estimated |= {day} if quality[0] != "A" else set()
        used[channel] |= {day.replace(tzinfo=EST) + timedelta(minutes=step * length): Decimal(value) * unit for step, value in enumerate(values)}
    if used:
        return used, estimated
    raise ExperimentError(f"{path} has no energy for these days. Next: other days, or no --from and --to")


def _days(used: dict) -> list:
    return sorted({at.date() for values in used.values() for at in values})


def _priced(kwh: Decimal, tariff: dict, days: int, name: str) -> list:
    """[(what, dollars)] at one price, or in steps: the first so many kWh of each period at one price, the rest at the next."""
    rates, period, lines = tariff["rates"], tariff.get("period", "P1Y"), []
    if period not in PERIODS or any(rate.get("measureUnit", "KWH") != "KWH" or (rate is not rates[-1] and "volume" not in rate) for rate in rates):
        raise NotComputed(f"its prices are not in plain kWh, or in steps per {period}")
    for rate in rates:
        part = kwh if rate is rates[-1] else min(kwh, Decimal(str(rate["volume"])) * days / PERIODS[period])
        lines.append((f"{name}: {part:.3f} kWh x {rate['unitPrice']}", part * Decimal(rate["unitPrice"])))
        kwh -= part
    return lines


def _within(at: datetime, windows: list) -> bool:
    """Whether an interval that starts then is in one of the windows. Plans write an end both as 20:59 and as 21:00."""
    clock, spans = f"{at:%H:%M}", [(one["startTime"][:5], one["endTime"][:5].replace("00:00", "24:00")) for one in windows
                                   if f"{at:%a}".upper() in one["days"]]
    return any(start <= clock < end if start < end else clock >= start or clock < end for start, end in spans)


def _energy(values: dict, tariff: dict, zone, days: int, name: str) -> list:
    """The lines for one channel, at one price or by the hour."""
    if "singleRate" in tariff:
        return _priced(sum(values.values()), tariff["singleRate"], days, name)
    rates, used = tariff["timeOfUseRates"], defaultdict(Decimal)
    for at, kwh in values.items():
        local = at.astimezone(zone)
        found = next((number for number, rate in enumerate(rates) if _within(local, rate["timeOfUse"])), None)
        if found is None:
            raise NotComputed(f"it gives no price for {local:%a %H:%M}")
        used[found] += kwh
    return [line for number, kwh in sorted(used.items())
            for line in _priced(kwh, rates[number], days, f"{name} {rates[number]['type'].lower()}")]


def _season(periods: list, day: date) -> int:
    """Which price list holds on a day. Its dates have no year and may run over New Year."""
    today = f"{day:%m-%d}"
    found = [number for number, one in enumerate(periods) if (
        one["startDate"] <= today <= one["endDate"] if one["startDate"] <= one["endDate"]
        else today >= one["startDate"] or today <= one["endDate"])]
    if any(periods[number]["rateBlockUType"] == "demandCharges" for number in found):
        raise NotComputed("it has a demand charge, which depends on your highest load")
    if len(found) != 1 or not periods[found[0]].get("dailySupplyCharge"):
        raise NotComputed(f"it does not give one price list with one daily charge for {day}")
    return found[0]


def _bought(contract: dict, used: dict, local) -> list:
    load, seasons, lines = (contract.get("controlledLoad") or [None])[0], defaultdict(set), []
    for day in _days(used):
        seasons[_season(contract["tariffPeriod"], day)].add(day)
    for number, days in seasons.items():
        period = contract["tariffPeriod"][number]
        zone = local if period.get("timeZone", contract.get("timeZone")) == "LOCAL" else EST  # AEST when it says nothing
        daily = [("daily charge", period["dailySupplyCharge"])]
        for channel in sorted(one for one in used if one.startswith("E")):
            if channel == CONTROLLED and not load:
                raise NotComputed(f"it has no price for a controlled load (channel {CONTROLLED})")
            tariff = load if channel == CONTROLLED else period
            lines += _energy({at: kwh for at, kwh in used[channel].items() if at.date() in days}, tariff, zone, len(days), channel)
            if tariff is load:
                daily.append((f"daily charge for {channel}", (load.get("singleRate") or load["timeOfUseRates"][0]).get("dailySupplyCharge")))
        lines += [(f"{what}: {len(days)} days x {price}", len(days) * Decimal(price)) for what, price in daily if price]
    return lines


def cost(contract: dict, used: dict, local) -> dict:
    """What these days would have cost under one plan, with every sum."""
    if contract["pricingModel"] in ("QUOTA", "FLEXIBLE", "FLEXIBLE_CONT_LOAD"):
        raise NotComputed(f"its price model is {contract['pricingModel']}")
    bought = _bought(contract, used, local)
    lines = bought + [("GST: 10 percent of the above", sum(dollars for _, dollars in bought) / 10)]
    sold = sum(kwh for channel, values in used.items() if channel.startswith("B") for kwh in values.values())
    feed_in = next((one for one in contract.get("solarFeedInTariff") or [] if one["payerType"] == "RETAILER"), None)
    if sold and feed_in:
        if "singleTariff" not in feed_in:
            raise NotComputed("it pays for solar by the hour")
        lines += [(what, -dollars) for what, dollars in _priced(sold, feed_in["singleTariff"], len(_days(used)), "solar sold")]
    return {"dollars": _cents(sum(dollars for _, dollars in lines)), "sums": [f"{what} = {_cents(dollars)}" for what, dollars in lines]}


def _get(retailer: str, path: str, version: str, **params) -> dict:
    return request(f"{PLANS}/{segment(retailer)}/cds-au/v1/energy/plans{path}", headers={"x-v": version}, params=params, timeout=60)


def _offers(retailer: str, postcode: str, network: str) -> list:
    """The household plans that a retailer sells at a postcode now."""
    plans, page, pages = [], 1, 1
    while page <= pages:
        try:
            answer = _get(retailer, "", "1", type="ALL", fuelType="ELECTRICITY", effective="CURRENT", page=page, **{"page-size": 1000})
        except ExperimentError as error:
            raise ExperimentError(f"No plans of {retailer}: {str(error).splitlines()[0]} Next: check the short name in the regulator's "
                                  "list of retailers, linked in docs/cli/energy.md", status=error.status) from None
        plans, page, pages = plans + answer["data"]["plans"], page + 1, answer["meta"]["totalPages"]
    return [plan for plan in plans if plan.get("customerType") != "BUSINESS" and _serves(plan.get("geography") or {}, postcode, network)]


def _serves(area: dict, postcode: str, network: str) -> bool:
    sold, not_sold = (any(one[:4] <= postcode <= one[-4:] for one in area.get(codes) or [])
                      for codes in ("includedPostcodes", "excludedPostcodes"))
    return (sold or not area.get("includedPostcodes")) and not not_sold and any(
        network.casefold() in one.casefold() for one in area.get("distributors", [""]))


def _row(retailer: str, plan: dict, used: dict, local) -> dict:
    row = {"plan": plan.get("displayName"), "id": plan["planId"], "retailer": plan["brandName"]}
    try:
        contract = _get(retailer, f"/{segment(plan['planId'])}", "3")["data"]["electricityContract"]
        row |= cost(contract, used, local)
    except (NotComputed, ExperimentError) as reason:  # one plan that cannot be read must not cost the other answers
        return {**row, "not_computed": str(reason).splitlines()[0]}
    return {**row, "not_in_the_sum": [
        *(f"discount, {one['type'].lower()}: {one['displayName']}" for one in contract.get("discounts") or []),
        *(f"fee, {one['type'].lower()}: {one.get('amount') or one.get('rate')} {one['term'].lower()}" for one in contract.get("fees") or []),
        *(f"only for: {one['type'].lower()}" for one in contract.get("eligibility") or [])]}


def _bill(bills: dict, which: str) -> tuple:
    try:
        bill = bills[which]
        lines = {one["name"]: (Decimal(str(one["kwh"])), Decimal(str(one["price"]))) for one in bill["usage"]}
        return int(bill["days"]), Decimal(str(bill["daily"])), lines, Decimal(str(bill["total"]))
    except (KeyError, TypeError, ValueError, ArithmeticError):
        raise ExperimentError(f"The bill {which} needs days, daily, usage (name, kwh, price) and total. Next: co energy explain --help") from None


@energy_app.command("explain", epilog='Example: co energy explain bills.json, which holds {"before": {"days": 90, "daily": 1.05, "usage": '
                                      '[{"name": "anytime", "kwh": 900, "price": 0.31}], "total": 373.50}, "after": {the same}}')
def explain(path: str = typer.Argument(..., help="JSON with the two bills, before and after, in dollars as printed on them. Solar sold is "
                                                 "a usage line with a negative price. - reads stdin")):
    """Split the change between two bills into more days, more use a day and higher prices, and show every sum. Read-only."""
    bills = json_file(path)
    (days, daily, lines, total), (new_days, new_daily, new_lines, new_total) = _bill(bills, "before"), _bill(bills, "after")
    if lines.keys() != new_lines.keys() or not days:
        raise ExperimentError("Both bills need the same names under usage. Next: add a line that one of them lacks, with 0 kwh and the other's price")
    more = new_days - days
    parts = {"more_days": [(f"daily charge: {more} days x {daily}", more * daily)], "more_use_a_day": [],
             "higher_prices": [(f"daily charge: {new_days} days x ({new_daily} - {daily})", new_days * (new_daily - daily))]}
    for name, (kwh, price) in lines.items():
        new_kwh, new_price = new_lines[name]
        parts["more_days"].append((f"{name}: {kwh} kWh / {days} x {more} days x {price}", kwh / days * more * price))
        parts["more_use_a_day"].append((f"{name}: ({new_kwh} - {kwh} / {days} x {new_days}) kWh x {price}", (new_kwh - kwh / days * new_days) * price))
        parts["higher_prices"].append((f"{name}: {new_kwh} kWh x ({new_price} - {price})", new_kwh * (new_price - price)))
    dollars = {part: _cents(sum((one for _, one in sums), Decimal(0))) for part, sums in parts.items()}
    emit({"change": _cents(new_total - total), **dollars, "rest": _cents(new_total - total - sum(map(Decimal, dollars.values()))),
          "sums": {part: [f"{what} = {_cents(one)}" for what, one in sums] for part, sums in parts.items()},
          "note": "rest is what these lines leave out: discounts, credits, rebates, fees, and GST when the prices are without it"})


@energy_app.command("plans", epilog="Example: co energy plans meter.csv --postcode 2000 --retailer agl --retailer origin --network Ausgrid")
def plans(
    path: str = typer.Argument(..., help="Your meter file in NEM12 format"),
    postcode: str = typer.Option(..., help="Four digits, such as 2000"),
    retailer: List[str] = typer.Option(..., "--retailer", help="Short name in the regulator's data, such as agl, origin, energyaustralia, "
                                                               "red-energy, alinta or globird. Repeat it for several"),
    network: str = typer.Option("", help="The network on your bill, such as Ausgrid. Some postcodes have two, with different prices"),
    first: Optional[datetime] = typer.Option(None, "--from", formats=["%Y-%m-%d"], help="First day, such as 2026-06-01"),
    last: Optional[datetime] = typer.Option(None, "--to", formats=["%Y-%m-%d"], help="Last day, included"),
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=200, help="How many plans of each retailer to read, one request each"),
):
    """Say what the days in a meter file would have cost on other household plans, GST included, cheapest first, with every sum. The file is not sent anywhere. Read-only."""
    if len(postcode) != 4 or postcode[0] not in ZONES or not postcode.isdigit():
        raise ExperimentError(f"--postcode {postcode} is not in the data, which covers NSW, ACT, VIC, QLD, SA and TAS. Next: four digits, such as 2000")
    used, estimated = read_meter(path, first, last)
    days, local, rows, more = _days(used), ZoneInfo(f"Australia/{ZONES[postcode[0]]}"), [], 0
    for name in retailer:
        offers = _offers(name, postcode, network)
        rows, more = rows + [_row(name, plan, used, local) for plan in offers[:limit]], more + max(0, len(offers) - limit)
    if not rows:
        raise ExperimentError(f"None of them has a household plan for {postcode}. Next: another --retailer, or no --network")
    emit({"from": str(days[0]), "to": str(days[-1]), "days": len(days), "days_with_estimates": len(estimated),
          "kwh": {channel: float(sum(values.values())) for channel, values in used.items()}, "plans_not_read": more,
          "plans": sorted(rows, key=lambda one: Decimal(one.get("dollars", "Infinity"))),
          "note": "E channels are power used, B channels solar sold. What these past days would have cost, no promise for the next ones. Check not_in_the_sum before you compare."})
