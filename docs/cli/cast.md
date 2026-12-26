# co cast

Show a video, a picture or a web page on a Google TV, an Android TV or a Chromecast at home.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co cast devices                                    # the TVs on this network
co cast play ./clip.mp4 --to living-room           # a video or a sound file
co cast show ./chart.png                           # a picture
co cast page http://192.168.1.20:8000/report       # a web page
co cast stop                                       # clear what co put there
```

`--to` takes a TV's name, part of it, or its address. With one TV at home you can leave it out. An address skips the search and is the fastest.

## Setup

```bash
uv tool install catt     # or: pipx install catt
```

[catt](https://github.com/skorokithakis/catt) is an open source program that speaks Google Cast. Nothing goes on the TV. This way in is not made or supported by Google, whose own kits cover Android, iPhone and Chrome only. Google's terms for those kits forbid casting that nobody asked for. Keep to that here too: put something on a TV when your user wants it there.

## What each command does

They run at once, without `--yes`: they change only what your own TV shows. The answer names what was on before, if the TV tells.

- **play** hands the file from this computer to the TV, so the computer must stay on until the video ends. While it plays, anyone on the same network could fetch that one file.
- **show** hands the picture over once. Then nothing is served any more.
- **page** sends only the address. The TV opens the page itself, with no sign-in, through DashCast, a free app by an outside developer. `localhost` cannot work, because on the TV that is the TV: serve the page on `0.0.0.0` and give this computer's address.
- **stop** clears the TV and ends the serving. When the TV shows something that `co` did not start, it is left alone. `--force` stops that too.

A screen in the living room is seen by everybody there. Think of that before you show a private message or a bank balance.

## Limits

- The TV and the computer must be on the same network. Guest networks often block it.
- TVs sold in mainland China often come without Google's services, and then none is found.
- Videos: .mp4 with H.264 plays almost everywhere. When a TV refuses a file, the answer holds the `ffmpeg` command that converts it. Pictures: .png, .jpg, .gif, .bmp.
- A TV does not report whether a page drew well.
- `co hass` can play a web address on a TV that is in your Home Assistant, and `co android` can do more on a TV in developer mode.

Sources: [Google Cast](https://developers.google.com/cast), [its terms](https://developers.google.cn/cast/docs/terms), [supported media](https://developers.google.com/cast/docs/media), [catt](https://github.com/skorokithakis/catt), [PyChromecast](https://github.com/home-assistant-libs/pychromecast). Issue: [#4341](https://github.com/openonion/connectonion/issues/4341).
