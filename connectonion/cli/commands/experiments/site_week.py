"""One week of a website: Google Analytics views and Google Search clicks, page by page, beside the week before."""

import math
from datetime import date, timedelta
from urllib.parse import unquote, urlsplit

import typer

from .api import request, segment
from .google_reports import access

SEARCH = "https://searchconsole.googleapis.com/webmasters/v3/sites/{}/searchAnalytics/query"
ROWS = 25000  # the most Search Console returns at once
SMALL = 20  # visits in both weeks together; below this one reader more or less decides the answer


def monday(week: str, today: date) -> date:
    """The Monday of the last full week, or of the week that holds a given day."""
    try:
        day = today - timedelta(days=7) if week == "last" else date.fromisoformat(week)
    except ValueError:
        raise typer.BadParameter("--week is last, or any day of the week you mean as YYYY-MM-DD.") from None
    start = day - timedelta(days=day.weekday())
    if start + timedelta(days=7) > today:
        raise typer.BadParameter("That week is not over yet. Use --week last or an earlier day.")
    return start


def change(now: float, before: float) -> str:
    """up or down only when the difference is larger than two counts of this size differ by chance."""
    if now + before < SMALL:
        return "too little to say"
    if abs(now - before) <= 2 * math.sqrt(now + before):
        return "no clear change"
    return "up" if now > before else "down"


def address(host: str, path: str) -> str:
    """One spelling for a page that the two services write differently."""
    return host.lower().removeprefix("www.") + (unquote(path).rstrip("/") or "/")


def _span(start: date, days: int) -> dict:
    return {"startDate": start.isoformat(), "endDate": (start + timedelta(days=days - 1)).isoformat()}


def _views(ga4, number: str, start: date, pages: dict) -> list:
    """Add each page's views in both weeks; return what Google says is missing from the numbers."""
    body = {"dateRanges": [{**_span(start, 7), "name": "now"}, {**_span(start - timedelta(days=7), 7), "name": "before"}],
            "dimensions": [{"name": "hostName"}, {"name": "pagePath"}], "metrics": [{"name": "screenPageViews"}],
            "limit": 100000}
    answer = ga4(f"https://analyticsdata.googleapis.com/v1beta/properties/{number}:runReport", method="POST", body=body)
    rows, about = answer.get("rows", []), answer.get("metadata", {})
    for row in rows:
        host, path, when = (value["value"] for value in row["dimensionValues"])
        page = pages.setdefault(address(host, path), {})
        page[f"views_{when}"] = page.get(f"views_{when}", 0) + int(row["metricValues"][0]["value"])
    notes = [f"Analytics days run in {about.get('timeZone', 'the property time zone')}, search days in Pacific time."]
    if about.get("samplingMetadatas") or about.get("subjectToThresholding") or about.get("dataLossFromOtherRow"):
        notes.append("Google sampled or withheld part of the Analytics numbers for this report.")
    if answer.get("rowCount", 0) > len(rows):
        notes.append(f"Analytics has {answer['rowCount']} rows and {len(rows)} were read.")
    return notes


def _final_days(ask, start: date) -> int:
    """How many days of the week, counted from Monday, Google has finished counting."""
    about = ask({**_span(start, 7), "dimensions": ["date"], "dataState": "all"}).get("metadata", {})
    # The reference page and the published schema spell this field differently.
    first_open = about.get("first_incomplete_date") or about.get("firstIncompleteDate")
    return max(0, min(7, (date.fromisoformat(first_open) - start).days)) if first_open else 7


def _clicks(ask, start: date, days: int, when: str, pages: dict) -> bool:
    """Add each page's clicks and impressions; return whether Google had more pages than it sent."""
    rows = ask({**_span(start, days), "dimensions": ["page"], "rowLimit": ROWS}).get("rows", [])
    for row in rows:
        link = urlsplit(row["keys"][0])
        page = pages.setdefault(address(link.hostname or "", link.path), {})
        for name in ("clicks", "impressions"):
            page[f"{name}_{when}"] = page.get(f"{name}_{when}", 0) + round(row[name])
    return len(rows) == ROWS


def _line(name: str, page: dict, kinds: list) -> dict:
    counts = {f"{kind}_{when}": page.get(f"{kind}_{when}", 0) for kind in kinds for when in ("now", "before")}
    return {"page": name, **counts,
            **{f"{kind}_change": change(counts[f"{kind}_now"], counts[f"{kind}_before"]) for kind in kinds}}


def _size(line: dict) -> tuple:
    clear = line["views_change"] in ("up", "down")
    return clear, abs(line["views_now"] - line["views_before"]) if clear else line["views_now"], line.get("clicks_now", 0)


def site_week(ga4, number: str, site: str, week: str, limit: int) -> dict:
    start, before, pages = monday(week, date.today()), timedelta(days=7), {}
    token, project = access("webmasters.readonly")
    bill = {"x-goog-user-project": project} if project else {}
    ask = lambda body: request(SEARCH.format(segment(site)), token=token, headers=bill, method="POST", body=body)  # noqa: E731
    days = _final_days(ask, start)
    notes = _views(ga4, number, start, pages)
    if days and any([_clicks(ask, start, days, "now", pages), _clicks(ask, start - before, days, "before", pages)]):
        notes.append(f"Search has more than {ROWS} pages; the ones with the fewest clicks were not read.")
    if days < 7:
        notes.append(f"Google has finished counting {days} of the 7 search days. Clicks and impressions cover "
                     f"the first {days} days of both weeks." if days else "Google has no finished search day for this week yet.")
    kinds = ["views", "clicks", "impressions"] if days else ["views"]
    lines = sorted((_line(name, page, kinds) for name, page in pages.items()), key=_size, reverse=True)
    total = {key: sum(line[key] for line in lines) for key in ("views_now", "views_before", "clicks_now", "clicks_before")
             if days or key.startswith("views")}
    return {"week": _span(start, 7), "week_before": _span(start - before, 7),
            "search_dates": _span(start, days) if days else None,
            "total": {**total, "views_change": change(total["views_now"], total["views_before"])},
            "pages": lines[:limit], "pages_shown": min(limit, len(lines)), "pages_found": len(lines), "cannot_know": notes}
