"""Books borrowed from a library that runs Koha (#4394): what is due, and renewing it if nobody is waiting."""

import xml.etree.ElementTree as ElementTree
from datetime import date, datetime
from typing import List, Optional

import httpx
import typer

from .api import ExperimentError, emit, group, key, mutation, own_server, request

library_app = group(
    "library",
    "Library books: what you borrowed, when it is due, and renewing it.",
    "your library must run Koha and allow this computer: ask it to turn on ILS-DI and to add this computer's internet "
    "address to ILS-DI:AuthorizedIPs. Then co env set KOHA_URL https://library.example and co env set KOHA_CARD "
    "<card number> --secret. Titles you borrowed reach whoever reads the output, a model included. For any other "
    "library, read its emails with co gmail search",
    "list --due-within 3",
    writes="Read-only, except renew --yes, which Changes the due date.",
)

DUE_WITHIN = typer.Option(None, min=0, max=365, help="Only books due in this many days or fewer, overdue ones included")
# Koha's codes for a refused renewal, in words a reader knows.
REASONS = {
    "on_reserve": "someone else is waiting for it",
    "booked": "someone else booked it",
    "too_many": "it was renewed as often as the library allows",
    "too_unseen": "the library wants to see the book before it renews it again",
    "too_soon": "it is too early; the library renews only close to the due date",
    "auto_too_soon": "the library renews it by itself, later",
    "auto_too_late": "it is too late for the library's automatic renewal",
    "too_much_owing": "too much is owed to the library",
    "auto_too_much_owing": "too much is owed to the library",
    "item_denied_renewal": "the library does not renew this kind of item",
    "overdue": "it is overdue",
    "restriction": "the library card is blocked",
    "recalled": "the library asked for it back",
}


def _koha(service: str, **params):
    """One ILS-DI question. Koha answers its own refusals with HTTP 200 and a code inside."""
    try:
        text = request(own_server("KOHA_URL") + "/cgi-bin/koha/ilsdi.pl", params={"service": service, **params}, raw=True)
        answer = ElementTree.fromstring(text)
    except httpx.HTTPError as error:
        raise ExperimentError(f"The library's server did not answer ({type(error).__name__}). Next: co library list, "
                              "which also shows whether a renewal went through") from None
    except ElementTree.ParseError:
        raise ExperimentError("KOHA_URL answered, but not as a Koha library. Next: co env set KOHA_URL with the address of "
                              "the library's catalogue") from None
    code, said = answer.findtext("code"), answer.findtext("message")
    if code == "NotAllowed":
        raise ExperimentError(f"The library's Koha says: {said} Next: ask the library to turn on ILS-DI and to add this "
                              "computer's address to ILS-DI:AuthorizedIPs")
    if "PatronNotFound" in (code, said):
        raise ExperimentError("The library knows no card with this number. Next: co env set KOHA_CARD <card number> --secret")
    if code:
        raise ExperimentError(f"The library's Koha refused {service}: {code}. {said or ''} Next: co library --help")
    return answer


def _member() -> str:
    return _koha("LookupPatron", id=key("KOHA_CARD"), id_type="cardnumber").findtext("id")


def _title(entry) -> str:
    return (entry.findtext("title") or "").rstrip(" /:;")


def _loan(entry) -> dict:
    due = datetime.fromisoformat(entry.findtext("date_due"))
    waiting = entry.findtext("holds_on_record")
    return {"item": entry.findtext("itemnumber"), "title": _title(entry), "author": entry.findtext("author"),
            "due": due.strftime("%Y-%m-%d %H:%M"), "days_left": (due.date() - date.today()).days,
            "renewed_times": int(entry.findtext("renewals_count") or entry.findtext("renewals") or 0),
            "people_waiting": None if waiting is None else int(waiting)}


def _holder(member) -> str:
    """Whose card this is, such as "Tanya D.". Koha asks for no PIN here, so a mistyped card number is somebody else's."""
    return f"{member.findtext('firstname') or ''} {(member.findtext('surname') or '')[:1]}.".strip()


def _loans(member: str) -> tuple:
    answer = _koha("GetPatronInfo", patron_id=member, show_contact=0, show_loans=1)
    return _holder(answer), sorted(map(_loan, answer.iterfind("loans/loan")), key=lambda loan: loan["due"])


@library_app.command("list", epilog="Example: co library list --due-within 3")
def list_loans(due_within: Optional[int] = DUE_WITHIN):
    """List the books you have borrowed, the one due first on top, and how many people wait for each. Read-only."""
    holder, loans = _loans(_member())
    shown = [loan for loan in loans if due_within is None or loan["days_left"] <= due_within]
    emit({"card_holder": holder, "loans": shown, "not_shown": len(loans) - len(shown)})


@library_app.command("holds", epilog="Example: co library holds")
def holds():
    """List the books you asked the library to keep for you, and which are ready to collect. Read-only."""
    answer = _koha("GetPatronInfo", patron_id=_member(), show_contact=0, show_holds=1)
    emit({"card_holder": _holder(answer), "holds": [{
        "title": _title(hold), "ready": hold.findtext("found") == "W", "collect_at": hold.findtext("branchname"),
        "collect_before": hold.findtext("expirationdate"), "place_in_line": int(hold.findtext("priority") or 0) or None,
    } for hold in answer.iterfind("holds/hold")]})


def _renew(member: str, loans: list) -> tuple:
    """Koha's answer to a renewal gives the old due date, so the new one is read from the list afterwards."""
    refused = {}
    for loan in loans:
        answer = _koha("RenewLoan", patron_id=member, item_id=loan["item"])
        if answer.findtext("success") != "1":
            code = answer.findtext("error") or "the library gave no reason"
            refused[loan["item"]] = REASONS.get(code, code)
    now = {loan["item"]: loan for loan in _loans(member)[1]}
    renewed = [{"title": loan["title"], "was_due": loan["due"], "due": now[loan["item"]]["due"]}
               for loan in loans if loan["item"] not in refused]
    return renewed, [{"title": loan["title"], "due": loan["due"], "why": refused[loan["item"]]}
                     for loan in loans if loan["item"] in refused]


@library_app.command("renew", epilog="Example: co library renew --due-within 3 --yes")
def renew(
    items: Optional[List[str]] = typer.Argument(None, help="The item numbers from co library list"),
    due_within: Optional[int] = DUE_WITHIN,
    yes: bool = typer.Option(False, "--yes", help="Renew them; without it, only show what would happen"),
):
    """Ask the library to renew books, and say which it refused and why. Changes the due dates with --yes."""
    if bool(items) == (due_within is not None):
        raise ExperimentError("Say which books: item numbers, or --due-within. Next: co library renew --due-within 3")
    member = _member()
    holder, loans = _loans(member)
    unknown = sorted(set(items or []) - {loan["item"] for loan in loans})
    if unknown:
        raise ExperimentError(f"You have not borrowed item {', '.join(unknown)}. Next: co library list")
    chosen = [loan for loan in loans if (loan["item"] in items if items else loan["days_left"] <= due_within)]
    if not chosen:
        emit({"renewed": [], "refused": [], "note": f"Nothing is due within {due_within} days."})
        return
    if not yes:
        for loan in chosen:
            services = _koha("GetServices", patron_id=member, item_id=loan["item"]).iterfind("AvailableFor")
            loan["library_allows"] = "loan renewal" in [service.text for service in services]
    note = ("Each renewal uses up one of the few the library allows and cannot be taken back. Some libraries charge for it. "
            "If card_holder is not your user, KOHA_CARD is wrong.")
    if mutation(yes, "renew library books", chosen, target={"card_holder": holder}, note=note):
        renewed, refused = _renew(member, chosen)
        emit({"renewed": renewed, "refused": refused})
