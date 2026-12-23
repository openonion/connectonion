"""Read-only business records: Hostaway and Guesty short-term rentals (#1897, #1898), Xero accounts (#1899).

All three use client credentials the account owner creates in the provider's
own settings, so there is no browser sign-in. Tokens are cached (api.cached_token)
because Guesty allows only a few token requests a day. Nothing here writes to
the provider.
"""

from typing import Optional

import typer

from .api import cache_name, emit, group, key, request, segment, with_cached_token

hostaway_app = group(
    "hostaway",
    "Hostaway: listings and reservations from your short-term-rental account.",
    "save HOSTAWAY_ACCOUNT_ID and HOSTAWAY_API_KEY (Hostaway Settings > API) with co env set --secret",
    "reservations --from 2027-01-01",
)
guesty_app = group(
    "guesty",
    "Guesty: listings and reservations from your short-term-rental account.",
    "save GUESTY_CLIENT_ID and GUESTY_CLIENT_SECRET (Guesty Open API application) with co env set --secret",
    "reservations",
)
xero_app = group(
    "xero",
    "Xero: invoices, contacts and the profit and loss report.",
    "save XERO_CLIENT_ID and XERO_CLIENT_SECRET of a Xero custom connection with co env set --secret",
    "invoices --status AUTHORISED",
)

HOSTAWAY = "https://api.hostaway.com/v1"
GUESTY = "https://open-api.guesty.com/v1"
XERO = "https://api.xero.com/api.xro/2.0"


def _hostaway(path: str, **kwargs):
    account = key("HOSTAWAY_ACCOUNT_ID")
    fetch = lambda: request(f"{HOSTAWAY}/accessTokens", method="POST", form={  # noqa: E731
        "grant_type": "client_credentials", "client_id": account,
        "client_secret": key("HOSTAWAY_API_KEY"), "scope": "general"})
    return with_cached_token(cache_name("hostaway", account), fetch,
                             lambda token: request(f"{HOSTAWAY}/{path}", token=token, **kwargs), retry=True)


def _guesty(path: str, **kwargs):
    client = key("GUESTY_CLIENT_ID")
    fetch = lambda: request("https://open-api.guesty.com/oauth2/token", method="POST", form={  # noqa: E731
        "grant_type": "client_credentials", "scope": "open-api", "client_id": client,
        "client_secret": key("GUESTY_CLIENT_SECRET")})
    # No automatic second token on a 401: Guesty allows only a few token requests a day.
    return with_cached_token(cache_name("guesty", client), fetch,
                             lambda token: request(f"{GUESTY}/{path}", token=token, **kwargs), retry=False)


def _xero(path: str, **kwargs):
    import httpx

    client = key("XERO_CLIENT_ID")
    fetch = lambda: request(  # noqa: E731
        "https://identity.xero.com/connect/token", method="POST",
        form={"grant_type": "client_credentials",
              "scope": "accounting.invoices.read accounting.contacts.read accounting.reports.read"},
        auth=httpx.BasicAuth(client, key("XERO_CLIENT_SECRET")))
    return with_cached_token(cache_name("xero", client), fetch, lambda token: request(
        f"{XERO}/{path}", token=token, headers={"Accept": "application/json"}, **kwargs), retry=True)


@hostaway_app.command("listings", epilog="Example: co hostaway listings -n 50")
def hostaway_listings(
    limit: int = typer.Option(50, "--limit", "-n", min=1, max=500, help="Page size"),
    offset: int = typer.Option(0, min=0, help="Rows to skip, for the next page"),
):
    """Read your Hostaway listings. Read-only."""
    emit(_hostaway("listings", params={"limit": limit, "offset": offset}))


@hostaway_app.command("reservations", epilog="Example: co hostaway reservations --from 2027-01-01 --to 2027-01-31")
def hostaway_reservations(
    arrival_from: Optional[str] = typer.Option(None, "--from", help="Arrivals on or after this date, YYYY-MM-DD"),
    arrival_to: Optional[str] = typer.Option(None, "--to", help="Arrivals on or before this date, YYYY-MM-DD"),
    listing: Optional[str] = typer.Option(None, help="Only this listing ID"),
    limit: int = typer.Option(50, "--limit", "-n", min=1, max=500, help="Page size"),
    offset: int = typer.Option(0, min=0, help="Rows to skip, for the next page"),
):
    """Read reservations, optionally by arrival date and listing. Read-only."""
    emit(_hostaway("reservations", params={"arrivalStartDate": arrival_from, "arrivalEndDate": arrival_to,
                                           "listingId": listing, "limit": limit, "offset": offset}))


@hostaway_app.command("reservation", epilog="Example: co hostaway reservation <reservation-id>")
def hostaway_reservation(reservation: str = typer.Argument(..., help="Reservation ID from reservations")):
    """Read one reservation with guest and payment fields. Read-only."""
    emit(_hostaway(f"reservations/{segment(reservation)}"))


@guesty_app.command("listings", epilog="Example: co guesty listings -n 50")
def guesty_listings(
    limit: int = typer.Option(25, "--limit", "-n", min=1, max=100, help="Page size"),
    skip: int = typer.Option(0, min=0, help="Rows to skip, for the next page"),
):
    """Read your Guesty listings. Read-only."""
    emit(_guesty("listings", params={"limit": limit, "skip": skip}))


@guesty_app.command("reservations", epilog="Example: co guesty reservations -n 50  |  co guesty reservations --skip 50")
def guesty_reservations(
    limit: int = typer.Option(25, "--limit", "-n", min=1, max=100, help="Page size"),
    skip: int = typer.Option(0, min=0, help="Rows to skip, for the next page"),
):
    """Read reservations, newest first. Read-only."""
    emit(_guesty("reservations", params={"limit": limit, "skip": skip, "sort": "-createdAt"}))


@guesty_app.command("reservation", epilog="Example: co guesty reservation <reservation-id>")
def guesty_reservation(reservation: str = typer.Argument(..., help="Reservation ID from reservations")):
    """Read one reservation. Read-only."""
    emit(_guesty(f"reservations/{segment(reservation)}"))


@xero_app.command("invoices", epilog="Example: co xero invoices --status AUTHORISED --page 2")
def xero_invoices(
    status: Optional[str] = typer.Option(None, help="DRAFT, SUBMITTED, AUTHORISED, PAID or VOIDED"),
    page: int = typer.Option(1, min=1, help="Page number; Xero returns 100 per page"),
):
    """Read invoices, optionally by status. Read-only."""
    emit(_xero("Invoices", params={"Statuses": status, "page": page}))


@xero_app.command("contacts", epilog='Example: co xero contacts --search "Acme"')
def xero_contacts(
    search: Optional[str] = typer.Option(None, help="Name, email or account number text"),
    page: int = typer.Option(1, min=1, help="Page number; Xero returns 100 per page"),
):
    """Read contacts (customers and suppliers). Read-only."""
    emit(_xero("Contacts", params={"searchTerm": search, "page": page}))


@xero_app.command("pnl", epilog="Example: co xero pnl 2026-07-01 2026-12-31")
def xero_pnl(
    from_date: str = typer.Argument(..., help="Start date, YYYY-MM-DD"),
    to_date: str = typer.Argument(..., help="End date, YYYY-MM-DD"),
):
    """Read the profit and loss report for a date range. Read-only."""
    emit(_xero("Reports/ProfitAndLoss", params={"fromDate": from_date, "toDate": to_date}))
