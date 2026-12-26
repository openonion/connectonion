"""`co twilio hold`: a call that waits in a phone queue and rings you when a person answers (#4399).

The call runs as one flow in Twilio Studio, on the user's own account, so it needs no public address and goes on when
this computer sleeps. A recording cannot press a key: only a person who presses one is connected.
"""

import json
import re
from typing import Optional

import typer

from .api import ExperimentError, emit, mutation
from .twilio import _cost, _number, _phone, _twilio, twilio_app

FLOW = "co twilio hold"
ASK = ("Hello. This is an automated call for a person who is waiting to speak to you. If you are a person, please press "
       'any key now, and I will connect them.<break time="5s"/>')
THANKS = "Thank you. One moment, I am calling them now."
SORRY = "I am sorry, they did not pick up. They will have to call again. Thank you for your time. Goodbye."
ROUND = 15  # about how many seconds ASK takes, with its pause
MOST_ROUNDS = 99  # the most that one Studio widget repeats its message
LIVE = ("queued", "initiated", "ringing", "in-progress")
ENDED = {"busy": "the line was busy", "no-answer": "nobody answered the call", "failed": "the call failed",
         "canceled": "cancelled", "completed": "the call ended before anybody pressed a key"}
UNSURE = "The call may have started. Next: co twilio hold --status, before you start it again"


def _widget(kind: str, name: str, properties: dict, **events: Optional[str]) -> dict:
    return {"type": kind, "name": name, "properties": properties,
            "transitions": [{"event": event, "next": target} for event, target in events.items()]}


def _flow(me: str, keys: str, minutes: int) -> dict:
    """What Twilio does by itself: call, ask for a key until somebody presses one, then ring me and join the two calls."""
    voice = {"voice": "Polly.Joanna", "language": "en-US"}
    rounds = -(-minutes * 60 // ROUND)
    asks = [min(MOST_ROUNDS, rounds - done) for done in range(0, rounds, MOST_ROUNDS)]
    split = _widget("split-based-on", "picked_up", {"input": "{{widgets.connect.DialCallStatus}}"}, noMatch="sorry")
    split["transitions"].append({"event": "match", "next": None, "conditions": [{
        "friendly_name": "They talked", "type": "equal_to", "value": "completed",
        "arguments": ["{{widgets.connect.DialCallStatus}}"]}]})
    return {"description": "Made by co twilio hold", "initial_state": "Trigger", "flags": {"allow_concurrent_calls": False},
            "states": [
        _widget("trigger", "Trigger", {}, incomingMessage=None, incomingCall=None, incomingRequest="call"),
        _widget("make-outgoing-call-v2", "call", {
            "from": "{{flow.channel.address}}", "to": "{{contact.channel.address}}", "timeout": 60, "record": False,
            "send_digits": keys}, answered="ask_1", busy=None, noAnswer=None, failed=None),
        *(_widget("gather-input-on-call", f"ask_{at}", {**voice, "say": ASK, "loop": loop, "number_of_digits": 1, "timeout": 5},
                  keypress="thanks", timeout=f"ask_{at + 1}" if at < len(asks) else None)
          for at, loop in enumerate(asks, 1)),
        _widget("say-play", "thanks", {**voice, "say": THANKS, "loop": 1}, audioComplete="connect"),
        # Twilio adds 5 seconds to this timeout: 20 in all, shorter than most voicemail.
        _widget("connect-call-to", "connect", {"noun": "number", "to": me, "caller_id": "{{flow.channel.address}}",
                                               "timeout": 15, "record": False}, callCompleted="picked_up", hangup=None),
        split,
        _widget("say-play", "sorry", {**voice, "say": SORRY, "loop": 1}, audioComplete=None),
    ]}


def _saved_flow() -> Optional[str]:
    return next((one["sid"] for one in _twilio("api:studio:v2:flows:list", "--limit", "1000")
                 if one["friendlyName"] == FLOW), None)


def _latest(flow: Optional[str]) -> Optional[dict]:
    """The hold that runs now, or else the last one."""
    runs = _twilio("api:studio:v2:flows:executions:list", "--flow-sid", flow, "--limit", "1000") if flow else []
    return max(runs, key=lambda run: (run["status"] == "active", run["dateCreated"]), default=None)


def _calls(run: dict) -> tuple[Optional[dict], Optional[dict]]:
    """The call of this hold to the queue, and the call to the user that came out of it."""
    newest = _twilio("api:core:calls:list", "--to", run["contactChannelAddress"], "--limit", "1")
    if not newest or newest[0]["dateCreated"] < run["dateCreated"]:
        return None, None
    mine = _twilio("api:core:calls:list", "--parent-call-sid", newest[0]["sid"], "--limit", "1")
    return newest[0], mine[0] if mine else None


def _state(run: dict, call: Optional[dict], mine: Optional[dict]) -> str:
    if not call:
        return "starting" if run["status"] == "active" else "no call was made"
    if mine and call["status"] in LIVE:
        return {"in-progress": "you are talking", "completed": "you hung up"}.get(
            mine["status"], "ringing you" if mine["status"] in LIVE else "you did not pick up")
    if mine:
        return "a person answered and you talked" if mine["status"] == "completed" else "a person answered, and you did not pick up"
    if call["status"] in LIVE:
        return "waiting in the queue" if call["status"] == "in-progress" else "calling"
    return ENDED[call["status"]]


def _status() -> None:
    run = _latest(_saved_flow())
    if not run:
        emit({"state": "no hold yet", "next": "co twilio hold --help"})
        return
    call, mine = _calls(run)
    emit({"number": run["contactChannelAddress"], "state": _state(run, call, mine), "started": run["dateCreated"],
          "seconds": (call or {}).get("duration"), "cost": {"queue": _cost(call or {}), "you": _cost(mine or {})}})


def _cancel() -> None:
    flow = _saved_flow()
    run = _latest(flow)
    call = _calls(run)[0] if run else None
    waiting, live = run and run["status"] == "active", call and call["status"] in LIVE
    if waiting:
        _twilio("api:studio:v2:flows:executions:update", "--flow-sid", flow, "--sid", run["sid"], "--status", "ended",
                unknown="It may still be waiting. Next: co twilio hold --cancel")
    if live:
        _twilio("api:core:calls:update", "--sid", call["sid"], "--status", "completed",
                unknown="The call may still be running, and costs money. Next: co twilio hold --cancel")
    if not waiting and not live:
        emit({"cancelled": None, "note": "No call was waiting."})
        return
    note = "Hung up." if live else "Stopped before Twilio showed a call. One may still start: look at the status in a few seconds."
    emit({"cancelled": run["contactChannelAddress"], "note": note, "next": "co twilio hold --status"})


def _dialled(value: Optional[str], option: str) -> str:
    """A number as people write it, checked. Twilio reaches emergency services too, and nobody may wait there by machine."""
    plain = re.sub(r"[\s().-]", "", value or "")
    if 0 < len(plain.lstrip("+")) < 7:
        raise ExperimentError(f"{option} {value} is too short, and may be an emergency number. "
                              "Next: in an emergency, call from a phone yourself, now")
    return _phone(plain, option)


def _own_number() -> str:
    able = [one["phoneNumber"] for one in _twilio("api:core:incoming-phone-numbers:list", "--limit", "1000")
            if one["capabilities"]["voice"]]
    if len(able) != 1:
        raise ExperimentError(f"This account has {len(able)} numbers that can call. Next: " + (
            f"add --from {able[0]}, or another one from co twilio numbers" if able else
            "get a number that can call in the Twilio console"))
    return able[0]


def _per_minute(sender: str, to: str) -> tuple[Optional[float], str]:
    """Twilio's price for a minute of this call, in this account's currency. None when Twilio names none."""
    said = _twilio("api:pricing:v2:voice:numbers:fetch", "--destination-number", to, "--origination-number", sender)[0]
    prices = [float(one.get("currentPrice") or one.get("current_price")) for one in said["outboundCallPrices"] or []]
    return max(prices, default=None), (said["priceUnit"] or "").upper()


def _start(flow: Optional[str], definition: dict, sender: str, number: str) -> None:
    saved = ("--friendly-name", FLOW, "--status", "published", f"--definition={json.dumps(definition)}")
    if flow:
        _twilio("api:studio:v2:flows:update", "--sid", flow, *saved)
    else:
        flow = _twilio("api:studio:v2:flows:create", *saved)[0]["sid"]
    _twilio("api:studio:v2:flows:executions:create", "--flow-sid", flow, f"--to={number}", f"--from={sender}", unknown=UNSURE)
    emit({"calling": number, "status": "co twilio hold --status", "stop": "co twilio hold --cancel",
          "note": "Twilio does the waiting, so this computer may sleep. Keep the user's phone near."})


@twilio_app.command("hold", epilog='Example: co twilio hold "+61 2 5550 0100" --call-me "+61 400 000 000" --yes')
def hold(
    number: Optional[str] = typer.Argument(None, help="The line to wait on, with + and the country code"),
    me: Optional[str] = typer.Option(None, "--call-me", help="Your own phone, rung when a person answers"),
    sender: Optional[str] = typer.Option(None, "--from", help="Your Twilio number; not needed when you have one"),
    keys: str = typer.Option("", "--keys", help="Keys for the phone menu, sent once after the answer; w waits half a second, as in wwww1ww2"),
    longest: int = typer.Option(60, "--longest", min=1, max=180, help="About how many minutes to wait before giving up"),
    status: bool = typer.Option(False, "--status", help="Show how the call stands, or how the last one ended"),
    cancel: bool = typer.Option(False, "--cancel", help="Hang up and stop waiting, also when you are talking"),
    yes: bool = typer.Option(False, "--yes", help="Call; otherwise preview"),
):
    """Starts a call that waits in a phone queue and rings you when a person answers, only with --yes; costs money per minute.

    It says that it is automated and asks for a key; whoever presses one is connected to you. Google's Pixel phones can hold too.
    """
    if status + cancel + bool(number) != 1:
        raise ExperimentError("Give a number, --status or --cancel, one of them. Next: co twilio hold --help")
    if status or cancel:
        return _status() if status else _cancel()
    if not me:
        raise ExperimentError("Whom to ring when a person answers? Next: add --call-me with your own phone number")
    number, me = _dialled(number, "The number"), _dialled(me, "--call-me")
    if number == me or not re.fullmatch(r"[0-9*#wW]{0,32}", keys):
        raise ExperimentError("--call-me is the queue's own number. Next: give your own phone" if number == me else
                              "--keys takes up to 32 of 0-9 * # w. Next: write it such as wwww1ww2")
    sender = _dialled(sender, "--from") if sender else _own_number()
    flow = _saved_flow()
    run = _latest(flow)
    if run and run["status"] == "active":
        raise ExperimentError(f"A call to {_number(run['contactChannelAddress'], False)} is waiting already. "
                              "Next: co twilio hold --status, or --cancel")
    price, unit = _per_minute(sender, number)
    mine, _ = _per_minute(sender, me)
    body = {"wait_on": number, "ring": me, "from": sender, "keys": keys, "give_up_after_minutes": longest,
            "price_per_minute": {"queue": price, "you, added while you talk": mine, "currency": unit},
            "waiting_costs_at_most": None if price is None else round(price * longest, 2), "it_says": ASK.split("<")[0]}
    note = ("This calls a real line, and Twilio charges by the minute. Nothing is recorded. Stop it with co twilio hold --cancel. "
            "Whoever answers must press a key, and some may hang up instead.")
    if mutation(yes, "Wait in a phone queue", body, note=note):
        _start(flow, _flow(me, keys, longest), sender, number)
