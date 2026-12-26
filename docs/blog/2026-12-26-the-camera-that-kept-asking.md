# The camera that kept asking

*2026-12-26*

Film yourself alone and you walk to the camera twice for every take. DJI publishes how a small remote control talks to its Osmo cameras over Bluetooth, so a laptop could press the button instead.

The camera protects itself. When a remote it has never met says hello, a question with a code appears on its screen, and somebody has to tap yes. After that it remembers the remote by its network address and lets it in.

We tried `co osmo` in a small virtual machine, with Linux's real Bluetooth and a stand-in camera on a virtual radio. The first hello worked. So did the second, and the camera asked again. Its log showed why: two different addresses.

Our code had asked Python for the computer's own network address. This machine had no network card, and there Python makes up a random one each time. A laptop has a card, usually several, and the answer can change with a new adapter. A person would then have to walk to the camera to tap yes, which is the walk we wanted to save.

`co osmo` now makes up its own address once and keeps it. In the next run the camera asked once in eight commands.

The same trial changed one more thing. A change of mode had worked, but the answer was garbled by another message, and we reported a failure. DJI's document allows a missing answer. So `co osmo` now watches the state that the camera sends twice a second, and believes that.

```bash
co osmo record start
```

`co osmo` is experimental. If your camera keeps asking, write to aaron@openonion.ai with its model.
