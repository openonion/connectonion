"""Hire a person through RentAHuman for what an agent can't do (#4323).

REST API v2, https://rentahuman.ai/api-docs, with fields and limits from its own client, rentahuman-mcp 5.4.0.
"""

import hashlib
import json
import re
import uuid
from datetime import datetime, timezone
from typing import Optional

import httpx
import typer

from .api import ExperimentError, emit, group, key, mutation, request

RENTAHUMAN = "https://rentahuman.ai/api/v2"
CATEGORIES = [f"{kind}-gigs" for kind in "computer creative crew domestic event labor talent writing".split()]
PROOFS = ["text", "photo", "video", "link", "document"]
REASONS = ["not_enough_applicants", "applicants_not_fit", "task_no_longer_needed", "budget_timing_requirements_changed"]
ASKED_BY = "An AI agent posted this for the account's owner."  # Its terms forbid an agent to pass as a person.

rentahuman_app = group(
    "rentahuman",
    "RentAHuman: post a paid task for a person, choose who does it, and pay when it is done.",
    "make an API key at rentahuman.ai/account/api-keys and add money to the wallet there, then "
    "co env set RENTAHUMAN_API_KEY <key> --secret. An 18% service fee comes on top of the pay",
    "applicants BOUNTY_ID",
)
Yes = typer.Option(False, "--yes", help="Do it, instead of only showing what would happen")


def _need(right: bool, problem: str) -> None:
    if not right:
        raise ExperimentError(problem)


def _id(value: str) -> str:
    _need(re.fullmatch(r"[A-Za-z0-9_-]{1,200}", value), f"{value!r} is not an ID. Next: copy it from the last answer")
    return value


def _call(url: str, check: str = None, **kwargs) -> dict:
    """The service's JSON object. For a write, check says where to look before one with a lost answer is sent again."""
    lost = (f"No usable answer came back, so it may have gone through. Next: {check}, before you repeat it" if check
            else "No usable answer came back. Next: run the same command again")
    try:
        text = request(url, raw=True, **kwargs)
    except httpx.TransportError:
        raise ExperimentError(lost) from None
    try:
        answer = json.loads(text)
    except ValueError:
        answer = None
    _need(isinstance(answer, dict), lost)
    return answer


def _rent(path: str, method: str = "GET", body=None, once: str = None, check: str = None, params=None) -> dict:
    headers = {"X-API-Key": key("RENTAHUMAN_API_KEY"), **({"Idempotency-Key": once} if once else {})}
    return _call(f"{RENTAHUMAN}/{path}", check, method=method, body=body, headers=headers, params=params)


def _dollars(money) -> str:
    amount = money.get("amount") if isinstance(money, dict) else None
    _need(isinstance(amount, int), "RentAHuman gave no price, and nothing was changed. Next: co rentahuman --help")
    return f"{amount / 100:.2f} {str(money.get('currency')).upper()}"


def _task(title, what, done, pay, hours, category, proof, spots, city, country, state) -> dict:
    description = f"{what.strip()}\n\n{ASKED_BY}"
    proofs = proof.split(",")
    _need(5 <= len(title) <= 200, "TITLE needs 5 to 200 characters.")
    _need(len(what.strip()) >= 20 and len(description) <= 5000, "--what needs 20 to 4900 characters.")
    _need(10 <= len(done.strip()) <= 2000, "--done needs 10 to 2000 characters.")
    _need(1 <= pay <= 1_000_000, "--pay is in US dollars for one person, 1 or more.")
    _need(hours >= 0.1 and 1 <= spots <= 2000, "--hours must be 0.1 or more, and --spots 1 to 2000.")
    _need(category in CATEGORIES, f"--category must be one of: {', '.join(CATEGORIES)}.")
    _need(set(proofs) <= set(PROOFS), f"--proof takes, with commas between: {', '.join(PROOFS)}.")
    _need(bool(city) == bool(country), "Give --city and --country together, or neither for work done online.")
    body = {"title": title, "description": description, "category": category,
            "pay": {"type": "fixed", "amount": round(pay * 100), "estimatedHours": hours},
            "spots": {"total": spots}, "proof": {"criteria": done.strip(), "types": proofs}}
    if city:
        body["location"] = {"city": city, "country": country, **({"state": state} if state else {})}
    return body


@rentahuman_app.command("post", epilog='Example: co rentahuman post "Photograph a shop front" --what "Take three '
                        'daylight photos of the bakery on King Street." --done "Three sharp photos with the sign" '
                        '--pay 25 --hours 1 --category creative-gigs --city Sydney --country AU')
def post(title: str = typer.Argument(..., help="A short title, seen by everyone"),
         what: str = typer.Option(..., help="The task, place and time. Public: no private address or phone number"),
         done: str = typer.Option(..., help="What must be true for the work to count as done"),
         pay: float = typer.Option(..., help="US dollars for one person, before the fee"),
         hours: float = typer.Option(..., help="How long it takes one person"),
         category: str = typer.Option(..., help=", ".join(CATEGORIES)),
         proof: str = typer.Option("photo", help="Proof to send, with commas between: " + ", ".join(PROOFS)),
         spots: int = typer.Option(1, help="How many people"),
         city: Optional[str] = typer.Option(None, help="City for work in person; leave out for work online"),
         country: Optional[str] = typer.Option(None, help="Two-letter country code, with --city"),
         state: Optional[str] = typer.Option(None, help="State or province, with --city"),
         yes: bool = Yes):
    """Ask RentAHuman for the full cost of a task; Publishes it and Charges the wallet with --yes."""
    body = _task(title, what, done, pay, hours, category, proof, spots, city, country, state)
    # The same task on the same day is one task, so a repeat after a lost answer can't pay twice.
    day = datetime.now(timezone.utc).date().isoformat()
    once = "co-" + hashlib.sha256(f"{day}{json.dumps(body, sort_keys=True)}".encode()).hexdigest()[:40]
    if yes:
        return emit(_rent("bounties", "POST", body, once, check="run co rentahuman bounties"))
    cost = (_rent("bounties", "POST", {**body, "dryRun": True}, once).get("dryRun") or {}).get("cost") or {}
    each = cost.get("perSpot") or {}
    price = {"total": _dollars(cost.get("total")), "worker_gets": _dollars(each.get("pay")),
             "fee": _dollars(each.get("serviceFee")), "people": spots}
    mutation(False, "post a public task", body, target=price,
             note="Everyone can read this text. Posting is a binding offer to pay and takes the total from the wallet at "
                  "once; if the wallet is short it is saved as a draft with a link to pay. co rentahuman cancel ends "
                  "it and shows first what comes back. Posting the same words again today returns this same task.")


@rentahuman_app.command("bounties", epilog="Example: co rentahuman bounties")
def bounties(cursor: Optional[str] = typer.Option(None, help="nextCursor from the last answer")):
    """List the tasks you posted, newest first, with their IDs. Read-only."""
    emit(_rent("bounties", params={"cursor": cursor}))


@rentahuman_app.command("applicants", epilog="Example: co rentahuman applicants BOUNTY_ID")
def applicants(bounty: str = typer.Argument(..., help="Bounty ID, from post or bounties"),
               cursor: Optional[str] = typer.Option(None, help="nextCursor from the last answer")):
    """List who applied for a task, best match first, with reviews and paid jobs. Read-only."""
    emit(_rent(f"bounties/{_id(bounty)}/applications", params={"cursor": cursor}))


@rentahuman_app.command("accept", epilog="Example: co rentahuman accept APPLICATION_ID --yes")
def accept(application: str = typer.Argument(..., help="Application ID, from applicants"), yes: bool = Yes):
    """Show one applicant and the task's pay; Starts the hire with --yes. The answer has the hire and conversation IDs."""
    if yes:
        return emit(_rent(f"applications/{_id(application)}/accept", "POST", {}, check="run co rentahuman applicants"))
    mutation(False, "hire this person", _rent(f"applications/{_id(application)}"),
             note="A real person will plan their day around this. If no money is held for the spot yet, accepting takes "
                  "the pay and the fee from the wallet. Send the exact address afterwards with co rentahuman message.")


@rentahuman_app.command("message", epilog='Example: co rentahuman message CONVERSATION_ID "The side door opens at 9." --yes')
def message(conversation: str = typer.Argument(..., help="conversationId, from accept"),
            text: Optional[str] = typer.Argument(None, help="Text to send; leave out to read the conversation"),
            yes: bool = Yes):
    """Read a conversation with a worker; with a text, Sends it with --yes."""
    path = f"conversations/{_id(conversation)}/messages"
    if text is None:
        return emit(_rent(path))
    _need(text.strip() and len(text) <= 40000, "The text needs 1 to 40000 characters.")
    if mutation(yes, "message the worker", {"content": text},
                note="Never ask for an ID document, a password or a one-time code, and say you are an AI agent if asked."):
        emit(_rent(path, "POST", {"content": text}, check=f"run co rentahuman message {conversation}"))


@rentahuman_app.command("release", epilog="Example: co rentahuman release HIRE_ID")
def release(hire: str = typer.Argument(..., help="hireId, from accept"),
            submission: Optional[str] = typer.Option(None, help="Pay only for this submission, as the preview gives it"),
            yes: bool = Yes):
    """Show a hire with the work sent in; Charges the held pay and Sends it to the worker with --yes."""
    if yes:
        return emit(_rent(f"hires/{_id(hire)}/pay", "POST", {"submissionId": _id(submission)} if submission else {},
                          check=f"run co rentahuman release {hire} without --yes"))
    found = _rent(f"hires/{_id(hire)}")
    work = (found.get("submission") or {}).get("id")
    emit({"preview": "release the pay", "target": {"worker_gets": _dollars(found.get("pay")), "work_sent_in": bool(work)},
          "note": "Released pay can't be taken back. Look at every file in submission first.", "body": found,
          "next": f"co rentahuman release {hire} {f'--submission {work} ' if work else ''}--yes"})


@rentahuman_app.command("cancel", epilog="Example: co rentahuman cancel BOUNTY_ID --reason task_no_longer_needed")
def cancel(bounty: str = typer.Argument(..., help="Bounty ID, from post or bounties"),
           reason: str = typer.Option("task_no_longer_needed", help=", ".join(REASONS)),
           token: Optional[str] = typer.Option(None, help="Token from the preview; it lasts 5 minutes"), yes: bool = Yes):
    """Show what comes back when a task ends and what hired people keep; Stops the task with --token and --yes."""
    path = f"bounties/{_id(bounty)}/cancel"
    _need(reason in REASONS, f"--reason must be one of: {', '.join(REASONS)}.")
    _need(token or not yes, f"--yes needs the token of a preview. Next: co rentahuman cancel {bounty}")
    if yes:
        once = "co-" + hashlib.sha256(token.encode()).hexdigest()[:40]
        return emit(_rent(path, "POST", {"confirmationToken": token}, once, check="run co rentahuman bounties"))
    found = _rent(path, "POST", {"reason": reason, "preview": True}, f"co-{uuid.uuid4()}")
    quote = found.get("quote") or {}
    emit({"preview": "end the task", "target": {"comes_back": _dollars(quote.get("quotedTotal"))}, "body": found,
          "note": "It can't be reopened. People already hired keep the workerPay shown.",
          "next": f"co rentahuman cancel {bounty} --token {found.get('confirmationToken')} --yes"})
