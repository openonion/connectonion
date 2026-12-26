"""The radio side of co mesh (#4283).

mesh.py hands this file's text to the Python that has the meshtastic package, which the user installed. It never needs
ConnectOnion. One line of JSON comes in, lines of JSON go out.

A radio serves one program at a time, keeps messages while no program is there, and gives them to the next one that
connects, whatever that one wants. So every request also passes on the messages that came with it. And every
connection ends with a goodbye: a radio whose program just vanished hands the next messages to nobody.
"""

import json
import os
import sys
import threading
import time

SETTLE = 1.0  # seconds without a new message before the waiting ones count as all there


class Radio:
    def __init__(self, where):
        from pubsub import pub
        self.heard, self.answers, self.last, self.over = [], [], time.monotonic(), False
        pub.subscribe(self.on_text, "meshtastic.receive.text")
        if where.startswith("ble:"):
            from meshtastic.ble_interface import BLEInterface
            self.link = BLEInterface(where[4:] or None)
        elif where == "usb" or where.startswith("/dev/") or where.upper().startswith("COM"):
            from meshtastic.serial_interface import SerialInterface
            self.link = SerialInterface(None if where == "usb" else where)
            if not self.link.devPath:
                sys.exit("No Meshtastic radio is plugged in by USB.")
        else:
            from meshtastic.tcp_interface import TCPInterface
            host, _, port = where.partition(":")
            self.link = TCPInterface(host, portNumber=int(port or 4403))
        self.me = self.link.myInfo.my_node_num

    def on_text(self, packet, interface):
        sender = (interface.nodesByNum or {}).get(packet["from"], {}).get("user", {})
        hops = packet.get("hopStart", 0) - packet.get("hopLimit", 0)
        self.last = time.monotonic()
        self.heard.append({
            "id": packet["id"], "from": f"!{packet['from']:08x}", "name": sender.get("longName"),
            "to": "everyone" if packet["to"] == 0xFFFFFFFF else "you", "channel": packet.get("channel", 0),
            "text": packet["decoded"].get("text", "[not readable as text]"),
            "hops": max(0, hops), "snr_db": packet.get("rxSnr")})

    def nodes(self):
        found = []
        for number, node in self.link.nodesByNum.items():
            user, metrics = node.get("user", {}), node.get("deviceMetrics", {})
            heard = node.get("lastHeard")
            found.append({
                "id": f"!{number:08x}", "name": user.get("longName"), "this_radio": number == self.me,
                "hops": node.get("hopsAway"), "snr_db": node.get("snr"), "battery_percent": metrics.get("batteryLevel"),
                "heard_seconds_ago": max(0, round(time.time() - heard)) if heard else None})
        return found

    def send(self, text, to, channel, seconds):
        """Sent, and what came back. A radio repeats an unconfirmed message a few times by itself."""
        if not self.link.localNode.localConfig.lora.region:
            sys.exit("The radio's region is not set, so it must not send. A person sets it in the Meshtastic app.")
        def answered(packet):
            self.answers.append((packet["from"], packet["decoded"]["routing"]["errorReason"]))

        packet = self.link.sendData(text.encode(), to, wantAck=True, channelIndex=channel, onResponse=answered,
                                    onResponseAckPermitted=True, portNum=1)  # 1: a text message
        until = time.monotonic() + seconds
        while time.monotonic() < until and not self.answers:
            time.sleep(0.1)
        sender, problem = self.answers[0] if self.answers else (None, "TIMEOUT")
        return {"id": packet.id, "problem": problem, "by_other_radio": sender not in (None, self.me)}

    def receive(self, seconds):
        """Until a message is there and no more follow it, or the time is up."""
        until = time.monotonic() + seconds
        while time.monotonic() < until and not self.over and (not self.heard or time.monotonic() - self.last < SETTLE):
            self.still_there()
            time.sleep(0.1)

    def listen(self, seconds):
        """Pass messages on as they come, until the time is up."""
        until = time.monotonic() + seconds
        while time.monotonic() < until and not self.over:
            self.still_there()
            time.sleep(0.1)
            self.flush()

    def still_there(self):
        """Silence must not look like a quiet mesh when the radio was unplugged or switched off."""
        if not self.link.isConnected.is_set():
            sys.exit("The connection to the radio was lost.")

    def watch_stdin(self):
        """The other end closes it to ask for an end, and also by dying."""
        while os.read(0, 64):
            pass
        self.over = True

    def close(self):
        from meshtastic.mesh_interface import MeshInterface
        self.flush()  # the radio gives each message once, so nothing may keep these from being printed
        if hasattr(self.link, "hostname") and self.link.isConnected.is_set():  # by USB and Bluetooth close() says goodbye itself; over the network it does not
            MeshInterface.close(self.link)
            time.sleep(0.2)
        self.link.close()
        self.flush()

    def flush(self):
        while self.heard:
            print(json.dumps({"message": self.heard.pop(0)}), flush=True)


def main():
    ask = json.loads(sys.stdin.readline())
    radio = Radio(ask["radio"])
    threading.Thread(target=radio.watch_stdin, daemon=True).start()
    try:
        if ask["do"] == "nodes":
            print(json.dumps({"nodes": radio.nodes()}), flush=True)
            time.sleep(SETTLE)
        elif ask["do"] == "send":
            print(json.dumps({"sent": radio.send(ask["text"], ask["to"], ask["channel"], ask["seconds"])}), flush=True)
            time.sleep(SETTLE)
        elif ask["do"] == "receive":
            radio.receive(ask["seconds"])
        else:
            radio.listen(ask["seconds"])
    finally:
        radio.close()


if __name__ == "__main__":
    main()
