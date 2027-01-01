"""One printed postcard through Lob's print and mail API (#4279). The test key renders it, the live key prints it."""

import hashlib
import html
import io
import json
import math
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import httpx
import typer

from .api import ExperimentError, emit, group, json_file, key, mutation, request, segment

postcard_app = group(
    "postcard",
    "Postcard: send one real, printed card by post.",
    "save LOB_TEST_KEY (test_...) and LOB_LIVE_KEY (live_...) from dashboard.lob.com, Settings, API Keys, with "
    "co env set --secret. Your Lob account pays for each card; lob.com/pricing has today's price",
    'send --front beach.jpg --message "Thank you!" --to ada.json',
    writes="Sends and cancels only with --yes; a preview prints nothing on paper and is free.",
)

LOB = "https://api.lob.com/v1/postcards"
ASSETS = "lob-assets.com"
CARD = (1875, 1275)  # 6.25 x 4.25 inches at 300 dpi: Lob's 4x6 card with the edge that is cut off
SIZES = [(13, 22, 14), (10, 28, 18)]  # text size in points, average letters in a line, lines that fit beside the address
MAX_PDF = 30_000_000
RENDER_SECONDS = 60
FIELDS = {"name": 40, "company": 40, "address_line1": 64, "address_line2": 64, "address_city": 200, "address_state": 200,
          "address_zip": 40, "address_country": 2}
# The address and stamp take the right side of the back, from 2.69 inches on. The message keeps to the left of it.
BACK = """<html><body style="margin:0;width:6.25in;height:4.25in;position:relative"><div style="position:absolute;left:.3in;
top:.3in;width:2.25in;font:{size}pt/1.35 Helvetica,Arial,sans-serif;overflow-wrap:break-word">{text}</div></body></html>"""

Card = typer.Argument(..., help="Card ID from send, psc_...")


def _lob(kind: str, path: str = "", **kwargs) -> dict:
    """kind is test or live. A key of the other kind stops here: a live key in the test place would print."""
    name = f"LOB_{kind.upper()}_KEY"
    secret = key(name)
    if not secret.startswith(f"{kind}_"):
        raise ExperimentError(f"{name} must start with {kind}_. Next: co env set {name} <key> --secret")
    answer = request(LOB + path, auth=(secret, ""), **kwargs)
    if not isinstance(answer, dict) or "id" not in answer:
        raise ExperimentError("Lob's answer has no card in it. Next: look at dashboard.lob.com before you repeat this")
    return answer


def _address(path: str) -> dict:
    address = json_file(path)
    if not isinstance(address, dict) or not set(address) <= set(FIELDS):
        raise ExperimentError(f"{path} must be a JSON object with these names: {', '.join(FIELDS)}.")
    address = {name: str(value).strip() for name, value in address.items() if value}
    needed = ["address_line1", "address_city", "address_country"]
    if address.get("address_country") == "US":
        needed += ["address_state", "address_zip"]
    missing = [name for name in needed if name not in address] + (
        [] if "name" in address or "company" in address else ["name"])
    if missing:
        raise ExperimentError(f"{path} has no {', '.join(missing)}. Next: add it; address_country is two letters, like AU")
    for name, most in FIELDS.items():
        if len(address.get(name, "")) > most:
            raise ExperimentError(f"{path}: {name} is longer than the {most} characters that Lob prints.")
    if not address["address_country"].isalpha() or not address["address_country"].isupper():
        raise ExperimentError(f"{path}: address_country must be two capital letters, such as US, AU or CN.")
    return address


def _front(path: str) -> tuple:
    """The photo as a print-size JPEG, and what was done to it."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        photo = ImageOps.exif_transpose(Image.open(Path(path).expanduser()))
        colours = photo.info.get("icc_profile") if photo.mode == "RGB" else None
        photo = photo.convert("RGB")
    except FileNotFoundError:
        raise ExperimentError(f"--front {path}: no such file. Next: check the path")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ExperimentError(f"--front {path} is no picture that can be read here. Next: save it as a JPG or PNG")
    turned = photo.height > photo.width
    photo = photo.rotate(90, expand=True) if turned else photo
    if photo.width < CARD[0] / 2 or photo.height < CARD[1] / 2:
        raise ExperimentError(f"--front {path} is too small to print sharply; it needs {CARD[0]} x {CARD[1]} pixels.")
    kept = min(photo.width / CARD[0], photo.height / CARD[1])
    lost = round(100 - 100 * (CARD[0] * kept * CARD[1] * kept) / (photo.width * photo.height))
    picture = io.BytesIO()
    ImageOps.fit(photo, CARD).save(picture, "JPEG", quality=92, dpi=(300, 300), icc_profile=colours)
    return picture.getvalue(), {"turned_on_its_side": turned, "cut_off_at_the_edges": f"{lost}%",
                                "sharp": kept >= 1}


def _lines(message: str, letters: int) -> int:
    """How many printed lines the message takes. Capitals and Chinese characters are about two letters wide."""
    wide = lambda one: 2 if one.isupper() or unicodedata.east_asian_width(one) in "WF" else 1  # noqa: E731
    return sum(max(1, math.ceil(sum(map(wide, line)) / letters)) for line in message.splitlines())


def _back(message: str) -> str:
    message = message.strip()
    size = next((points for points, letters, most in SIZES if _lines(message, letters) <= most), None)
    if not message or not size:
        raise ExperimentError("--message must have some text, and at most about 450 letters or 200 Chinese characters: "
                              "the address takes the other half of the card. Next: shorten it")
    return BACK.format(size=size, text="<br>".join(html.escape(line) for line in message.splitlines()))


def _make(kind: str, front: bytes, back: str, to: dict, sender: Optional[dict]) -> dict:
    """Ask Lob for the card. The same card asked for twice within 24 hours is made once, thanks to the key."""
    form = {f"to[{name}]": value for name, value in to.items()}
    form |= {f"from[{name}]": value for name, value in (sender or {}).items()}
    form |= {"back": back, "size": "4x6", "use_type": "operational"}
    same = hashlib.sha256(front + json.dumps(form, sort_keys=True).encode()).hexdigest()
    try:
        return _lob(kind, method="POST", form=form, files={"front": ("front.jpg", front, "image/jpeg")},
                    headers={"Idempotency-Key": same}, timeout=90)
    except httpx.HTTPError:
        raise ExperimentError("No answer from Lob. Next: repeat the same command; within 24 hours Lob makes one card "
                              "for it, however often it is asked")


def _rendered(card: dict) -> dict:
    until = time.monotonic() + RENDER_SECONDS
    while card.get("status") == "processed":
        if time.monotonic() > until:
            raise ExperimentError("Lob is still drawing the card. Next: run the same command again in a minute")
        time.sleep(2)
        card = _lob("test", f"/{segment(card['id'])}")
    if card.get("status") == "failed":
        why = card.get("failure_reason") or {}
        raise ExperimentError(f"Lob could not draw the card: {why.get('failure_reason')}. Next: {why.get('remediation')}")
    return card


def _save_pdf(url: str, out: Path) -> None:
    """Both sides as Lob would print them. The link comes from Lob's answer and may only lead to Lob's own files."""
    parsed = urlparse(url or "")
    if parsed.scheme != "https" or parsed.hostname != ASSETS:
        raise ExperimentError("Lob's answer has no link to the drawn card.")
    pdf = b""
    with httpx.stream("GET", url, timeout=60) as answer:
        for part in answer.iter_bytes():
            pdf += part
            if len(pdf) > MAX_PDF:
                break
    if not answer.is_success or not pdf.startswith(b"%PDF") or len(pdf) > MAX_PDF:
        raise ExperimentError("Lob's drawing of the card did not arrive. Next: run the same command again")
    out.write_bytes(pdf)


@postcard_app.command("send", epilog='Example: co postcard send --front beach.jpg --message "Hello!" --to ada.json --yes')
def send(
    front: str = typer.Option(..., help="Photo for the picture side, JPG or PNG"),
    message: str = typer.Option(..., help="Text for the other side, up to about 450 letters or 200 Chinese characters"),
    to: str = typer.Option(..., help="JSON file with name, address_line1, address_city, address_state, address_zip and "
                            "address_country"),
    sender: Optional[str] = typer.Option(None, "--from", help="Return address, same shape; must be in the US, and is "
                                         "needed when the card leaves the US"),
    out: Path = typer.Option(Path("postcard.pdf"), help="Where the preview saves both sides, as a PDF"),
    yes: bool = typer.Option(False, "--yes", help="Print and post the card, and pay for it. Without it: a free preview"),
):
    """Sends one printed card by post with --yes, and Lob charges for it. Without it, saves both sides to look at."""
    if out.suffix.lower() != ".pdf":
        raise ExperimentError("--out must end in .pdf")
    address, back_address = _address(to), _address(sender) if sender else None
    if (back_address or {}).get("address_country", "US") != "US" or (address["address_country"] != "US" and not sender):
        raise ExperimentError("Lob posts from the US: a card to another country needs --from with a return address in "
                              "the US. Next: ask whose US address to print, or use a card service near the person")
    picture, photo = _front(front)
    card = _make("live" if yes else "test", picture, _back(message), address, back_address)
    if not yes:
        _save_pdf(_rendered(card).get("url"), out)
    shown = {"to": card.get("to"), "message": message, "photo": photo,
             "arrives_about": card.get("expected_delivery_date")}
    if mutation(yes, "Print and post this card", {**shown, "both_sides": str(out)}, note="Look at both sides first. Lob's "
                "account pays; its API tells no price, lob.com/pricing does, and abroad costs more. A new account can cancel "
                "for 4 hours, then the card is printed."):
        emit({"id": card["id"], **shown, "cancel_before": card.get("send_date"),
              **({"note": "This card was cancelled. The same one can be ordered again 24 hours after the first order, "
                          "or now with another message."} if card.get("deleted") else {}),
              "next": f"co postcard status {card['id']}"})


@postcard_app.command("status", epilog="Example: co postcard status psc_5c002b86ce47537a")
def status(card_id: str = Card):
    """Show where a posted card is, and until when it can be cancelled. Read-only."""
    card = _lob("live", f"/{segment(card_id)}")
    ends = card.get("send_date")
    open_still = bool(ends) and datetime.fromisoformat(ends) > datetime.now(timezone.utc) and not card.get("deleted")
    names = ("id", "status", "failure_reason", "to", "expected_delivery_date", "deleted", "tracking_events")
    emit({**{name: card.get(name) for name in names}, "cancel_before": ends, "can_be_cancelled": open_still})


@postcard_app.command("cancel", epilog="Example: co postcard cancel psc_5c002b86ce47537a --yes")
def cancel(card_id: str = Card, yes: bool = typer.Option(False, "--yes", help="Cancel it. Without it, only a preview")):
    """Stops a card that is not printed yet, with --yes. It then costs nothing."""
    if not mutation(yes, "Cancel this card", {"id": card_id}, note="It will not be printed or charged."):
        return
    try:
        _lob("live", f"/{segment(card_id)}", method="DELETE")
    except ExperimentError as error:
        if error.status not in (409, 422):
            raise
        raise ExperimentError(f"{error}\nA card can be cancelled only until its cancel_before time; after that it is at "
                              f"the printer. See co postcard status {card_id}", status=error.status)
    emit({"id": card_id, "cancelled": True})
