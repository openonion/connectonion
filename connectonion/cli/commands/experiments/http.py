"""Any HTTP API (#4314): the agent names a saved key, co adds it on the way out, for one host only."""

import base64
import html
import json
import logging
import mimetypes
import re
from datetime import datetime
from pathlib import Path
from typing import List, NamedTuple, Optional
from urllib.parse import quote, quote_plus, unquote

import httpx
import typer

from .api import STATUS_HINTS, ExperimentError, emit, group, json_file, key, mutation

http_app = group(
    "http",
    "HTTP: call any API with a saved key that never shows. Use co's own command for a service where there is one.",
    "save the key with co env set ACME_API_KEY <value> --secret, then co http allow ACME_API_KEY api.acme.com --as "
    "bearer, in the form that its documentation asks for. The key goes to that host and no other, also after a redirect. "
    "This keeps the key out of sight. It is not a wall: a program on this computer can still read it",
    "get https://api.acme.com/v1/orders",
)

SMALL = 20_000  # bytes that may go into the conversation; a longer answer goes to a file
MOST = 300_000_000  # an answer that never ends must not fill the memory
HOME = r"localhost|(127|10)(\.\d+){3}|192\.168(\.\d+){2}|172\.(1[6-9]|2\d|3[01])(\.\d+){2}|[\w-]+\.(local|lan)"
URL = typer.Argument(..., help="Full address, such as https://api.acme.com/v1/orders")
HEADERS = typer.Option([], "--header", help='One more header, such as "Notion-Version: 2022-06-28"; repeat for more')
INPUT = typer.Option(None, help="File with the JSON body to send; - reads stdin")
YES = typer.Option(False, help="Send it; otherwise preview")


class _Key(NamedTuple):
    """The key allowed for an address. spellings is every way a server commonly writes it back."""
    name: Optional[str] = None
    form: str = ""
    value: str = ""
    spellings: tuple = ()

    def hide(self, text: str) -> str:
        for one in self.spellings:
            text = text.replace(one, f"[{self.name}]")
        return text


def _allowed() -> tuple:
    """The file that says which key goes where, and what it says. It holds names, never values."""
    from ....environment import global_config_dir

    path = global_config_dir() / "http-keys.json"
    return path, json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _url(address: str) -> httpx.URL:
    try:
        url = httpx.URL(address).copy_with(fragment=None)
    except httpx.InvalidURL:
        url = httpx.URL("")
    if url.scheme not in ("http", "https") or not url.host or url.userinfo:
        raise ExperimentError("Give a full address that starts with https:// and holds no login. Next: co http --help")
    return url


def _origin(url: httpx.URL) -> str:
    return f"{url.scheme}://{url.netloc.decode()}"


def _load(name: str, form: str) -> _Key:
    value, found = key(name), set()
    password = value.partition(":")[2] if form == "basic" else ""
    if not (value.isascii() and value.isprintable()) or len(password or value) < 4:
        raise ExperimentError(f"{name} holds a line break or is under 4 characters. Next: co env set {name} <value> --secret")
    for part in filter(None, (value, password)):
        in_json = json.dumps(part)[1:-1]
        in_url = quote(part, safe="")
        found |= {part, in_url, re.sub("%..", lambda one: one[0].lower(), in_url), quote(part), quote_plus(part),
                  html.escape(part), in_json,
                  in_json.replace("/", "\\/"), in_json.replace("&", "\\u0026"),  # PHP and Go write JSON this way
                  *(base64.b64encode(raw.encode()).decode().rstrip("=") for raw in (part, part + ":"))}
    return _Key(name, form, value, tuple(sorted(found, key=len, reverse=True)))


def _key_for(url: httpx.URL) -> _Key:
    """The key allowed for exactly this scheme, host and port, or an empty one."""
    return next((_load(name, one["as"]) for name, one in _allowed()[1].items() if one["host"] == _origin(url)), _Key())


def _carry(url: httpx.URL, sent: _Key) -> tuple:
    """The address and the headers with the key in them."""
    kind, _, field = sent.form.partition(":")
    if kind == "query":
        return url.copy_merge_params({field: sent.value}), {}
    if kind == "header":
        return url, {field: sent.value}
    if kind == "basic":
        login = sent.value if ":" in sent.value else sent.value + ":"
        return url, {"Authorization": f"Basic {base64.b64encode(login.encode()).decode()}"}
    return url, {"Authorization": f"Bearer {sent.value}"} if sent.name else {}


def _headers(given: List[str]) -> dict:
    headers = {}
    for one in given:
        match = re.fullmatch(r"([A-Za-z0-9_-]+): *([ -~]+)", one)
        if not match or match[1].lower() in ("authorization", "cookie", "host"):  # Host can lead a key to another site
            raise ExperimentError('--header takes "Name: value", never a key or a host. Next: co http allow <KEY_NAME> <host>')
        headers[match[1]] = match[2]
    return headers


def _follow(client: httpx.Client, method: str, url: httpx.URL, headers: dict, body, sent: _Key) -> tuple:
    """The answer, and the host it came from when a redirect left the first one. Only a read follows a redirect."""
    first, moved = _origin(url), None
    for _ in range(6):
        target, added = (url, {}) if moved else _carry(url, sent)
        request = client.build_request(method, target, headers={} if moved else {**headers, **added}, json=body)
        response = client.send(request, stream=True)
        if method != "GET" or not response.has_redirect_location:
            return response, moved
        response.close()
        url = _url(str(url.join(response.headers["location"])))
        moved = _origin(url) if moved or _origin(url) != first else None
        if moved and sent.hide(unquote(str(url))) != unquote(str(url)):
            raise ExperimentError(f"The server redirected to {moved} with {sent.name} written into the address. Nothing was "
                                  f"sent there. Next: co http get {moved}/<path>, if you trust that host")
    raise ExperimentError("The server kept redirecting. Stopped after 5 times. Next: check the address")


def _read(response, sent: _Key) -> bytes:
    raw = bytearray()
    for chunk in response.iter_bytes():
        raw += chunk
        if len(raw) > MOST:
            raise ExperimentError(f"The answer passed {MOST} bytes and was stopped. Next: ask for less, such as one page")
    for one in sent.spellings:
        raw = raw.replace(one.encode(), f"[{sent.name}]".encode())
    return bytes(raw)


def _refusal(response, said: str, host: str, sent: _Key, moved) -> ExperimentError:
    if 300 <= (status := response.status_code) < 400:
        hint = (f"It redirects to {response.headers.get('location')}, and a write follows no redirect. The "
                "write may have been done, so look before you repeat it. Next: co http get <address>")
    elif status in (401, 403) and (moved or not sent.name):
        hint = f"No key is allowed there, so none was sent. Next: co http allow <KEY_NAME> {moved or host} --as bearer"
    elif status in (401, 403):
        hint = (f"{sent.name} was sent as {sent.form}. Check its permissions and the form that the documentation asks for. "
                f"Next: co http allow {sent.name} {host} --as header:X-API-Key")
    else:
        hint = STATUS_HINTS.get(status, "The server failed or did not accept this.") + " Next: co http --help"
    return ExperimentError(f"HTTP {status} from {moved or host}. {hint}\nThe server said: {said or '(nothing)'}")


def _answer(response, host: str, sent: _Key, moved) -> dict:
    raw = _read(response, sent)
    try:
        text = raw.decode(response.encoding, "replace")
    except LookupError:  # a made-up charset
        text = raw.decode("utf-8", "replace")
    if not response.is_success:
        raise _refusal(response, " ".join(text[:2000].split())[:1000], host, sent, moved)
    kind = response.headers.get("content-type", "").partition(";")[0].strip()
    answer = {"status": response.status_code, "type": kind, "key_sent": sent.name}
    if moved:
        answer["note"] = f"The answer came from {moved}, after a redirect. No key and none of your headers were sent there."
    readable = "\0" not in text and "\ufffd" not in text  # else it is a picture, an archive or the like
    if len(raw) > SMALL or not readable:
        path = Path.cwd() / f"http-{datetime.now():%Y%m%d-%H%M%S-%f}{mimetypes.guess_extension(kind) or '.bin'}"
        path.write_bytes(raw)
        return {**answer, "saved": str(path), "bytes": len(raw), **({"begins": text[:500]} if readable else {})}
    try:
        return {**answer, "body": json.loads(text)}
    except (ValueError, RecursionError):
        return {**answer, "body": text}


def _call(method: str, address: str, given: List[str], body=None) -> None:
    url, headers, sent = _url(address), _headers(given), _key_for(_url(address))
    logging.getLogger("httpx").setLevel(logging.WARNING)  # it logs every address, and a query key is part of one
    try:
        with httpx.Client(timeout=60) as client:
            response, moved = _follow(client, method, url, headers, body, sent)
            answer = _answer(response, _origin(url), sent, moved)
    except ExperimentError as error:
        raise ExperimentError(sent.hide(str(error))) from None
    except httpx.HTTPError as error:
        warning = "" if method == "GET" else "The write may still have been done, so look before you repeat it. "
        said = f"No complete answer from {_origin(url)}: {type(error).__name__} {error}\n{warning}Next: check the address"
        raise ExperimentError(sent.hide(said)) from None
    said = json.dumps(answer, ensure_ascii=False).encode("utf-8", "replace").decode()  # half an emoji cannot be printed
    print(sent.hide(said))


@http_app.command("allow", epilog="Example: co http allow ACME_API_KEY api.acme.com --as bearer")
def http_allow(
    name: str = typer.Argument(..., help="Name of the saved key, such as ACME_API_KEY; never its value"),
    host: str = typer.Argument(..., help="The one host it may go to, such as api.acme.com; http:// only for a server at home"),
    form: str = typer.Option("bearer", "--as", help="How the API wants it: bearer, basic, header:X-API-Key or query:api_key"),
):
    """Let one saved key go to one host. Changes only co's own list. A key has one host and a host has one key, so this replaces what either had before."""
    if not re.fullmatch(r"bearer|basic|(header|query):[A-Za-z0-9_.-]+", form):
        raise ExperimentError(f"--as {form} is not a way to send a key. Next: co http allow --help")
    url = _url(host if "://" in host else f"https://{host}")
    if url.raw_path != b"/" or (url.scheme == "http" and not re.fullmatch(HOME, url.host)):
        raise ExperimentError(f"Give https and a host, without a path; http is only for home. Next: co http allow {name} {url.netloc.decode()}")
    _load(name, form)
    path, before = _allowed()
    entry = {"host": _origin(url), "as": form}
    kept = {one: old for one, old in before.items() if one != name and old["host"] != entry["host"]}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**kept, name: entry}, indent=1), encoding="utf-8")
    emit({"key": name, **entry, "replaced": [{"key": one, **old} for one, old in before.items() if one not in kept]})


@http_app.command("keys", epilog="Example: co http keys")
def http_keys():
    """List which key may go to which host, by name. Read-only."""
    emit([{"key": name, **entry} for name, entry in _allowed()[1].items()])


@http_app.command("forget", epilog="Example: co http forget ACME_API_KEY")
def http_forget(name: str = typer.Argument(..., help="Name of the key, from co http keys")):
    """Stop sending one key anywhere. Changes only co's own list; the saved key stays in co env."""
    path, allowed = _allowed()
    if not allowed.pop(name, None):
        raise ExperimentError(f"{name} is not allowed for any host. Next: co http keys")
    path.write_text(json.dumps(allowed, indent=1), encoding="utf-8")
    emit({"forgotten": name})


@http_app.command("get", epilog="Example: co http get https://api.acme.com/v1/orders")
def http_get(url: str = URL, header: List[str] = HEADERS):
    """Read an address, with the key allowed for its host. Read-only. An answer over 20 KB goes to a new file in this folder. A redirect to another host goes on without the key."""
    _call("GET", url, header)


def _writer(method: str, does: str, example: str) -> None:
    @http_app.command(method.lower(), epilog=f"Example: co http {method.lower()} https://api.acme.com/v1/orders{example} --yes",
                      help=f"{does} Sends it once, with --yes; otherwise previews.")
    def write(url: str = URL, input_file: Optional[str] = INPUT, header: List[str] = HEADERS, yes: bool = YES):
        sent = _key_for(_url(url))
        body = json_file(input_file) if input_file else None
        target = {"key": sent.name and f"{sent.name}, sent as {sent.form}", "headers": _headers(header)}
        note = "The server decides what this does, and co cannot undo it. It is sent once and never repeated."
        if mutation(yes, f"{method} {sent.hide(str(_url(url)))}", json.loads(sent.hide(json.dumps(body))), target, note):
            _call(method, url, header, body)


_writer("POST", "Create something or start an action.", " --input-file order.json")
_writer("PUT", "Replace something.", "/7 --input-file order.json")
_writer("PATCH", "Change part of something.", "/7 --input-file change.json")
_writer("DELETE", "Delete something for good.", "/7")
