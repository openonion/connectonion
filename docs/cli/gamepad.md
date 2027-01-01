# co gamepad

Ask the user a short question and get the answer from a button on a game controller. A is yes, B is no.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co gamepad list                                    # which controllers are connected
co gamepad test                                    # press buttons and see their names
co gamepad ask "Merge the notes into one file?"    # prints yes, no or unclear
co gamepad ask "Which logo?" --map A=red --map B=blue --map X=neither
```

## Setup

```bash
pip install 'connectonion[gamepad]'
```

Connect an Xbox, PlayStation or Switch controller by USB or Bluetooth. The command reads it on this computer, with no account and no internet.

| `co` says | Xbox, Switch | PlayStation |
|---|---|---|
| A | the button marked A | cross |
| B | the button marked B | circle |
| X | the button marked X | square |
| Y | the button marked Y | triangle |

`co gamepad test` shows whether the names fit your controller. Another window can stay in front while a question is open. macOS 15.4 stopped that for some apps, and [Apple says 15.5 fixes it](https://developer.apple.com/forums/thread/780929).

## What ask prints

The answer is one word on stdout. The question, the meaning of the buttons and the reason for an `unclear` go to stderr. The controller buzzes when the question opens, and the question closes after 20 seconds at most.

The answer is `unclear` when:

- nobody presses a button,
- two buttons, or a button and a stick, are pressed at once,
- a button without a meaning is pressed,
- the controller is disconnected,
- the controller is already in use.

What a yes is good enough for is up to the agent. The user sees the question only if they can see the terminal, so ask it in the chat too when they cannot.

## So that a game never answers

Before a question, the controller must lie still for one second: no button, stick or trigger. If somebody is playing, nothing is asked, nothing buzzes, and the answer is `unclear`. A player who rests for that second and then presses A would still answer, so ask what matters another way.

Library: [pygame-ce](https://pyga.me) (LGPL) with [SDL](https://wiki.libsdl.org/SDL2/SDL_HINT_GAMECONTROLLER_USE_BUTTON_LABELS). Issue [#4357](https://github.com/openonion/connectonion/issues/4357).
