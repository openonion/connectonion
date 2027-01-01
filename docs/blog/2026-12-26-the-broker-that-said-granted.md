# The broker that said granted

*2026-12-26*

Many sensors and home-made gadgets speak MQTT. Each one sends short messages to a named topic, and a small server called a broker passes them on. `co mqtt` lets an agent listen and answer, and we tried it against Mosquitto, a broker many people run at home.

We gave our login no right to read topics under `secret/`, then asked for them. Mosquitto answered `Granted QoS 1`. After that came silence, the same silence a broken sensor makes, or a topic with a typing mistake in it. An agent that trusts the first answer would report that the greenhouse is quiet.

So when nothing is heard, `co mqtt` says what it can know:

```
The broker does not say why: nothing was sent in that time, the topic is
spelled another way, or this login may not read it.
```

Sending has the same trap. We switched on a lamp that did not exist and the broker took the message. Version 5 of the protocol adds a small number to that answer, and number 16 means no device was listening. `co mqtt send` prints `"nobody_listens": true`, which is usually how you learn that the topic is `lamps/desk` and you wrote `lamp/desk`.

The doorbell was our own mistake. A thermometer can report ten times a second, so `watch` prints a value only when it changes. We sent `ring` twice and got one line. A door that says `open` twice is still open, but a bell that rings twice wants somebody twice. `--repeats` is for the bell.

`co mqtt` is experimental. If your gadget stays silent, write to aaron@openonion.ai with the command and the broker you use.
