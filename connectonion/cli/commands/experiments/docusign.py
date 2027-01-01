"""DocuSign (#4293): make a draft from a template, send it, and see who has not signed yet.

Uses DocuSign's eSignature REST API v2.1 with a JWT grant: the user's own integration key signs in as the user.
Nothing here signs, or opens a signing page: a signature is the person's own act.
"""

import json
import re
import time
from pathlib import Path
from typing import NamedTuple, Optional
from urllib.parse import quote, urlparse

import typer

from .api import ExperimentError, cache_name, emit, group, key, mutation, request, with_cached_token

docusign_app = group(
    "docusign",
    "DocuSign: prepare a contract from a template, send it, and see who has not signed.",
    "in DocuSign, under Apps and Keys, create an integration key with an RSA key pair and the redirect address "
    "https://www.docusign.com, save the private key as a file, then set DOCUSIGN_INTEGRATION_KEY, DOCUSIGN_USER_ID "
    "(the User ID on the same page) and DOCUSIGN_PRIVATE_KEY_FILE (the path) with co env set. A free developer "
    "account works with --demo; a key works without --demo only after DocuSign's go-live step",
    "templates --demo",
    writes="Never signs. prepare Creates a draft and contacts nobody; send contacts people only with --yes.",
)

ID = re.compile(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
PERSON = re.compile(r"(?:(?P<role>[^=<>]+)=)?\s*(?P<name>[^<>=]*?)\s*<?(?P<email>[^\s<>=]+@[^\s<>=]+\.[^\s<>=]+)>?\s*")
# DocuSign's words for a recipient, in plain ones. Any other word is printed as it is.
STATUS = {
    "created": "not asked yet", "sent": "asked, has not opened it", "delivered": "opened it, has not finished",
    "signed": "signed", "completed": "done", "declined": "refused",
    "autoresponded": "the email came back: check the address",
}
Demo = typer.Option(False, "--demo", help="Use DocuSign's free test server; drafts there are not on the real one")


class Account(NamedTuple):
    name: str
    url: str
    token: str


def _sign_in(host: str) -> dict:
    """DocuSign's JWT grant: a claim signed with the user's own private key, exchanged for a one-hour token."""
    from google.auth import crypt, jwt

    client = key("DOCUSIGN_INTEGRATION_KEY")
    path = Path(key("DOCUSIGN_PRIVATE_KEY_FILE")).expanduser()
    try:
        signer = crypt.RSASigner.from_string(path.read_bytes())
    except (OSError, ValueError):
        raise ExperimentError(f"{path} is not a readable RSA private key (PEM). Next: co env set "
                              "DOCUSIGN_PRIVATE_KEY_FILE <path>") from None
    now = int(time.time())
    claim = {"iss": client, "sub": key("DOCUSIGN_USER_ID"), "aud": host, "iat": now, "exp": now + 3600,
             "scope": "signature impersonation"}
    form = {"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": jwt.encode(signer, claim).decode()}
    try:
        return request(f"https://{host}/oauth/token", method="POST", form=form)
    except ExperimentError as error:
        if error.status not in (400, 401):
            raise
        if "consent_required" not in str(error):
            raise ExperimentError("DocuSign refused the sign-in. Check the integration key, the user ID and the private "
                                  "key, and that all three belong to this server: a key made in a developer account "
                                  "needs --demo. Next: co docusign --help", status=error.status) from None
        link = (f"https://{host}/oauth/auth?response_type=code&scope=signature%20impersonation&client_id={quote(client)}"
                "&redirect_uri=https%3A%2F%2Fwww.docusign.com")
        raise ExperimentError("DocuSign needs the user's consent once. Next: give the user this link, then repeat the "
                              f"command: {link}") from None


def _ask(url: str, token: str, **kwargs) -> dict:
    try:
        answer = request(url, token=token, timeout=120, **kwargs)
    except json.JSONDecodeError:
        answer = None
    if not isinstance(answer, dict):
        raise ExperimentError("DocuSign answered with something other than JSON. A contract you were sending may have "
                              "gone out. Next: co docusign status <envelope-id>")
    return answer


def _connect(demo: bool) -> Account:
    host = "account-d.docusign.com" if demo else "account.docusign.com"
    who = cache_name("docusign", f"{host} {key('DOCUSIGN_INTEGRATION_KEY')} {key('DOCUSIGN_USER_ID')}")

    def account(token: str) -> Account:
        found = _ask(f"https://{host}/oauth/userinfo", token).get("accounts") or []
        mine = next((one for one in found if one.get("is_default")), None)
        if not mine:
            raise ExperimentError("DocuSign names no default account for this user. Next: set one in DocuSign's profile")
        base = urlparse(mine["base_uri"])
        if base.scheme != "https" or not (base.hostname or "").endswith(".docusign.net"):
            raise ExperimentError("DocuSign gave an account address outside docusign.net, so no token was sent there. "
                                  "Next: co docusign --help")
        return Account(mine["account_name"], f"https://{base.hostname}/restapi/v2.1/accounts/{mine['account_id']}/", token)

    return with_cached_token(who, lambda: _sign_in(host), account, retry=True)


def _id(value: str, what: str, find: str) -> str:
    if not ID.fullmatch(value):
        raise ExperimentError(f"{value} is not a DocuSign {what} ID. Next: {find}")
    return value


def _people(recipients: Optional[dict]) -> list:
    """Signers, copies and the other kinds as one list, in the order DocuSign asks them."""
    kinds = {kind: people for kind, people in (recipients or {}).items() if isinstance(people, list)}
    found = [{"order": int(one.get("routingOrder") or 1), "role": one.get("roleName") or None,
              "name": one.get("name") or None, "email": one.get("email") or None, "kind": kind,
              "status": one.get("status")}
             for kind, people in kinds.items() if kind != "errorDetails" for one in people]
    return sorted(found, key=lambda one: one["order"])


def _fill(people: list, to: list) -> list:
    """The template's roles with the people named by --to. A role left empty stops here."""
    empty = [one["role"] for one in people if not one["email"]]
    filled = {}
    for text in to:
        match = PERSON.fullmatch(text)
        if not match or not match["name"]:
            raise ExperimentError(f"--to {text}: the name is printed under the signature, so give both. "
                                  "Next: --to \"Sam Lee <sam@example.com>\"")
        role = (match["role"] or "").strip() or (empty[0] if len(empty) == 1 else None)
        if role not in [one["role"] for one in people] or role in filled:
            raise ExperimentError(f"--to {text}: say which role, once each. Roles here: "
                                  f"{', '.join(str(one['role']) for one in people)}. "
                                  "Next: --to \"ROLE=Sam Lee <sam@example.com>\"")
        filled[role] = {"roleName": role, "name": match["name"], "email": match["email"]}
    missing = [str(role) for role in empty if role not in filled]
    if missing:
        raise ExperimentError(f"Nobody is named for: {', '.join(missing)}. Next: --to \"ROLE=Name <email>\" for each")
    return list(filled.values())


@docusign_app.command("templates", epilog="Example: co docusign templates --search lease")
def templates(
    search: Optional[str] = typer.Option(None, help="Words in the template's name"),
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=100, help="Most templates to show"),
    demo: bool = Demo,
):
    """List contract templates, with the roles that prepare has to fill. Read-only."""
    account = _connect(demo)
    answer = _ask(account.url + "templates", account.token,
                  params={"count": limit, "search_text": search, "include": "recipients"})
    found = [{"id": one["templateId"], "name": one.get("name"),
              "roles": [{name: person[name] for name in ("order", "role", "name", "email")}
                        for person in _people(one.get("recipients"))]}
             for one in answer.get("envelopeTemplates") or []]
    emit({"account": account.name, "templates": found, "found_in_all": int(answer.get("totalSetSize") or len(found))})


@docusign_app.command("prepare", epilog="Example: co docusign prepare 5f6b... --to \"Sam Lee <sam@example.com>\"")
def prepare(
    template: str = typer.Argument(..., help="Template ID from templates"),
    to: list[str] = typer.Option([], "--to", help="\"Name <email>\", or \"ROLE=Name <email>\" when the template has "
                                                  "several roles; repeat for each person"),
    subject: Optional[str] = typer.Option(None, help="Subject of the email; the template's own when left out"),
    demo: bool = Demo,
):
    """Creates a draft from a template. Nothing is sent and nobody is contacted."""
    _id(template, "template", "co docusign templates")
    account = _connect(demo)
    found = _ask(f"{account.url}templates/{template}", account.token, params={"include": "recipients"})
    roles = _fill(_people(found.get("recipients")), to)
    body = {"templateId": template, "templateRoles": roles, "status": "created"}
    draft = _ask(account.url + "envelopes", account.token, method="POST",
                 body={**body, **({"emailSubject": subject} if subject else {})})
    emit({"draft": draft["envelopeId"], "account": account.name, "template": found.get("name"), "to": roles,
          "next": f"co docusign send {draft['envelopeId']}{' --demo' if demo else ''}"})


def _envelope(account: Account, envelope: str) -> dict:
    _id(envelope, "envelope", "co docusign prepare prints it")
    found = _ask(f"{account.url}envelopes/{envelope}", account.token, params={"include": "recipients,documents"})
    return {"subject": found.get("emailSubject"), "status": found.get("status"),
            "documents": [one.get("name") for one in found.get("envelopeDocuments") or [] if one.get("type") != "summary"],
            "people": _people(found.get("recipients")), "sent": found.get("sentDateTime"),
            "completed": found.get("completedDateTime"), "expires": found.get("expireDateTime")}


@docusign_app.command("send", epilog="Example: co docusign send 93be... --yes")
def send(
    envelope: str = typer.Argument(..., help="Draft ID from prepare"),
    yes: bool = typer.Option(False, help="Send it; otherwise show the documents and who gets them, in order"),
    demo: bool = Demo,
):
    """Sends a draft to be signed. Without --yes it only shows the documents, the people and the order."""
    account = _connect(demo)
    draft = _envelope(account, envelope)
    follow = f"co docusign status {envelope}{' --demo' if demo else ''}"
    if draft["status"] != "created":
        raise ExperimentError(f"This is not a draft any more: its status is {draft['status']}. Next: {follow}")
    if not draft["people"]:
        raise ExperimentError("This draft has no recipients. Next: co docusign prepare <template-id> --to \"Name <email>\"")
    people = [{name: one[name] for name in ("order", "name", "email", "kind")} for one in draft["people"]]
    now = [one["email"] for one in people if one["order"] == people[0]["order"]]
    note = (f"DocuSign emails {', '.join(map(str, now))} right away, and the others when their turn comes. What they sign "
            "can bind the user. To stop it, void it on DocuSign's site before the last person has signed.")
    target = {"account": account.name, "server": "demo" if demo else "real", "envelope": envelope,
              "subject": draft["subject"], "documents": draft["documents"], "people": people}
    if mutation(yes, "Send this contract to be signed", {"status": "sent"}, target, note):
        _ask(f"{account.url}envelopes/{envelope}", account.token, method="PUT", body={"status": "sent"})
        emit({"sent": envelope, "emailed_now": now, "next": follow})


@docusign_app.command("status", epilog="Example: co docusign status 93be...")
def status(envelope: str = typer.Argument(..., help="Envelope ID from prepare or send"), demo: bool = Demo):
    """Show who has signed, who has not, and whose turn it is. Read-only."""
    found = _envelope(_connect(demo), envelope)
    people = [{**one, "status": STATUS.get(one["status"], one["status"])} for one in found.pop("people")]
    waiting = [one["name"] for one in people if one["status"] in (STATUS["sent"], STATUS["delivered"])]
    emit({**found, "people": people, "waiting_for": waiting})
