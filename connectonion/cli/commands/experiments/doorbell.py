"""co doorbell (#4354): who rang, through ONVIF, the open standard that many video doorbells speak on the home network.

ONVIF tells of a ring when it happens and keeps no list. So watch writes down what it hears and when it listened.
"""

import base64
import hashlib
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse
from xml.etree import ElementTree
from xml.sax.saxutils import escape

import httpx
import typer

from .api import ExperimentError, emit, group, key, own_server

doorbell_app = group(
    "doorbell",
    "a video doorbell on your home network (Reolink and others that speak ONVIF): who rang, parcels, a picture.",
    "switch ONVIF on in the doorbell's app, then co env set DOORBELL_URL http://192.168.1.30:8000 and the doorbell's "
    "own login as DOORBELL_USER and DOORBELL_PASSWORD with --secret. It sees neighbours and visitors: pictures and "
    "events stay on this computer, and co never says who somebody is. When an agent opens a picture, its model sees them",
    "watch",
    writes="Changes nothing on the doorbell. Writes pictures and its own list of events on this computer.",
)

SECURITY = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-"
DEVICE, EVENTS, MEDIA = (f"http://www.onvif.org/ver10/{part}/wsdl" for part in ("device", "events", "media"))
# ONVIF fixes how events travel; each maker names its own. A part of the name decides, in this order.
KINDS = {"Visitor": "ring", "RingDetector": "ring", "Package": "parcel", "PeopleDetect": "person", "People": "person",
         "HumanShapeDetect": "person", "Motion": "motion", "MotionAlarm": "motion"}
LISTEN = 20  # seconds the doorbell may hold one question before it answers "nothing yet"


class Doorbell:
    def __init__(self):
        self.device = own_server("DOORBELL_URL") + "/onvif/device_service"
        self.host = urlparse(self.device).hostname
        self.user, self.password = key("DOORBELL_USER"), key("DOORBELL_PASSWORD")
        # It refuses a login whose time is far from its own clock, and that clock is often wrong. The time needs no login.
        clock = self.ask(self.device, DEVICE, "<x:GetSystemDateAndTime/>", login=False).findall(".//{*}UTCDateTime")
        parts = [int(one.findtext(f".//{{*}}{part}")) for one in clock[:1]
                 for part in ("Year", "Month", "Day", "Hour", "Minute", "Second")]
        self.ahead = datetime(*parts, tzinfo=timezone.utc) - datetime.now(timezone.utc) if parts else timedelta(0)
        found = self.ask(self.device, DEVICE, "<x:GetCapabilities><x:Category>All</x:Category></x:GetCapabilities>")
        self.events, self.media = (self.at_home(found.findtext(f".//{{*}}{part}/{{*}}XAddr")) for part in ("Events", "Media"))

    def at_home(self, address: str) -> str:
        """The doorbell names its own addresses, sometimes wrongly. The login only ever goes to the host the user gave."""
        parsed = urlparse(address or "")
        return parsed._replace(netloc=self.host + (f":{parsed.port}" if parsed.port else "")).geturl() if address else ""

    def login(self) -> str:
        nonce, created = os.urandom(16), (datetime.now(timezone.utc) + self.ahead).strftime("%Y-%m-%dT%H:%M:%SZ")
        digest = base64.b64encode(hashlib.sha1(nonce + created.encode() + self.password.encode()).digest()).decode()
        return (f'<o:Security xmlns:o="{SECURITY}wssecurity-secext-1.0.xsd" s:mustUnderstand="1"><o:UsernameToken>'
                f'<o:Username>{escape(self.user)}</o:Username><o:Password Type="{SECURITY}username-token-profile-1.0'
                f'#PasswordDigest">{digest}</o:Password><o:Nonce EncodingType="{SECURITY}soap-message-security-1.0'
                f'#Base64Binary">{base64.b64encode(nonce).decode()}</o:Nonce><u:Created xmlns:u="{SECURITY}'
                f'wssecurity-utility-1.0.xsd">{created}</u:Created></o:UsernameToken></o:Security>')

    def ask(self, address: str, space: str, body: str, login: bool = True, action: str = "") -> ElementTree.Element:
        if not address:
            raise ExperimentError("This device offers no events or no pictures over ONVIF. Next: co doorbell devices")
        route = f"<a:Action>{action}</a:Action><a:To>{escape(address)}</a:To>" if action else ""
        envelope = (f'<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" xmlns:x="{space}" '
                    f'xmlns:a="http://www.w3.org/2005/08/addressing"><s:Header>{route}{self.login() if login else ""}'
                    f'</s:Header><s:Body>{body}</s:Body></s:Envelope>')
        try:
            reply = httpx.post(address, content=envelope.encode(), timeout=LISTEN + 15,
                               headers={"Content-Type": "application/soap+xml; charset=utf-8"})
            answer = ElementTree.fromstring(reply.content)
        except httpx.TransportError as error:
            raise ExperimentError(f"No answer from {self.host} ({type(error).__name__}). Next: check that the doorbell has "
                                  "power and Wi-Fi, and the address and port in DOORBELL_URL") from None
        except ElementTree.ParseError:
            raise ExperimentError(f"{self.host} answered HTTP {reply.status_code} and nothing in ONVIF. Next: switch ONVIF "
                                  "on in the doorbell's app, and check the port in DOORBELL_URL") from None
        if answer.find(".//{*}Fault") is not None or not reply.is_success:
            said = " ".join(" ".join(answer.itertext()).split())[:200]
            raise ExperimentError(f"The doorbell refused (HTTP {reply.status_code}): {said}. Next: check DOORBELL_USER and "
                                  "DOORBELL_PASSWORD; some doorbells have a login of their own for ONVIF")
        return answer

    def picture(self) -> bytes:
        profile = self.ask(self.media, MEDIA, "<x:GetProfiles/>").find(".//{*}Profiles").get("token")
        asked = f"<x:GetSnapshotUri><x:ProfileToken>{escape(profile)}</x:ProfileToken></x:GetSnapshotUri>"
        address = self.at_home(self.ask(self.media, MEDIA, asked).findtext(".//{*}Uri"))
        reply = httpx.get(address, auth=httpx.DigestAuth(self.user, self.password), timeout=30)
        if reply.status_code == 401 and reply.headers.get("www-authenticate", "").lower().startswith("basic"):
            reply = httpx.get(address, auth=(self.user, self.password), timeout=30)
        if not reply.content.startswith(b"\xff\xd8"):
            raise ExperimentError(f"The doorbell gave no picture (HTTP {reply.status_code}). Next: co doorbell devices")
        return reply.content

    def subscribe(self) -> str:
        body = ("<x:CreatePullPointSubscription><x:InitialTerminationTime>PT10M</x:InitialTerminationTime>"
                "</x:CreatePullPointSubscription>")
        made = self.ask(self.events, EVENTS, body, action=f"{EVENTS}/EventPortType/CreatePullPointSubscriptionRequest")
        return self.at_home(made.findtext(".//{*}SubscriptionReference/{*}Address"))

    def listen(self, mailbox: str) -> list:
        """The kinds of event that began since the last question."""
        body = f"<x:PullMessages><x:Timeout>PT{LISTEN}S</x:Timeout><x:MessageLimit>50</x:MessageLimit></x:PullMessages>"
        heard = self.ask(mailbox, EVENTS, body, action=f"{EVENTS}/PullPointSubscription/PullMessagesRequest")
        self.ask(mailbox, "http://docs.oasis-open.org/wsn/b-2", "<x:Renew><x:TerminationTime>PT10M</x:TerminationTime>"
                 "</x:Renew>", action="http://docs.oasis-open.org/wsn/bw-2/SubscriptionManager/RenewRequest")
        return list(filter(None, map(_kind, heard.findall(".//{*}NotificationMessage"))))


def _named(topic: str) -> str:
    return next((kind for word, kind in KINDS.items() if word in re.split(r"[/:]", topic)), "")


def _kind(message) -> str:
    """ring, parcel, person or motion when it starts; empty when it ends, or when it only tells how things already were."""
    state = message.find("{*}Message/{*}Message")
    values = [item.get("Value", "").lower() for item in message.findall(".//{*}Data/{*}SimpleItem")]
    began = state is not None and state.get("PropertyOperation") != "Initialized" and ("true" in values or "1" in values)
    return _named(message.findtext("{*}Topic") or "") if began else ""


def _home() -> Path:
    from ....environment import global_config_dir
    folder = global_config_dir() / "doorbell"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    return folder


def _log() -> Path:
    return _home() / "events.jsonl"


def _lines() -> list:
    return [json.loads(line) for line in _log().read_text(encoding="utf-8").splitlines()] if _log().exists() else []


def _note(when: datetime, **line) -> dict:
    line = {"time": when.isoformat(timespec="seconds"), **line}
    with open(_log(), "a", encoding="utf-8") as log:
        log.write(json.dumps(line) + "\n")
    return line


def _last_sign_of_life() -> datetime:
    return datetime.fromtimestamp(_log().stat().st_mtime).astimezone()


def _listening(starts: bool) -> None:
    """Write down that listening starts or ends, always in pairs. A watch that was killed gets its end late, from here."""
    open_before = sum("watch" in line for line in _lines()) % 2
    if starts and open_before:
        _note(_last_sign_of_life(), watch="off")
    if starts or open_before:
        _note(datetime.now().astimezone(), watch="on" if starts else "off")


@doorbell_app.command("devices", epilog="Example: co doorbell devices")
def devices():
    """Show the doorbell: maker, model, and which events it announces (ring, parcel, person, motion). Read-only."""
    bell = Doorbell()
    about = bell.ask(bell.device, DEVICE, "<x:GetDeviceInformation/>")
    topics = bell.ask(bell.events, EVENTS, "<x:GetEventProperties/>").find(".//{*}TopicSet") if bell.events else None
    kinds = {_named(node.tag.rpartition("}")[2]) for node in (topics.iter() if topics is not None else [])} - {""}
    maker, model = about.findtext(".//{*}Manufacturer"), about.findtext(".//{*}Model")
    emit([{"maker": maker, "model": model, "address": bell.host, "announces": sorted(kinds)}])


@doorbell_app.command("snapshot", epilog="Example: co doorbell snapshot --out door.jpg")
def snapshot(out: Path = typer.Option(..., "--out", "-o", help="New .jpg file; it stays until you delete it")):
    """Take a picture of what the doorbell sees now, passers-by included. Writes a new file here."""
    if out.suffix.lower() not in (".jpg", ".jpeg") or out.exists() or not out.absolute().parent.is_dir():
        raise ExperimentError(f"{out} must be a new .jpg file in a folder that exists. Next: give another --out")
    out.write_bytes(Doorbell().picture())
    print(f"Screenshot saved to: {out.absolute()}")  # these words are how co ai knows to look at a picture


def _hear(bell: Doorbell, mailbox: str, pictures: bool) -> list:
    """What just began, written down, each with a picture when asked for."""
    lines = []
    for kind in bell.listen(mailbox):
        now, line = datetime.now().astimezone(), {"event": kind}
        if pictures and kind != "motion":
            try:
                picture = _home() / f"{now:%Y%m%d-%H%M%S}-{kind}.jpg"
                picture.write_bytes(bell.picture())
                line["picture"] = str(picture)
            except (httpx.HTTPError, ExperimentError) as error:  # the ring is worth telling without it
                line["no_picture"] = str(error)
        lines.append(_note(now, **line))
    for picture in _home().glob("*.jpg"):
        if time.time() - picture.stat().st_mtime > 86400:
            picture.unlink()
    os.utime(_log())  # the last sign of life, should the program be killed
    return lines


@doorbell_app.command("watch", epilog="Example: co doorbell watch  |  co doorbell watch --once --pictures")
def watch(
    once: bool = typer.Option(False, "--once", help="End at the first ring"),
    seconds: int = typer.Option(None, "--seconds", min=1, help="End after about this long; without it, when stopped"),
    pictures: bool = typer.Option(False, "--pictures", help="Keep a picture of each ring, parcel and person for a day"),
):
    """Print one line when someone rings or a parcel comes. Writes all it hears to a list here, for co doorbell events."""
    bell, end = Doorbell(), time.monotonic() + (seconds or float("inf"))
    mailbox = bell.subscribe()
    _listening(True)
    try:
        while time.monotonic() < end:
            try:
                if not mailbox:
                    bell = Doorbell()  # after a restart its clock may have moved
                    mailbox = bell.subscribe()
                    _listening(True)
                for line in _hear(bell, mailbox, pictures):
                    if line["event"] in ("ring", "parcel"):
                        print(json.dumps(line), flush=True)
                    if once and line["event"] == "ring":
                        return
            except ExperimentError as error:
                if mailbox:
                    _listening(False)
                    print(f"Lost the doorbell, and trying again every 10 seconds: {error}", file=sys.stderr)
                mailbox = ""
                time.sleep(10)
    finally:
        _listening(False)


@doorbell_app.command("events", epilog="Example: co doorbell events --since today  |  co doorbell events --since 2026-12-24")
def events(since: str = typer.Option("today", "--since", help="today, or a date such as 2026-12-24")):
    """List what co doorbell watch heard, and the times it listened: outside those, nothing is known. Read-only."""
    try:
        begins = datetime.fromisoformat(str(date.today()) if since == "today" else since).astimezone()
    except ValueError:
        raise ExperimentError(f"--since {since} is no date. Next: co doorbell events --since today") from None
    lines = _lines()
    turns = [line["time"] for line in lines if "watch" in line]  # on, off, on, off
    if len(turns) % 2:
        turns.append(_last_sign_of_life().isoformat(timespec="seconds"))
    emit({"since": begins.isoformat(),
          "events": [line for line in lines if "event" in line and datetime.fromisoformat(line["time"]) >= begins],
          "listened": [[on, off] for on, off in zip(turns[::2], turns[1::2]) if datetime.fromisoformat(off) >= begins]})
