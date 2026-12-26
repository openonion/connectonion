"""Messages between smart devices (#4317), over MQTT: a broker passes on what each one says about a named topic."""

import base64
import queue
import ssl
import sys
import time
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import typer

from .api import ExperimentError, at_home, emit, group, key, mutation

mqtt_app = group(
    "mqtt",
    "MQTT: hear what sensors, plugs and home-made gadgets say, and send them a message.",
    "pip install 'connectonion\\[mqtt]', then co env set MQTT_URL <mqtts://broker.example.com, or mqtt://192.168.1.20 "
    "at home>. If the broker wants a login: MQTT_USERNAME, and MQTT_PASSWORD with --secret. For a broker with a "
    "certificate of its own: MQTT_CA_FILE",
    "topics --seconds 30",
    writes="Sending previews until --yes; everything else is Read-only.",
)

TOPIC = typer.Argument(..., help="One exact topic from co mqtt topics, such as greenhouse/temperature")
SILENT = ("The broker does not say why: nothing was sent in that time, the topic is spelled another way, or this login "
          "may not read it. ")
MOST = 500  # topics listed at once


def _broker() -> tuple:
    """(host, port, encrypted) from MQTT_URL. Unencrypted only at home, so a login never crosses the internet in the clear."""
    address = key("MQTT_URL")
    parsed = urlparse(address)
    try:
        port = parsed.port
    except ValueError:  # letters, or a number above 65535
        port = 0
    if port == 0 or parsed.scheme not in ("mqtt", "mqtts") or not parsed.hostname or parsed.username or parsed.path.strip("/"):
        raise ExperimentError("MQTT_URL must look like mqtts://broker.example.com or mqtt://192.168.1.20:1883, without a "
                              "login. Next: co env set MQTT_URL <address>")
    safe = parsed.scheme == "mqtts"
    if not safe and not at_home(parsed.hostname):
        raise ExperimentError("MQTT_URL is a public address, so it must start with mqtts://. "
                              "Next: co env set MQTT_URL mqtts://<address>")
    return parsed.hostname, port or (8883 if safe else 1883), safe


def _trust(file: Optional[str]):
    if file and not Path(file).expanduser().is_file():
        raise ExperimentError(f"MQTT_CA_FILE: there is no file {file}. Next: co env set MQTT_CA_FILE <path>")
    context = ssl.create_default_context(cafile=str(Path(file).expanduser()) if file else None)
    if file:  # Python 3.13 turns away the plain certificates most home guides make; names and signatures are still checked
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return context


def _client(heard: queue.Queue):
    """A connected client. Everything it hears goes into heard; paho connects again by itself after a break."""
    from ....environment import setting

    host, port, safe = _broker()
    try:
        from paho.mqtt import client as paho
    except ImportError:
        raise ExperimentError("Talking to a broker needs one small package. Next: pip install 'connectonion[mqtt]'") from None
    client = paho.Client(paho.CallbackAPIVersion.VERSION2, protocol=paho.MQTTv5)  # 5 is the first that gives reasons
    if setting("MQTT_USERNAME"):
        client.username_pw_set(setting("MQTT_USERNAME"), setting("MQTT_PASSWORD"))
    client.reconnect_delay_set(1, 10)
    client.on_connect = lambda _client, _data, _flags, reason, _more: heard.put(("connected", reason))
    client.on_disconnect = lambda _client, _data, _flags, reason, _more: heard.put(("lost", reason))
    client.on_subscribe = lambda _client, _data, _id, reasons, _more: heard.put(("subscribed", reasons[0]))
    client.on_publish = lambda _client, _data, _id, reason, _more: heard.put(("sent", reason))
    client.on_message = lambda _client, _data, message: heard.put(("message", message))
    if safe:
        client.tls_set_context(_trust(setting("MQTT_CA_FILE")))
    _dial(client, host, port)
    client.loop_start()
    return client


def _dial(client, host: str, port: int) -> None:
    try:
        client.connect(host, port, keepalive=20)
    except ssl.SSLCertVerificationError as error:
        raise ExperimentError(f"The certificate of {host} is not trusted: {error.verify_message}. If the broker has its own "
                              "authority, save its certificate file. Next: co env set MQTT_CA_FILE <path>") from None
    except OSError as error:
        raise ExperimentError(f"No broker answers at {host}, port {port}: {error}. Check that it is on and that mqtt:// or "
                              "mqtts:// is right. Next: co env set MQTT_URL <address>") from None


def _refused(reason=None) -> ExperimentError:
    if reason is None:
        return ExperimentError("Something answered and hung up at once, which a broker does when mqtt:// is used where it wants "
                               "mqtts://. Next: co env set MQTT_URL <address>")
    if str(reason) == "Unsupported protocol version":
        return ExperimentError("The broker is older than MQTT 5. Next: update it, for Mosquitto to 1.6 or later")
    return ExperimentError(f"The broker refused the login: {reason}. Next: co env set MQTT_USERNAME <name> and "
                           "co env set MQTT_PASSWORD <password> --secret")


def _hear(wanted: str, seconds: float):
    """Each message on the wanted topics, and None every quarter second, until the time is up."""
    heard, end, connected = queue.Queue(), time.monotonic() + seconds, False
    client = _client(heard)
    try:
        while time.monotonic() < end:
            try:
                kind, what = heard.get(timeout=0.25)
            except queue.Empty:
                yield None
                continue
            if kind == "message":
                yield what
            elif what.is_failure and kind == "connected":
                raise _refused(what)
            elif what.is_failure and kind == "subscribed":
                raise ExperimentError(f"The broker does not let this login read {wanted}: {what}. Next: co mqtt topics")
            elif kind == "connected":  # also after a break: a new connection has to ask again
                connected = True
                client.subscribe(wanted, qos=1)
            elif kind == "lost" and not connected:
                raise _refused()
            elif kind == "lost":
                typer.echo("The connection to the broker was lost; connecting again.", err=True)
    finally:
        client.disconnect()
        client.loop_stop()


def _said(message, most: int = None) -> dict:
    """What a device sent. kept means the broker held it from before, and it does not say since when."""
    try:
        name, text = "value", message.payload.decode("utf-8")
    except UnicodeDecodeError:
        name, text = "base64", base64.b64encode(message.payload).decode()
    value = {name: text[:most], "cut_from_bytes": len(message.payload)} if most and len(text) > most else {name: text}
    return {"topic": message.topic, **value, "kept": bool(message.retain)}


def _exact(topic: str) -> str:
    if not topic or "+" in topic or "#" in topic:
        raise ExperimentError(f"{topic} is not one exact topic. Next: co mqtt topics")
    return topic


@mqtt_app.command("topics", epilog='Example: co mqtt topics --seconds 30  |  co mqtt topics "greenhouse/#"')
def mqtt_topics(under: str = typer.Argument("#", help="Only these, such as greenhouse/#; # stands for everything below"),
                seconds: int = typer.Option(10, min=1, max=3600, help="How long to listen")):
    """Listen for a while and list each topic that said something, with its last value and how often it spoke. Read-only."""
    found = {}
    for message in _hear(under, seconds):
        if message and (message.topic in found or len(found) < MOST):
            count = found.get(message.topic, {}).get("messages", 0) + (not message.retain)
            found[message.topic] = {**_said(message, 200), "messages": count}
    if not found:
        raise ExperimentError(f"Nothing was heard on {under} in {seconds} seconds. {SILENT}Next: co mqtt topics --seconds 60")
    emit([found[topic] for topic in sorted(found)])
    if len(found) == MOST:
        typer.echo(f"There may be more than {MOST} topics. Next: name a part of them, such as greenhouse/#", err=True)


@mqtt_app.command("read", epilog="Example: co mqtt read greenhouse/temperature --wait 60")
def mqtt_read(topic: str = TOPIC, wait: int = typer.Option(10, min=1, max=3600, help="Seconds to wait if the broker keeps no last value")):
    """Read a topic's last value if the broker keeps one, or wait for the next. Read-only. kept true means the value is from before, maybe long before."""
    for message in _hear(_exact(topic), wait):
        if message:
            emit(_said(message))
            return
    raise ExperimentError(f"The broker keeps no last value for {topic}, and none came in {wait} seconds. {SILENT}"
                          f"Next: co mqtt read {topic} --wait 60")


@mqtt_app.command("watch", epilog='Example: co mqtt watch "greenhouse/#" --every 60  |  co mqtt watch hall/doorbell --repeats --count 1')
def mqtt_watch(
    wanted: str = typer.Argument(..., help="A topic, or several: greenhouse/# is everything below, home/+/door is one level"),
    seconds: int = typer.Option(60, min=1, max=86400, help="How long to watch"),
    count: Optional[int] = typer.Option(None, min=1, help="Stop after this many changes; 1 waits for the next one"),
    every: int = typer.Option(0, min=0, max=3600, help="At most one line for each topic in this many seconds, with the newest value"),
    repeats: bool = typer.Option(False, "--repeats", help="Also print a message equal to the last one, for a button that always sends the same word"),
):
    """Print a line of JSON for each topic whose value changes, until the time or the count is up. Read-only. A line with change false is the value from before you started."""
    shown, waiting, due, changes = {}, {}, {}, 0
    for message in _hear(wanted, seconds):
        if message and shown.get(message.topic) == message.payload and (message.retain or not repeats):
            waiting.pop(message.topic, None)  # the same again, or back to what was printed
        elif message:
            waiting[message.topic] = message
        for topic in [topic for topic in waiting if due.get(topic, 0) <= time.monotonic()]:
            new = waiting.pop(topic)
            change = topic in shown or not new.retain  # else it is the value from before the start
            shown[topic], due[topic], changes = new.payload, time.monotonic() + every, changes + change
            _line(new, change)
            if count and changes >= count:
                return
    for new in waiting.values():
        _line(new, True)
    if not changes and not waiting:
        typer.echo(f"No change in {seconds} seconds. {'' if shown else SILENT}Next: co mqtt topics --seconds 60", err=True)


def _line(message, change: bool) -> None:
    emit({**_said(message), "change": change})
    sys.stdout.flush()


@mqtt_app.command("send", epilog='Example: co mqtt send lamp/desk/set "on" --yes')
def mqtt_send(topic: str = typer.Argument(..., help="One exact topic, such as lamp/desk/set"),
              text: str = typer.Argument(..., help="The message, in the words the device expects. Put -- before one that starts with a minus, "
                                                "as the last thing: --yes -- -5"),
              keep: bool = typer.Option(False, "--keep", help="The broker also gives it to every device that connects later"),
              yes: bool = typer.Option(False, help="Send it; otherwise preview")):
    """Send one message to a topic, such as switching a lamp on. Sends it only with --yes; otherwise previews. The same call can open a door or start a pump."""
    note = ("Whatever listens to this topic acts at once, and its name is the only clue to what that is: a lamp, a lock, a "
            "pump. It cannot be taken back; undo it by sending the opposite.")
    if keep:
        note += (" The broker keeps it for devices that connect later, until the next kept message replaces it. An empty "
                 "text with --keep removes it.")
    if not mutation(yes, "Send an MQTT message", {"topic": _exact(topic), "text": text, "keep": keep}, note=note):
        return
    heard = queue.Queue()
    client = _client(heard)
    try:
        connected = _answer(heard, "connected")
        if connected.is_failure:
            raise _refused(connected)
        client.publish(topic, text, qos=1, retain=keep)
        reason = _answer(heard, "sent")
    finally:
        client.disconnect()
        client.loop_stop()
    if reason.is_failure:
        raise ExperimentError(f"The broker did not accept a message to {topic}: {reason}. Next: ask whoever runs the broker "
                              f"to let this login write to it")
    nobody = {"nobody_listens": True, "note": "No connected device listens to this topic, so nothing acted on it now. Check "
              "its spelling with co mqtt topics."} if str(reason) == "No matching subscribers" else {}
    emit({"sent": topic, "text": text, "kept": keep and bool(text), **nobody})


def _answer(heard: queue.Queue, wanted: str):
    try:
        while True:
            kind, what = heard.get(timeout=15)
            if kind == wanted:
                return what
            if (kind, wanted) == ("lost", "connected"):
                raise _refused()
    except queue.Empty:
        raise ExperimentError("The broker stopped answering. The message may still have arrived. "
                              "Next: co mqtt topics") from None
