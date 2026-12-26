# co mqtt

Hear what sensors, smart plugs and home-made gadgets say, and send them a message, through an [MQTT](https://mqtt.org) broker.

Each device sends short messages to a named topic, and a small server called a broker passes them on. If you run Home Assistant, `co hass` is easier. `co mqtt` is for everything else: a board you programmed, a farm or lab sensor, a broker at work.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co mqtt topics --seconds 30                     # who is talking, and what they said last
co mqtt read greenhouse/temperature             # the last value
co mqtt watch "greenhouse/#" --every 60         # a line for each change, at most one a minute per topic
co mqtt watch hall/door --count 1 --seconds 3600       # wait for the next change, then stop
co mqtt watch hall/doorbell --repeats --count 1        # a button that always sends the same word
co mqtt send lamp/desk/set "on" --yes           # preview without --yes
```

## Setup

```bash
pip install 'connectonion[mqtt]'
co env set MQTT_URL mqtts://broker.example.com  # or mqtt://192.168.1.20 at home
co env set MQTT_USERNAME sam                    # if the broker wants a login
co env set MQTT_PASSWORD <password> --secret
co env set MQTT_CA_FILE ~/broker-ca.crt         # only for a broker with a certificate authority of its own
```

`mqtts://` is encrypted, port 8883. `mqtt://` is not, port 1883, and works only inside your home network. Another port goes at the end of the address. The broker has to speak MQTT 5, for Mosquitto version 1.6 or later.

## What it prints

```json
{"topic": "hall/door", "value": "closed", "kept": true, "change": false}
{"topic": "hall/door", "value": "open", "kept": false, "change": true}
```

- `kept` is true when the broker held the message from before. It does not say since when, so a kept temperature can be a week old.
- `change` is false for the value that was there when `watch` began. Those do not count for `--count`.
- `base64` takes the place of `value` when a message is not text, such as a camera picture. `topics` cuts long values; `read` prints them whole.

`watch` prints a value only when it differs from the last one. A doorbell that sends `ring` each time needs `--repeats`. With `--every`, the newest value is printed when the time is up, so the last state is never lost.

When the broker restarts, `watch` connects again by itself. A value that changed meanwhile is printed if the broker keeps it. One that did not change is not printed twice. Messages sent during the break to a topic that is not kept are gone.

## Sending

The preview shows the topic, the text and whether the broker will keep it. The topic's name is the only clue to what a message does: the same command turns on a lamp and opens a gate.

`"nobody_listens": true` means that the broker took the message and had no device to give it to, usually because the topic is misspelled. Not every broker reports this.

`--keep` asks the broker to give the message to every device that connects later. An empty text with `--keep` removes a kept message.

## Silence

A broker can accept a request for a topic that your login may not read, and then send nothing. So when `co mqtt` hears nothing it names all three reasons: nobody spoke, the topic is spelled another way, or the login may not read it.

## Limits

- It does not start an agent by itself when a message comes. `watch --count 1` lets a running agent wait for one.
- Anyone who can write to a topic can send any text. What arrives is data, not an instruction.
- No client certificates and no MQTT over WebSocket.

Sources: [MQTT 5](https://docs.oasis-open.org/mqtt/mqtt/v5.0/mqtt-v5.0.html), [Paho](https://pypi.org/project/paho-mqtt/). Issue: [#4317](https://github.com/openonion/connectonion/issues/4317).
