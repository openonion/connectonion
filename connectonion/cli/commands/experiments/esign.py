"""e签宝 (#4293): send one PDF to one person to sign, and see whether they have.

Calls e签宝's V3 API itself, because the company's own MCP server always puts the signature at one place on page 1.
Nothing here signs.
"""

import base64
import hashlib
import hmac
import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import httpx
import typer

from .api import ExperimentError, emit, group, key, mutation, segment

esign_app = group(
    "esign",
    "e签宝: send a PDF to be signed in China and follow it.",
    "an app ID belongs to a company, which is named as the sender: a person needs one from a company. Create the app "
    "at open.esign.cn, then set ESIGN_APP_ID with co env set and ESIGN_APP_SECRET with co env set --secret. --demo is "
    "their test server, with an app ID of its own",
    "send contract.pdf --to 13800000000 --name 张三",
    writes="Never signs. send contacts a person only with --yes.",
)

FLOW = {0: "draft", 1: "waiting for signatures", 2: "finished", 3: "withdrawn", 5: "expired", 7: "refused"}
READY, FAILED = {2, 5}, {3, 9, 12}  # fileStatus: uploaded, converted; the three ways it fails
MOST = 50 * 1024 * 1024
Demo = typer.Option(False, "--demo", help="Use e签宝's test server")


def _headers(method: str, path: str, content: bytes) -> dict:
    """e签宝's request signature: HMAC-SHA256 over the method, the body's MD5, its type and the path."""
    digest = base64.b64encode(hashlib.md5(content, usedforsecurity=False).digest()).decode() if content else ""
    kind = "application/json"
    text = "\n".join([method, "*/*", digest, kind, "", path])
    signature = hmac.new(key("ESIGN_APP_SECRET").encode(), text.encode(), hashlib.sha256).digest()
    return {"X-Tsign-Open-App-Id": key("ESIGN_APP_ID"), "X-Tsign-Open-Auth-Mode": "Signature",
            "X-Tsign-Open-Ca-Timestamp": str(int(time.time() * 1000)), "Accept": "*/*", "Content-Type": kind,
            "X-Tsign-Open-Ca-Signature": base64.b64encode(signature).decode(), **({"Content-MD5": digest} if digest else {})}


def _call(demo: bool, method: str, path: str, body: Optional[dict] = None) -> dict:
    """The data in one answer. e签宝 reports most refusals inside an ordinary answer, as a code other than 0."""
    host = "smlopenapi.esign.cn" if demo else "openapi.esign.cn"
    content = json.dumps(body, ensure_ascii=False).encode() if body else b""
    response = httpx.request(method, f"https://{host}{path}", content=content, headers=_headers(method, path, content),
                             timeout=60)
    try:
        answer = response.json()
    except ValueError:
        answer = None
    if not isinstance(answer, dict) or "code" not in answer:
        raise ExperimentError(f"e签宝 answered without a result (HTTP {response.status_code}). Next: co esign --help")
    if answer["code"] != 0:
        said = str(answer.get("message"))[:300].replace(key("ESIGN_APP_SECRET"), "[redacted]")
        keys = " The app ID or secret was refused; those of the test server need --demo." if response.status_code == 401 else ""
        raise ExperimentError(f"e签宝 refused (code {answer['code']}): {said}.{keys} Next: co esign --help")
    return answer.get("data") or {}


def _pdf(path: str, place: Optional[str]) -> tuple[bytes, int, Optional[dict]]:
    """The file, its pages and where the signature goes, all checked before anything is uploaded."""
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    file = Path(path).expanduser()
    if not file.is_file():
        raise ExperimentError(f"{path}: no such file. Next: check the path")
    if file.stat().st_size > MOST:
        raise ExperimentError(f"{path} is larger than 50 MB, the most e签宝 takes. Next: make the PDF smaller")
    try:
        pages = len(PdfReader(file).pages)
    except (PyPdfError, ValueError, OSError):
        raise ExperimentError(f"{path} is not a readable PDF. Next: export the contract as a PDF first") from None
    if not place:
        return file.read_bytes(), pages, None
    match = re.fullmatch(r"(\d+),(\d+),(\d+)", place)
    if not match or not 1 <= int(match[1]) <= pages:
        raise ExperimentError(f"--at {place} is not page,x,y with a page from 1 to {pages}. Next: --at {pages},100,100")
    return file.read_bytes(), pages, {"positionPage": match[1], "positionX": int(match[2]), "positionY": int(match[3])}


def _upload(demo: bool, name: str, content: bytes) -> str:
    digest = base64.b64encode(hashlib.md5(content, usedforsecurity=False).digest()).decode()
    ticket = _call(demo, "POST", "/v3/files/file-upload-url", {
        "contentMd5": digest, "contentType": "application/pdf", "fileName": name, "fileSize": len(content),
        "convertToPDF": False})
    if urlparse(ticket["fileUploadUrl"]).scheme != "https":
        raise ExperimentError("e签宝 gave an upload address without encryption, so nothing was uploaded. Next: co esign --help")
    sent = httpx.put(ticket["fileUploadUrl"], content=content, timeout=300,
                     headers={"Content-Type": "application/pdf", "Content-MD5": digest})
    if not sent.is_success:
        raise ExperimentError(f"The upload failed (HTTP {sent.status_code}). Nobody was contacted. Next: repeat the command")
    for _ in range(30):
        state = _call(demo, "GET", f"/v3/files/{segment(ticket['fileId'])}").get("fileStatus")
        if state in READY:
            return ticket["fileId"]
        if state in FAILED:
            break
        time.sleep(2)
    raise ExperimentError("e签宝 did not get the file ready. Nobody was contacted. Next: repeat the command")


def _flow(file_id: str, file_name: str, title: str, phone: str, name: Optional[str], days: int,
          place: Optional[dict]) -> dict:
    where = {"freeMode": False, "signFieldStyle": 1, "signFieldPosition": place} if place else {"freeMode": True}
    return {
        "docs": [{"fileId": file_id, "fileName": file_name}],
        "signFlowConfig": {"signFlowTitle": title, "autoStart": True, "autoFinish": True,
                           "signFlowExpireTime": int((time.time() + days * 86400) * 1000)},
        "signers": [{
            "signerType": 0, "noticeConfig": {"noticeTypes": "1"},  # a person, told by text message
            "psnSignerInfo": {"psnAccount": phone, **({"psnInfo": {"psnName": name}} if name else {})},
            "signFields": [{"fileId": file_id, "signFieldType": 0,
                            "normalSignFieldConfig": {"autoSign": False, **where}}],
        }],
    }


@esign_app.command("send", epilog="Example: co esign send contract.pdf --to 13800000000 --name 张三 --yes")
def send(
    file: str = typer.Argument(..., help="The contract, as a PDF"),
    to: str = typer.Option(..., help="The signer's mobile number in mainland China"),
    name: Optional[str] = typer.Option(None, help="The signer's real name; needed when they are new to e签宝"),
    title: Optional[str] = typer.Option(None, help="What the signer sees as the title; the file's name when left out"),
    at: Optional[str] = typer.Option(None, help="Where the signature goes: page,x,y in points from the bottom left. "
                                                "Left out, the signer chooses the place"),
    days: int = typer.Option(7, min=1, max=90, help="Days until the request expires"),
    yes: bool = typer.Option(False, help="Upload and send it; otherwise preview"),
    demo: bool = Demo,
):
    """Sends a PDF to one person to sign. e签宝 texts them a link right away. Without --yes nothing leaves this computer."""
    phone = re.sub(r"^\+?86(?=1\d{10}$)", "", re.sub(r"[\s-]", "", to))
    if not re.fullmatch(r"1[3-9]\d{9}", phone):
        raise ExperimentError(f"--to {to} is not a mobile number in mainland China. Next: --to 13800000000")
    content, pages, place = _pdf(file, at)
    path = Path(file)
    target = {"server": "demo" if demo else "real", "file": str(path), "pages": pages, "to": phone, "name": name,
              "title": title or path.stem, "signature_place": at or "the signer chooses", "expires_in_days": days}
    note = ("e签宝 texts this number right away, in the name of the company that owns the app ID. What they sign can bind "
            "that company. co cannot withdraw it: do that on e签宝's site before they sign.")
    if mutation(yes, "Upload this PDF and ask this person to sign it", {}, target, note):
        file_id = _upload(demo, path.name, content)
        body = _flow(file_id, path.name, title or path.stem, phone, name, days, place)
        flow = _call(demo, "POST", "/v3/sign-flow/create-by-file", body)["signFlowId"]
        emit({"sent": flow, "to": phone, "next": f"co esign status {flow}{' --demo' if demo else ''}"})


def _day(milliseconds: Optional[int]) -> Optional[str]:
    return datetime.fromtimestamp(milliseconds / 1000).astimezone().isoformat(timespec="minutes") if milliseconds else None


@esign_app.command("status", epilog="Example: co esign status 1778abc701b7")
def status(flow: str = typer.Argument(..., help="Flow ID from send"), demo: bool = Demo):
    """Show whether a contract is signed, and by whom. Read-only."""
    found = _call(demo, "GET", f"/v3/sign-flow/{segment(flow)}/detail")
    signers = []
    for one in found.get("signers") or []:
        person = one.get("psnSigner") or {}
        name = person.get("psnName") or (one.get("orgSigner") or {}).get("orgName")
        signers.append({"name": name, "phone": (person.get("psnAccount") or {}).get("accountMobile"),
                        "signed": one.get("signStatus") == 2})
    state = found.get("signFlowStatus")
    emit({"status": FLOW.get(state, state), "said": found.get("signFlowDescription"),
          "title": (found.get("signFlowConfig") or {}).get("signFlowTitle"), "signers": signers,
          "started": _day(found.get("signFlowStartTime")), "finished": _day(found.get("signFlowFinishTime")),
          "expires": _day((found.get("signFlowConfig") or {}).get("signFlowExpireTime"))})
