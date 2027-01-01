# The goodbye the radio was waiting for

*2026-12-26*

Meshtastic radios pass text messages to each other over kilometres, with no phone network. `co mesh` lets an agent use one, so that a computer at home can answer somebody on a hike.

The maker publishes the radio's firmware as a program for Linux. We started two, named them Home and Hiker, and sent "one", "two" and "three" from Home while nothing was connected to Hiker. All three were confirmed. Then a program connected to Hiker to read them, and got "three".

The radio's log had the answer. It had given "one" and "two" to the program before, the one that had already left. A radio serves one program at a time, and it only noticed that this one was gone when a delivery failed.

The protocol has a message for leaving. The maker's Python package sends it over USB, and leaves it out over the network. `co mesh` now says goodbye itself before it closes the connection. We sent three more messages, then four, and every one was waiting.

That changed the design. We had planned a listener in the background with a queue on disk. The radio already is the queue:

```bash
co mesh receive
```

The goodbye has to survive a bad end too. The part that talks to the radio runs as its own process and watches the command that started it. When we killed that command, it still said goodbye, and the next two messages were kept.

`co mesh` is experimental. If a message was confirmed and never showed up, write to aaron@openonion.ai with the command and your radio's firmware version.
