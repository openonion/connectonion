"""co scan (#4234): scan a page to a file over eSCL, the protocol behind Apple's AirScan: plain HTTP and small XML.

A scanner announces itself with mDNS. The question goes out from an ordinary port, so scanners answer straight back
to it (RFC 6762, 6.7), and neither a background service nor another program is needed.
"""

import os
import socket
import struct
import time
import xml.etree.ElementTree as ET
from contextlib import suppress
from io import BytesIO
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import httpx
import typer

from .api import ExperimentError, emit, group
from .printer import FileFirst

SERVICE = "_uscan._tcp.local"
A, PTR, TXT, SRV = 1, 12, 16, 33  # kinds of DNS record
FORMATS = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
COLORS = {"color": "RGB24", "gray": "Grayscale8", "bw": "BlackAndWhite1"}
PWG, SCAN = "http://www.pwg.org/schemas/2010/12/sm", "http://schemas.hp.com/imaging/escl/2011/05/03"

scan_app = group(
    "scan",
    "scan a page, or a stack of pages, to a PDF or JPEG with the scanner on your network. co scan FILE is short for "
    "co scan file FILE.",
    "a scanner or all-in-one printer that speaks AirScan (eSCL), switched on and on the same network. There is no "
    "account and no driver. macOS and Linux for now",
    "letter.pdf",
    writes="Scans at once; it saves one new file on this computer and never replaces one.",
)
scan_app.info.cls = FileFirst


# -- Finding scanners: one DNS question to the whole network ------------------------

def _name(packet: bytes, at: int) -> tuple:
    """The DNS name that starts at a position, and the position after it. A name may end in a jump to an earlier one."""
    labels, after = [], None
    while packet[at]:
        if packet[at] >= 0xC0:
            jump = int.from_bytes(packet[at:at + 2], "big") & 0x3FFF
            if jump >= at:
                raise ValueError("a name that jumps forward could go round forever")
            after, at = after or at + 2, jump
        elif packet[at] > 63:
            raise ValueError("a label holds at most 63 bytes")
        else:
            labels.append(packet[at + 1:at + 1 + packet[at]].decode("utf-8", "replace"))
            at += 1 + packet[at]
    return ".".join(labels), after or at + 1


def _text(data: bytes) -> dict:
    """A DNS TXT record: key=value strings, each after its length."""
    pairs = {}
    while data:
        key, _, value = data[1:1 + data[0]].decode("utf-8", "replace").partition("=")
        pairs[key.lower()], data = value, data[1 + data[0]:]
    return pairs


def _hear(packet: bytes, sender: str, heard: dict) -> None:
    """Sort one answer's records by kind and name into heard."""
    questions, *answers = struct.unpack("!4H", packet[4:12])
    at = 12
    for _ in range(questions):
        at = _name(packet, at)[1] + 4
    for _ in range(sum(answers)):
        owner, at = _name(packet, at)
        kind, _, _, size = struct.unpack("!HHIH", packet[at:at + 10])
        at += 10
        data = packet[at:at + size]
        if kind == PTR and owner == SERVICE:
            heard[PTR][_name(packet, at)[0]] = sender
        elif kind == SRV:
            heard[SRV][owner] = (_name(packet, at + 6)[0], int.from_bytes(data[4:6], "big"))
        elif kind == TXT:
            heard[TXT][owner] = _text(data)
        elif kind == A:
            heard[A][owner] = socket.inet_ntoa(data)
        at += size


def _question(heard: dict) -> bytes:
    """Which scanners are there? And of those that answered: the parts still missing. An answer holds 512 bytes, so a
    second scanner on the same device loses its path in it, and guessing that path would scan on the first one."""
    asked = [(SERVICE.split("."), PTR)] + [([name[:-len(SERVICE) - 1], *SERVICE.split(".")], kind)
                                           for name in heard[PTR] for kind in (SRV, TXT) if name not in heard[kind]]
    return struct.pack("!6H", 0, 0, len(asked), 0, 0, 0) + b"".join(
        b"".join(bytes([len(word.encode())]) + word.encode() for word in words) + struct.pack("!BHH", 0, kind, 1)
        for words, kind in asked)


def _listen(mdns: socket.socket, heard: dict) -> None:
    """Take in what arrives within one second."""
    until = time.monotonic() + 1
    while (left := until - time.monotonic()) > 0:
        mdns.settimeout(left)
        try:
            packet, (sender, _) = mdns.recvfrom(9000)
            _hear(packet, sender, heard)
        except TimeoutError:
            return
        except (ValueError, IndexError, struct.error):  # any device can send a broken packet
            continue


def _find() -> list:
    """Ask on every network this computer is on, once a second, because Wi-Fi loses some of these packets."""
    import ifaddr

    mine = [ip.ip for adapter in ifaddr.get_adapters() for ip in adapter.ips if ip.is_IPv4]
    heard = {PTR: {}, SRV: {}, TXT: {}, A: {}}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as mdns:
        for _ in range(3):
            question = _question(heard)
            for ip in mine:
                try:
                    mdns.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
                    mdns.sendto(question, ("224.0.0.251", 5353))
                except OSError:  # a VPN or a link that is down carries no multicast; the next network may
                    continue
            _listen(mdns, heard)
    found = []
    for name, sender in sorted(heard[PTR].items()):
        if name in heard[SRV] and name in heard[TXT]:
            (host, port), text = heard[SRV][name], heard[TXT][name]
            found.append({"scanner": name[:-len(SERVICE) - 1], "sources": text.get("is"),
                          "address": f"http://{heard[A].get(host, sender)}:{port}/{text.get('rs', 'eSCL').strip('/')}"})
    return found


def _choose(wanted: Optional[str]) -> str:
    """The address of the scanner to use: the one given, the one with that name, or the only one."""
    if wanted and " " not in wanted and any(mark in wanted for mark in (".", ":")):
        parsed = urlparse(wanted if "://" in wanted else f"http://{wanted}")
        if parsed.scheme != "http" or not parsed.hostname:
            raise ExperimentError(f"{wanted} is not a scanner's address. It looks like 192.168.1.20 or "
                                  "http://192.168.1.20:8080/eSCL. Next: co scan list")
        return f"http://{parsed.netloc}{parsed.path.rstrip('/') or '/eSCL'}"
    found = _find()
    named = [one for one in found if not wanted or one["scanner"] == wanted] or [
        one for one in found if wanted.casefold() in one["scanner"].casefold()]
    if len(named) == 1:
        return named[0]["address"]
    if not found:
        raise ExperimentError("No scanner answered on this network. It may be off or asleep, on another network, or "
                              "only able to print. If you know its address, give it: co scan file letter.pdf --scanner "
                              "192.168.1.20. Next: co scan list")
    names = ", ".join(one["scanner"] for one in named or found)
    raise ExperimentError(f"{'Several scanners match' if named else 'No scanner matches ' + wanted}. Give --scanner "
                          f"with one of: {names}. Next: co scan list")


# -- Talking to one scanner ---------------------------------------------------------

def _ask(url: str, method: str = "GET", content: bytes = None) -> httpx.Response:
    try:  # trust_env: a proxy for the internet cannot reach a device at home
        return httpx.request(method, url, content=content, headers={"Content-Type": "text/xml"} if content else None,
                             timeout=httpx.Timeout(120, connect=10), trust_env=False)
    except httpx.TransportError as error:
        raise ExperimentError(f"The scanner at {urlparse(url).netloc} does not answer ({type(error).__name__}). It may "
                              "be off, asleep, or on another network. Next: co scan list") from None


def _read(url: str) -> ET.Element:
    """One of the scanner's own XML pages. Anything else at this address is a device that does not scan this way."""
    answer = _ask(url)
    try:
        if answer.status_code == 200:
            return ET.fromstring(answer.content)
    except ET.ParseError:
        pass
    raise ExperimentError(f"{urlparse(url).netloc} answers, but not as a scanner (HTTP {answer.status_code}). It may "
                          "only print, or AirScan (eSCL) is off in its own settings. Next: co scan list")


def _values(element: ET.Element, tag: str) -> list:
    """Every value of a tag; makers disagree about which of the two namespaces some tags are in."""
    return [one.text for one in element.iter() if one.tag.rsplit("}")[-1] == tag]


def _source(able: ET.Element, feeder: bool) -> ET.Element:
    source = able.find(f".//{{{SCAN}}}{'AdfSimplexInputCaps' if feeder else 'PlatenInputCaps'}")
    if source is None:
        raise ExperimentError("This scanner has no page feeder. Next: the same command without --feeder" if feeder else
                              "This scanner has no glass, only a page feeder. Next: the same command with --feeder")
    return source


def _check(wanted: str, offered: list) -> None:
    """A scanner may silently scan something else when it is asked for what it does not have."""
    if offered and wanted not in offered:
        raise ExperimentError(f"This scanner does not offer {wanted}. It offers: {', '.join(dict.fromkeys(offered))}. "
                              "Next: co scan --help")


def _settings(source: ET.Element, feeder: bool, color: str, dpi: int, kind: str) -> bytes:
    """The scan request, for the largest page this scanner takes."""
    extension = _values(source, "DocumentFormatExt")
    _check(color, [name for name, mode in COLORS.items() if mode in _values(source, "ColorMode")])
    _check(str(dpi), _values(source, "XResolution"))
    _check(kind, _values(source, "DocumentFormat") + extension)
    width, height = (_values(source, side)[0] for side in ("MaxWidth", "MaxHeight"))
    return (f'<?xml version="1.0" encoding="UTF-8"?><scan:ScanSettings xmlns:pwg="{PWG}" xmlns:scan="{SCAN}">'
            "<pwg:Version>2.0</pwg:Version><pwg:ScanRegions><pwg:ScanRegion>"
            "<pwg:ContentRegionUnits>escl:ThreeHundredthsOfInches</pwg:ContentRegionUnits>"
            "<pwg:XOffset>0</pwg:XOffset><pwg:YOffset>0</pwg:YOffset>"
            f"<pwg:Width>{width}</pwg:Width><pwg:Height>{height}</pwg:Height></pwg:ScanRegion></pwg:ScanRegions>"
            f"<pwg:InputSource>{'Feeder' if feeder else 'Platen'}</pwg:InputSource>"
            f"<scan:ColorMode>{COLORS[color]}</scan:ColorMode><pwg:DocumentFormat>{kind}</pwg:DocumentFormat>"
            + (f"<scan:DocumentFormatExt>{kind}</scan:DocumentFormatExt>" if extension else "") +
            f"<scan:XResolution>{dpi}</scan:XResolution><scan:YResolution>{dpi}</scan:YResolution>"
            "</scan:ScanSettings>").encode()


def _pages(document: bytes, kind: str) -> int:
    """How many pages arrived. A scanner answers HTTP 200 before the page is through, so after a jam or with an open
    lid the document can be empty or broken all the same."""
    from PIL import Image
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        if kind == "application/pdf":
            return len(PdfReader(BytesIO(document)).pages)
        Image.open(BytesIO(document)).load()
        return 1
    except (PyPdfError, OSError):
        return 0


def _next(job: str) -> httpx.Response:
    """The next page of a job. 503 means that the scanner is still at it."""
    for _ in range(60):
        answer = _ask(f"{job}/NextDocument")
        if answer.status_code != 503:
            break
        time.sleep(2)
    return answer


def _scan(scanner: str, settings: bytes, feeder: bool, kind: str) -> tuple:
    """Run one scan job: the documents it gave, and what the scanner said if it stopped before the end."""
    made = _ask(f"{scanner}/ScanJobs", "POST", settings)
    if made.status_code != 201:
        return [], _state(scanner, made)
    # Only the path: some scanners put a host name in here that nobody else can reach.
    job = f"http://{urlparse(scanner).netloc}{urlparse(made.headers['location']).path.rstrip('/')}"
    documents = []
    try:
        while True:
            answer = _next(job)
            if answer.status_code == 200 and _pages(answer.content, kind):
                documents.append(answer.content)
                if not feeder:  # the glass holds one
                    return documents, None
            elif documents and answer.status_code in (404, 410):  # the feeder is empty now
                return documents, None
            else:
                return documents, _state(scanner, answer)
    finally:
        with suppress(ExperimentError):  # a scanner that hangs up on this must not cost the pages it already gave
            _ask(job, "DELETE")


def _state(scanner: str, answer: httpx.Response) -> str:
    """Why there is no page, in the scanner's own words, such as Stopped, ScannerAdfJam."""
    status = _read(f"{scanner}/ScannerStatus")
    refused = [] if answer.is_success else [f"HTTP {answer.status_code}"]
    return ", ".join(refused + _values(status, "State") + _values(status, "AdfState"))


def _save(path: Path, documents: list) -> None:
    """Write one file. Some scanners send a stack as one PDF, others one PDF for each page."""
    if len(documents) == 1:
        path.write_bytes(documents[0])
        return
    from pypdf import PdfWriter

    whole = PdfWriter()
    for document in documents:
        whole.append(BytesIO(document))
    whole.write(path)


def _new_file(file: Path, feeder: bool) -> Path:
    path = file.expanduser().absolute()
    if path.suffix.lower() not in FORMATS or (feeder and path.suffix.lower() != ".pdf"):
        raise ExperimentError(f"The file to save must end in {'.pdf with --feeder' if feeder else '.pdf or .jpg'}. "
                              "Next: co scan --help")
    if path.exists():
        raise ExperimentError(f"{path} is already there, and no file is ever replaced. Next: give another name")
    if not os.access(path.parent, os.W_OK):
        raise ExperimentError(f"Cannot write in {path.parent}. Next: give another place")
    return path


@scan_app.command("list", epilog="Example: co scan list")
def scan_list():
    """Ask the network for 3 seconds which scanners are on it: name, address, and sources (platen is the glass, adf the page feeder). Read-only."""
    emit({"scanners": _find(), "note": "Only scanners that are awake and on this network answer. An empty list does "
          "not prove that there is none: with its address, co scan FILE --scanner ADDRESS works too."})


@scan_app.command("file", epilog="Example: co scan file letter.pdf  |  co scan file contract.pdf --feeder --color gray")
def scan_file(
    file: Path = typer.Argument(..., help="The new file to save, ending in .pdf or .jpg"),
    scanner: Optional[str] = typer.Option(None, "--scanner", "-s", help="Its name from co scan list, or its address such as 192.168.1.20; default: the only one on the network"),
    feeder: bool = typer.Option(False, "--feeder", help="Scan the stack in the page feeder into one PDF, one side of each page, instead of the page on the glass"),
    color: str = typer.Option("color", "--color", help="color, gray or bw"),
    dpi: int = typer.Option(300, "--dpi", min=1, help="Dots per inch; 300 suits text, 600 a photo"),
):
    """Scan what lies on the glass, or the stack in the feeder. Starts the scanner at once and creates one new file."""
    if color not in COLORS:
        raise ExperimentError(f"--color {color} is not one of: {', '.join(COLORS)}. Next: co scan --help")
    path, address = _new_file(file, feeder), _choose(scanner)
    kind = FORMATS[path.suffix.lower()]
    settings = _settings(_source(_read(f"{address}/ScannerCapabilities"), feeder), feeder, color, dpi, kind)
    documents, problem = _scan(address, settings, feeder, kind)
    if not documents:
        raise ExperimentError(f"The scanner gave no page. It says: {problem}. Check its lid, its paper"
                              f"{', its feeder' if feeder else ''} and its own screen. Nothing was saved. "
                              "Next: the same command again")
    _save(path, documents)
    warning = {"warning": f"The scanner stopped early and says: {problem}. The rest of the stack is not in this file."}
    emit({"saved": str(path), "pages": sum(_pages(one, kind) for one in documents), "bytes": path.stat().st_size,
          "scanner": address, **(warning if problem else {})})
