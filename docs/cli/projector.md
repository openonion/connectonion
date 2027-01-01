# co projector

Get the meeting room ready: switch a projector on, to the right input, and off after the meeting.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co projector find
co projector status 192.168.1.40
co projector on 192.168.1.40 --input HDMI1 --yes
co projector mute 192.168.1.40 --yes        # hides picture and sound; --off brings them back
co projector off 192.168.1.40 --yes
```

It speaks PJLink, an open standard that Epson, Panasonic, Fujifilm, Canon and others support. Everything stays on the local network, with no account. Home models that run Android TV usually don't have it.

## Setup

Most projectors need nothing on this computer. In the projector's own network menu, look for:

- **PJLink:** often off at first.
- **Network in standby** (Epson and others call it Standby Mode): without it, a projector that is off cannot hear `on`.
- **PJLink password:** if there is one, `co env set PJLINK_PASSWORD <password> --secret`. One password serves all projectors.

The password sign-in is the one projectors have used since the first version of the standard. In 2024 the standard added a second one. `co` does not speak that yet, and a projector that accepts only the new one refuses the password.

## What each command does

- `find` asks the whole network and listens for 11 seconds, because the standard lets each projector wait up to 10 before it answers. Only class 2 projectors answer. In a shared building, some may not be yours. `on`, `off` and `mute` always need an address.
- `status` prints power (`off`, `warming`, `on`, `cooling`), the input, mute, lamp hours, warnings such as a dirty filter, and every input with its number.
- `on` with `--input` checks the input first, then waits up to 2 minutes for the lamp and changes the input after that.
- While a projector cools down, `on` stops with an error and sends nothing.

The previews of `on`, `off` and `mute` are for the agent to judge: go on with `--yes`, or ask its user first. `co` never asks a person itself.

## Input names

The standard numbers the inputs, and the numbers don't match the labels: on Epson's PowerLite 994F, HDMI1 is 32. Class 2 projectors tell `co` their names, so `--input HDMI1` works. Older ones don't. Then the error lists the numbers, and you try one with `--input 32`.

## Before every meeting

With [`co schedule`](schedule.md), an agent can run `on` five minutes before a meeting and `off` after the last one.

Sources: [the PJLink standard, class 2](https://pjlink.jbmia.or.jp/english/data_cl2/PJLink_5-1.pdf), [PJLink on Epson's 994F](https://files.support.epson.com/docid/cpd6/cpd65864/EN/Monitoring/Concepts/pjlink.html). Issue [#4388](https://github.com/openonion/connectonion/issues/4388).
