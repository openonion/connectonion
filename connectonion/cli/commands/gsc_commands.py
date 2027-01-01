"""Google Search Console operations with separate Application Default Credentials."""
import json
from typing import Annotated
from datetime import date
from urllib.parse import urlsplit

import typer


Site = Annotated[str, typer.Argument(help="Property from co gsc sites, including the URL prefix or sc-domain: name.")]


def _url(value: str) -> str:
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None:
        raise typer.BadParameter("Use an absolute HTTP or HTTPS URL without credentials.")
    return value


def _property(site: str) -> str:
    if site.startswith("sc-domain:"):
        domain = site.removeprefix("sc-domain:")
        if not domain or any(c in domain for c in "/?#@: "):
            raise typer.BadParameter("Use sc-domain:example.com or a URL prefix from co gsc sites.")
        return site
    return _url(site)


def _run(operation, *, write: bool = False) -> None:
    import google.auth
    from google.auth.exceptions import GoogleAuthError
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
    from httplib2 import HttpLib2Error

    from .experiments.google_reports import saved_login

    scope = "webmasters" if write else "webmasters.readonly"
    try:
        # The co ga4 login is read-only, so a submission always uses Application Default Credentials.
        credentials = (None if write else saved_login()) or google.auth.default(
            scopes=[f"https://www.googleapis.com/auth/{scope}"])[0]
        service = build("searchconsole", "v1", credentials=credentials, static_discovery=True)
        result = operation(service).execute()
    except HttpError as exc:
        typer.echo(f"Search Console HTTP {exc.resp.status}. Check API enablement, property access "
                   f"and {scope} permission. See co gsc --help.", err=True)
        raise typer.Exit(1) from None
    except GoogleAuthError:
        typer.echo(f"Configure Google Application Default Credentials with {scope}. "
                   "See co gsc --help, or sign in read-only: co ga4 login --help.", err=True)
        raise typer.Exit(1) from None
    except (OSError, HttpLib2Error):
        typer.echo("Search Console connection failed. Check your network.", err=True)
        raise typer.Exit(1) from None
    typer.echo(json.dumps(result if result is not None else {}, ensure_ascii=False, indent=2))


def sites() -> None:
    """Read-only. List properties and permission levels for the active Google identity."""
    _run(lambda api: api.sites().list())


def performance(
    site: Site,
    start: str = typer.Option(..., "--start", help="First day, YYYY-MM-DD, Pacific time."),
    end: str = typer.Option(..., "--end", help="Last day inclusive, YYYY-MM-DD, Pacific time."),
    by: str = typer.Option("query", "--by", help="Comma-separated query,page,date,country,device."),
    limit: int = typer.Option(25, "--limit", min=1, max=25000),
    offset: int = typer.Option(0, "--offset", min=0),
) -> None:
    """Read-only. Report clicks, impressions, CTR and average position for web search."""
    _property(site)
    try:
        first, last = date.fromisoformat(start), date.fromisoformat(end)
    except ValueError:
        raise typer.BadParameter("Use real calendar dates in YYYY-MM-DD format.") from None
    if first > last:
        raise typer.BadParameter("--start must be on or before --end.")
    dimensions = [key.strip() for key in by.split(",")]
    allowed = {"query", "page", "date", "country", "device"}
    if set(dimensions) - allowed or len(set(dimensions)) != len(dimensions):
        raise typer.BadParameter("Use each of query,page,date,country,device at most once.")
    body = {"startDate": first.isoformat(), "endDate": last.isoformat(),
            "dimensions": dimensions, "rowLimit": limit, "startRow": offset}
    _run(lambda api: api.searchanalytics().query(siteUrl=site, body=body))


def inspect_url(site: Site, url: Annotated[str, typer.Argument(help="Absolute URL to inspect.")]) -> None:
    """Read-only. Read Google's indexed version of one URL. This does not request indexing."""
    body = {"siteUrl": _property(site), "inspectionUrl": _url(url)}
    _run(lambda api: api.urlInspection().index().inspect(body=body))


def sitemaps(site: Site) -> None:
    """Read-only. List submitted sitemaps, warnings and errors."""
    _property(site)
    _run(lambda api: api.sitemaps().list(siteUrl=site))


def submit(
    site: Site,
    sitemap: Annotated[str, typer.Argument(help="Absolute URL of the sitemap to submit.")],
    yes: bool = typer.Option(False, "--yes", help="Confirm submission."),
) -> None:
    """Writes a sitemap submission to Google with explicit confirmation."""
    _property(site)
    _url(sitemap)
    if not yes:
        raise typer.BadParameter("Check the property and sitemap, then add --yes to submit.")
    _run(lambda api: api.sitemaps().submit(siteUrl=site, feedpath=sitemap), write=True)


def register(group: typer.Typer) -> None:
    group.command("sites", epilog="Example: co gsc sites")(sites)
    group.command("performance", epilog="Example: co gsc performance sc-domain:example.com --start 2026-01-01 --end 2026-01-31")(performance)
    group.command("inspect", epilog="Example: co gsc inspect sc-domain:example.com https://example.com/guide")(inspect_url)
    group.command("sitemaps", epilog="Example: co gsc sitemaps sc-domain:example.com")(sitemaps)
    group.command("submit", epilog="Example: co gsc submit sc-domain:example.com https://example.com/sitemap.xml --yes")(submit)
