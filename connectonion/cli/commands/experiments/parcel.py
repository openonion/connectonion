"""Parcels in China (#4261), through kd100, the command line Kuaidi100 (快递100) publishes for agents.

https://www.npmjs.com/package/@kuaidi100-user/cli. It states no licence, so the user installs it and co ships none of it.
"""

import json
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, emit, group

INSTALL = "npm install -g @kuaidi100-user/cli"
SIGN_IN = "kd100 auth login --open"
SECONDS = 90  # kd100 gives each request 30 seconds, and may send three: the question, a new token, the question again
# https://kuaidi100.apifox.cn/apidoc/project-514987/api-8562559
STATES = {"0": "on its way", "1": "picked up", "2": "problem", "3": "delivered", "4": "returned to the sender",
          "5": "out for delivery", "6": "on its way back to the sender", "7": "handed to another carrier",
          "8": "in customs", "14": "refused by the receiver"}

parcel_app = group(
    "parcel",
    "Parcels in China: where one is, and what carriers charge, from Kuaidi100 (快递100).",
    f"{INSTALL} (Node.js 14 or later). price needs no sign-in; track needs {SIGN_IN}, where a person signs in on "
    "Kuaidi100's page",
    "price 深圳市 北京市 --weight 0.5",
    writes="Read-only: it never sends a parcel.",
)


def _program() -> list:
    found = shutil.which("kd100")
    if not found:
        raise ExperimentError(f"Kuaidi100's command line, kd100, is not installed. Next: {INSTALL}")
    if not found.lower().endswith((".cmd", ".bat")):
        return [found]
    script = Path(found).parent / "node_modules/@kuaidi100-user/cli/dist/index.js"  # past cmd.exe, which reads & and %
    node = shutil.which("node")
    if not node or not script.is_file():
        raise ExperimentError(f"Cannot find Node.js and kd100 together. Next: {INSTALL}")
    return [node, str(script)]


def _answer(output: str) -> dict:
    """kd100 prints one JSON object, on stderr after any warnings when it failed."""
    try:
        found = json.loads(output[output.index("{"):])
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def _kd100(*args: str):
    try:
        done = subprocess.run([*_program(), *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=SECONDS,
                              encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        raise ExperimentError(f"No answer from kd100 in {SECONDS} seconds. Next: run the same command again") from None
    if done.returncode == 0:
        return _answer(done.stdout).get("data")
    failed = _answer(done.stderr)
    if failed.get("keyRequired") and "auth login" in str(failed.get("message")):
        raise ExperimentError(f"kd100 is not signed in. Next: {SIGN_IN}, and a person signs in on the page it opens")
    if failed.get("status") in (401, 403):  # a plain login says "already signed in" and keeps the refused one
        raise ExperimentError(f"Kuaidi100 refused the saved sign-in. Next: kd100 auth logout, then {SIGN_IN}")
    said = failed.get("message") or done.stderr.strip()[-300:] or f"exit code {done.returncode}"
    raise ExperimentError(f"Kuaidi100 did not answer this: {said}. Next: check the input, then try again in a minute")


def _rows(answer, *command: str) -> list:
    if not isinstance(answer, list) or not all(isinstance(row, dict) for row in answer):
        raise ExperimentError("kd100 answered in a shape this command does not know. Next: read it yourself with "
                              f"kd100 {' '.join(command)}")
    return answer


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _place(value: str) -> str:
    if not re.fullmatch(r"\w[\w ·'-]*", value):
        raise ExperimentError(f"{value!r} is not a city name. Next: give it like 深圳市")
    return value


def _cost(row: dict) -> float:
    try:
        return float(row.get("totalprice"))
    except (TypeError, ValueError):
        return float("inf")


@parcel_app.command("price", epilog="Example: co parcel price 深圳市 北京市 --weight 0.5")
def price(
    sender: str = typer.Argument(..., metavar="FROM", help="City it leaves from, such as 深圳市"),
    receiver: str = typer.Argument(..., metavar="TO", help="City it goes to, such as 北京市"),
    weight: float = typer.Option(1.0, min=0.01, max=1000, help="Weight in kilograms"),
):
    """List what each carrier charges in yuan and when it would arrive, cheapest first. Needs no sign-in. Read-only."""
    command = ("companies", _place(sender), _place(receiver), str(weight))
    rows = _rows(_kd100(*command), *command)
    if not rows:
        raise ExperimentError(f"No carrier offered a price from {sender} to {receiver}. Next: write both cities in "
                              "Chinese with 市 at the end, such as 深圳市")
    carriers = [{"name": row.get("name"), "carrier": row.get("com"), "price_yuan": row.get("totalprice"),
                 "arrives": row.get("arriveTipsDate"), "price_note": row.get("priceInfo")}
                for row in sorted(rows, key=_cost)]
    emit({"read_at": _now(), "from": sender, "to": receiver, "weight_kg": weight, "carriers": carriers,
          "source": "Kuaidi100. The carrier weighs the parcel again, so the final price can differ."})


@parcel_app.command("track", epilog="Example: co parcel track SF1234567890 --carrier shunfeng")
def track(
    number: str = typer.Argument(..., help="Tracking number, such as SF1234567890"),
    carrier: Optional[str] = typer.Option(None, help="Carrier code when Kuaidi100 guesses wrong: shunfeng is SF "
                                                     "Express, and price shows more"),
):
    """Show every step of a parcel you send or receive so far. The steps say where a person gets their mail, so do not pass them on. Read-only."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{4,39}", number):
        raise ExperimentError(f"{number!r} is not a tracking number: those are letters, digits and dashes")
    if carrier and not re.fullmatch(r"[a-z][a-z0-9_]*", carrier):
        raise ExperimentError(f"{carrier!r} is not a carrier code. Next: use the carrier field of co parcel price")
    command = ("order", "track", number, *(("--com", carrier) if carrier else ()))
    found = _kd100(*command)
    known = found if isinstance(found, dict) else {}
    steps = _rows(known.get("data") if known else found, *command)
    if not steps:
        raise ExperimentError(_nothing(number, carrier))
    state = str(known.get("state", ""))
    emit({"read_at": _now(), "number": known.get("nu") or number, "carrier": known.get("com") or carrier,
          "state": STATES.get(state, state or None),
          "steps": [{"time": step.get("time"), "what": step.get("context")} for step in steps], "source": "Kuaidi100"})


def _nothing(number: str, carrier: Optional[str]) -> str:
    why = f"No steps for {number}. It may not be picked up yet, be too old, or the number or carrier is wrong."
    if number.upper().startswith("SF") or carrier == "shunfeng":
        return (f"{why} SF Express also asks for the last four digits of the sender's or receiver's phone, and kd100 "
                "has no way to give them. Next: look in SF Express's or Kuaidi100's own app")
    return f"{why} Next: check the number, and add --carrier <code>; co parcel price shows the codes"
