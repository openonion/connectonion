# co reachy

Move, see and speak with a [Reachy Mini](https://github.com/pollen-robotics/reachy_mini), a small desk robot, or with its maker's simulator, which needs no robot.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co reachy state                              # where head, body and antennas are, in degrees
co reachy look --left 20 --up 10 --yes       # counted from straight ahead; negative is right, down
co reachy photo --output now.png             # what the robot sees
co reachy say hello.wav --yes                # play a sound file on its speaker
co reachy play nod.json --yes                # a gesture: one position after another
co reachy rest --yes                         # back to the normal position, motors on
co reachy stop                               # stop moving and speaking, at once
```

`look`, `play`, `say` and `rest` print a preview until you add `--yes`.

## Setup

Everything goes through the robot's own service, `reachy-mini-daemon`. It drives the robot or the simulator, and the commands are the same for both. It needs Python 3.11 or later.

```bash
pip install 'reachy-mini[mujoco]'
reachy-mini-daemon --sim --scene minimal     # the simulator: the robot at a table with a duck, a croissant and an apple
reachy-mini-daemon                           # a robot on this computer's USB port
```

On a Mac, the simulator starts with `mjpython -m reachy_mini.daemon.app.main --sim`. A wireless robot runs the service itself:

```bash
co env set REACHY_URL http://reachy-mini.local:8000
```

The service has no password, so keep the robot on a network you trust. It sends its maker anonymous usage numbers unless you start it with `REACHY_MINI_TELEMETRY=0`.

`photo` also needs `pip install reachy-mini` in the Python that runs `co`. The other commands need only the service.

## Moving

`look` prints what you asked for and where the head really ended:

```json
{"arrived": false, "asked": {"left": 170.0, "up": 0.0, "tilt": 0.0}, "now": {"left": 163, "up": -4, "tilt": -1, "body_left": 105, "antennas": [90, 0], "motors": "enabled"}, "note": "It stopped short of the left you asked for. ..."}
```

Read `arrived`. The robot goes as far as it can and gives no error. The head reaches 40 degrees up, down and to each shoulder. For a far turn the body turns along. Combined angles reach less.

A gesture is a JSON list. Each step takes any of `left`, `up`, `tilt`, `antennas` and `seconds`, and what a step leaves out is 0 (1 for `seconds`; antennas stay as they are):

```json
[{"up": -20, "seconds": 0.5}, {"up": 15, "seconds": 0.5}, {"up": 0, "antennas": [90, 90]}]
```

`antennas` is left and right, in degrees outwards from straight up. The whole file is checked before the robot moves.

The robot does one move at a time and silently drops a second one, so `co reachy` refuses to send it. `stop` also ends a `play` that runs in another terminal.

## Speaking

`say` plays a wav, mp3, ogg, opus, flac, m4a or aac file, up to 25 MB, and returns at once, so the robot can move while it talks. The file is copied to the robot's temporary folder. Make the speech with another command, such as `co elevenlabs` or `co minimax`.

## Pictures from the simulator

- `--headless` switches the camera off as well as the window. On a server, run `xvfb-run reachy-mini-daemon --sim`.
- On Linux, camera and sound need GStreamer with its WebRTC plugin: [the maker's guide](https://huggingface.co/docs/reachy_mini/main/SDK/gstreamer-installation). Without it the service still starts, and moves work.
- A picture with black bands or old parts means that Linux dropped video data. Give it room before you start the service: `sudo sysctl -w net.core.rmem_default=8388608`.

Not included: the microphone, face tracking, the maker's library of recorded emotions, and robot apps.

Sources: [HTTP API](https://huggingface.co/docs/reachy_mini/main/API/rest-api), [Python SDK](https://huggingface.co/docs/reachy_mini/main/SDK/python-sdk), [safety limits](https://huggingface.co/docs/reachy_mini/main/SDK/core-concept), [simulator](https://huggingface.co/docs/reachy_mini/main/platforms/simulation/get_started). Issue: [#4272](https://github.com/openonion/connectonion/issues/4272).
