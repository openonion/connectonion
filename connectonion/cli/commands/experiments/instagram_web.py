"""Instagram's own website requests, made from the signed-in page in co browser.

LLM-Note:
  Dependencies: imports from [json, secrets, shlex, shutil, tempfile, time, pathlib, .api.ExperimentError | lazy: cli/browser_agent/client._request] | imported by [experiments/instagram.py] | tested by [tests/unit/test_instagram.py, tests/unit/test_instagram_page_script.py]
  Data flow: ask() → write REQUEST_JS with its arguments into a 0600 file → co browser runs it in this command's own tab → the page reads its own tokens and calls instagram.com with fetch → {status, path, text} → parse() → data, or an ExperimentError that says what to do
  State/Effects: opens one tab named `instagram` in the free system-Chrome engine | no cookie, token or password is read by Python, printed or saved
  Errors: a sign-in page, a human check, a rate limit and a retired operation each have their own sentence | nothing is retried, so a write can never be sent twice

Why the browser and not plain HTTP: the website's message operations answer a
signed-in browser. Projects that call them from their own HTTP client imitate
Chrome's network fingerprint to be let in. This adds no disguise of its own: it
uses co browser as it is, where the person signed in, and when Instagram stops
it, it stops.

The operation names, ids and field names are Instagram's own, learned by
reading instaloader and termsg (both MIT) and mautrix-meta (AGPL, read for the
protocol only). No code from any of them is used.
"""

import json
import secrets
import shlex
import shutil
import tempfile
import time
from pathlib import Path

from .api import ISSUES, ExperimentError

HOME = "https://www.instagram.com/"
INBOX = HOME + "direct/inbox/"
TAB = "instagram"
ENGINE = "system"  # free, local Chrome; never the billed engine

# Each id names one stored query of the website. Instagram retires them when it
# ships a new website, and then the matching command says so.
OPERATIONS = {
    "PolarisDirectInboxQuery": "27262915580045003",
    "IGDThreadDetailQuery": "37117700834487428",
    "IGDMessageListOffMsysQuery": "27502152406082940",
    "IGDirectTextSendMutation": "26911679871773184",
    "PolarisProfilePageContentQuery": "27937681195819736",
    "PolarisProfilePostsTabContentQuery_connection": "29104886249145907",
}
PAGE = 20  # messages the website asks for at a time

# Runs inside https://www.instagram.com. The tokens it reads stay in the page.
REQUEST_JS = r"""async (args) => {
  if (location.origin !== "https://www.instagram.com") return { stopped: "elsewhere" };
  const cookie = (name) => (document.cookie.match(new RegExp("(?:^|; )" + name + "=([^;]*)")) || [])[1] || "";
  const viewer = cookie("ds_user_id");
  const at = { viewer, path: location.pathname };
  if (!viewer || args.path === null || args.owner_steps.some((step) => at.path.startsWith(step))) return at;
  const headers = { "X-CSRFToken": cookie("csrftoken"), "X-IG-App-ID": "936619743392459" };
  let url = args.path, options = { headers };
  if (args.operation) {
    const token = (html, name, key) =>
      (html.match(new RegExp('"' + name + '",\\s*\\[\\],\\s*\\{[^{}]*"' + key + '":\\s*"([^"]+)"')) || [])[1];
    const read = (html) => ({
      dtsg: token(html, "DTSGInitData", "token") || token(html, "DTSGInitialData", "token"),
      lsd: token(html, "LSD", "token"),
      actor: (html.match(/"IG_USER_EIMU":\s*"?(\d+)/) || [])[1],
      device: token(html, "IGDMqttWebDeviceID", "clientID") || token(html, "MqttWebDeviceID", "clientID"),
    });
    const complete = (found) => found.dtsg && found.lsd && (!args.device || found.device);
    let found = read([...document.scripts].map((script) => script.textContent).join("\n"));
    if (!complete(found)) {
      const page = await fetch(args.page);
      const path = new URL(page.url).pathname;
      if (page.redirected && path !== args.page) return { viewer, path };
      found = read(await page.text());
    }
    if (!complete(found)) return { ...at, stopped: "no_tokens" };
    const variables = { ...args.variables };
    if (args.device) variables[args.device] = found.device;
    url = "/api/graphql";
    options = {
      method: "POST",
      headers: { ...headers, "X-FB-LSD": found.lsd, "X-FB-Friendly-Name": args.operation },
      body: new URLSearchParams({
        ...(found.actor ? { av: found.actor } : {}),
        fb_dtsg: found.dtsg,
        lsd: found.lsd,
        fb_api_caller_class: "RelayModern",
        fb_api_req_friendly_name: args.operation,
        variables: JSON.stringify(variables),
        server_timestamps: "true",
        doc_id: args.id,
      }),
    };
  }
  const answer = await fetch(url, options);
  return { viewer, status: answer.status, path: new URL(answer.url).pathname, text: await answer.text() };
}"""

SIGNED_OUT = "The browser is not signed in to Instagram. Next: co instagram login"
HUMAN_CHECK = ("Instagram wants this account's owner to confirm something in the browser. Only you can do that, so "
               "nothing more was sent. Do it in the browser window, then run: co instagram check")
LIMITED = ("Instagram is limiting this account, and nothing was retried. Leave the account alone for a few hours: more "
           "requests now make a ban more likely.")
OWNER_STEPS = ("/challenge", "/checkpoint", "/auth_platform", "/accounts/suspended", "/accounts/disabled",
               "/accounts/scraping_warning", "/accounts/update_risky", "/consent", "/privacy/consent", "/terms/unblock")


# -- the browser -------------------------------------------------------------

def _browser(line: str, tab: str = TAB) -> tuple:
    """(exit code, payload) from the co browser daemon. Replaced in tests."""
    from ...browser_agent.client import _request

    return _request(line, tab=tab, engine_mode=ENGINE)


def _must(line: str, tab: str = TAB) -> str:
    code, payload = _browser(line, tab=tab)
    if code != 0:
        raise ExperimentError(f"co browser: {str(payload)[:400]}")
    return str(payload)


def open_page(url: str = HOME) -> None:
    """Open Instagram in this command's own tab; the shared main tab is never driven."""
    _must("open_browser", tab=None)
    _must(f'tab open {TAB} --who co-instagram --for "co instagram"', tab=None)
    _must(f"go_to {shlex.quote(url)}")


def _on_instagram() -> bool:
    code, payload = _browser("get_current_url")
    return code == 0 and str(payload).strip().startswith(HOME)


def _run(args: dict) -> dict:
    """REQUEST_JS in the page. Its arguments travel in the file, so a message never shows in `co browser status`."""
    folder = Path(tempfile.mkdtemp(prefix="co-instagram-"))
    try:
        script = folder / "request.js"
        script.touch(mode=0o600)
        script.write_text(f"() => ({REQUEST_JS})({json.dumps({**args, 'owner_steps': OWNER_STEPS})})",
                          encoding="utf-8")
        payload = _must(f"run_page_script {shlex.quote(str(script))}")
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    try:
        answer = json.loads(payload)
    except ValueError:
        answer = None
    if not isinstance(answer, dict):
        raise ExperimentError("The Instagram page did not answer. Next: co instagram login")
    return answer


# -- requests ----------------------------------------------------------------

def _stop_if_refused(answer: dict) -> None:
    path = answer.get("path") or ""
    if path.startswith(OWNER_STEPS):
        raise ExperimentError(HUMAN_CHECK)
    if not answer.get("viewer") or path.startswith("/accounts/login"):
        raise ExperimentError(SIGNED_OUT)
    if answer.get("stopped") == "no_tokens":
        raise ExperimentError(f"Instagram's page no longer has what this command reads from it. Report it: {ISSUES}")


def viewer() -> str:
    """The signed-in account's id, or an error saying why there is none. Makes no request to Instagram's API."""
    if not _on_instagram():
        open_page()
    answer = _run({"path": None})
    _stop_if_refused(answer)
    return answer["viewer"]


def parse(text: str) -> dict:
    """The JSON object of an answer; the website may prefix it, or send later parts on lines of their own."""
    text = text.removeprefix("for (;;);").strip()
    for candidate in (text, text.split("\n", 1)[0]):
        try:
            body = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(body, dict):
            return body
    return {}


def _failure(name: str, status: int, body: dict) -> str:
    """Why an answer has no data, as a sentence with a next step; '' when it carries no error."""
    errors = [error for error in body.get("errors") or [] if isinstance(error, dict)]
    codes = {code for code in [body.get("error"), *(error.get("code") for error in errors)] if isinstance(code, int)}
    said = " ".join(str(part) for part in [body.get("message"), body.get("errorSummary"), body.get("errorDescription"),
                                           *(error.get("message") for error in errors)] if part)
    lower = said.lower()
    if any(word in lower for word in ("checkpoint_required", "challenge_required", "consent_required")):
        return HUMAN_CHECK
    if status == 429 or 1675004 in codes or "feedback_required" in lower or "wait a few minutes" in lower:
        return LIMITED
    if status == 401 or 1357001 in codes or "login_required" in lower:
        return SIGNED_OUT
    if 1357004 in codes:
        return "The Instagram page is out of date. Next: co instagram login"
    if "document" in lower and "not found" in lower:
        return f"Instagram changed its website and retired {name}, so this command needs an update. Report it: {ISSUES}"
    if said or codes - {0} or status >= 400 or not body:
        return f"Instagram refused {name} (HTTP {status}). {' '.join(said.split())[:300]}".strip()
    return ""


def _ask(args: dict, name: str, page: str) -> dict:
    if not _on_instagram():
        open_page(HOME.rstrip("/") + page)
    answer = _run({**args, "page": page})
    if answer.get("stopped") == "elsewhere":
        raise ExperimentError(SIGNED_OUT)
    _stop_if_refused(answer)
    body = parse(answer.get("text") or "")
    failure = _failure(name, answer.get("status") or 0, body)
    data = body.get("data")
    # The website answers some reads with the data and a complaint about one field of it.
    if failure and not (isinstance(data, dict) and any(data.values())):
        raise ExperimentError(failure)
    return {"data": data if isinstance(data, dict) else {}, "viewer": answer["viewer"]}


def operation(name: str, variables: dict, *, device: str = None, page: str = "/") -> dict:
    """Run one of OPERATIONS once. device names the variable that takes the page's own device id."""
    return _ask({"operation": name, "id": OPERATIONS[name], "variables": variables, "device": device}, name, page)


# -- what each operation needs -----------------------------------------------

def _gates(**values) -> dict:
    """Switches the website sends with a query; without them the stored query is refused."""
    return {f"__relay_internal__pv__{name}relayprovider": value for name, value in values.items()}


def inbox() -> dict:
    return operation("PolarisDirectInboxQuery", _gates(
        IGDIsProfessionalAccountGK=False, IGDPinnedThreadsRenderEnabledGK=True, IGDMaxUnreadMessagesCount=5,
        PolarisAIGMAccountLabelEnabled=False, IGDThreadListActionsEnabledGK=True,
    ), device="device_id_for_iris_subscription", page="/direct/inbox/")


def chat(chat_id: str) -> dict:
    return operation("IGDThreadDetailQuery", {"thread_fbid": chat_id, "min_uq_seq_id": None, **_gates(
        IGDEnableOffMsysChatThemesQE=False, IGDInitialMessagePageCount=PAGE, PolarisAIGMAccountLabelEnabled=False,
    )}, page="/direct/inbox/")


def older(chat_id: str, cursor: str) -> dict:
    return operation("IGDMessageListOffMsysQuery", {
        "id": chat_id, "first": PAGE, "after": cursor, "before": None, "last": None,
        "older_than_message_id": None, "newer_than_message_id": None, **_gates(IGDInitialMessagePageCount=PAGE),
    }, page="/direct/inbox/")


def send(chat_id: str, text: str) -> dict:
    # Instagram drops a second message that carries the same number, so it is new for each command.
    number = (int(time.time() * 1000) << 22) | secrets.randbits(22)
    return operation("IGDirectTextSendMutation", {
        "ig_thread_igid": chat_id, "recipient_igids": None, "offline_threading_id": str(number),
        "text": {"sensitive_string_value": text}, "send_attribution": "igd_web_chat_tab:in_thread",
        "reply_to_message_id": None, "replied_to_client_context": None, "replied_to_item_id": None,
        "mentions": None, "mentioned_user_ids": None, "commands": None, "sampled": None,
        "forwarded_from_thread_id": None, "is_forwarded_from_own_message": None,
    }, page="/direct/inbox/")


def account(user_id: str) -> dict:
    return operation("PolarisProfilePageContentQuery", {
        "id": user_id, "render_surface": "PROFILE", "enable_integrity_filters": True, **_gates(
            PolarisCannesGuardianExperienceEnabled=True, PolarisCASB976ProfileEnabled=False,
            PolarisRepostsConsumptionEnabled=False, PolarisWebSchoolsEnabled=False,
        )})


def profile(username: str) -> dict:
    from urllib.parse import quote

    return _ask({"path": f"/api/v1/users/web_profile_info/?username={quote(username, safe='')}"}, "the profile", "/")


def posts(username: str, limit: int, cursor: str = None) -> dict:
    return operation("PolarisProfilePostsTabContentQuery_connection", {
        "data": {"count": limit, "include_reel_media_seen_timestamp": True, "include_relationship_info": True,
                 "latest_besties_reel_media": True, "latest_reel_media": True},
        "first": limit, "include_multi_captions": True, "username": username,
        **({"after": cursor, "before": None, "last": None} if cursor else {}), **_gates(
            PolarisMultiCaptionCarouselEnabled=True, PolarisShortDramaEnabled=True, PolarisSEOIsCrawler=False,
            PolarisThreadsStyleCommentsEnabled=False, PolarisReelsRecoDebugOverlayEnabled=False,
        )})
