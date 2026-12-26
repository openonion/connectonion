# OBS said yes and was not live

Filming a demo takes two hands for the demo and a third for OBS Studio: switch to the screen scene, mute the microphone, remember to press record. An agent that is already helping with the demo could do that part. OBS has shipped a WebSocket server since version 28 so that other programs can, and `co obs` now speaks to it.

We installed OBS 30.0.2 on a Linux machine without a screen, gave it a virtual one, and drove it from the terminal. Switching scenes, muting and recording worked on the first try. A recording of about twelve seconds came out as a file that plays, and `co obs record stop` printed where it was.

Going live was different. This OBS had no stream key. We sent the request to start streaming, and OBS answered with success. Nothing was live. The reason was in a message box in the OBS window, on a screen nobody was looking at. An agent reading only the answer would have told its user that they were on air.

The answer means that OBS took the request. So `record` and `stream` now ask OBS for its state afterwards, for up to twenty seconds, and fail when it has not followed. The failure names the usual cause, a wrong service or stream key, and says that OBS's own window may show more. With a small streaming server listening on the same machine, the same command came back in about a second with the stream running.

Only one command shows a preview first. `co obs stream start` puts whatever is on screen in front of strangers, so without `--yes` it says what would happen, how to look at the picture first, and how to end it. The agent decides whether to ask someone.

`co obs screenshot` saves the current scene as viewers see it. `co ai` opens that picture by itself, so it can check that the right window is showing before it starts anything.

`co obs` is experimental. If your OBS does something it does not expect, write to aaron@openonion.ai or [open an issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.
