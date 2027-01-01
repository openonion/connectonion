# co gopro

Take a photo with a GoPro, start and stop a video, and copy the files to your computer.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command, what it printed and the camera's model.

```bash
co gopro status                              # battery, space left, mode, recording or not
co gopro photo --output shot.jpg             # one photo, copied here
co gopro record start                        # a video on the card
co gopro record stop                         # ends it and names its files
co gopro files -n 20                         # the newest 20
co gopro get GX010042.MP4 --output clips     # into a folder that exists
```

## Setup

1. Connect the camera to the computer with a USB-C cable that carries data, and switch it on. A GoPro cannot be switched on over the cable.
2. Tell `co` which one it is. The serial number is on the camera's screen under Preferences > About > Camera Info, and inside the battery compartment:

```bash
co env set GOPRO_SERIAL C3501324645504
co gopro status
```

The last three digits are enough, because GoPro builds the camera's address on the cable from them. No account, no app and no password.

**Without a cable:** when `GOPRO_SERIAL` is not set, `co` looks for the camera on its own Wi-Fi network. Your computer must have joined it, and the camera's Wi-Fi must be on; the camera takes that order over Bluetooth, as from GoPro's Quik app. The computer then usually has no internet, so the cable is easier.

## Which cameras

GoPro lists the HERO10 Black and later, the HERO11 Black Mini, MAX 2, LIT HERO and Mission 1 for control over USB, with current software on the camera. Two differences:

- **LIT HERO:** switch on Preferences > Connections > GoPro Connect first. Windows needs GoPro's USB driver too.
- **HERO11 and older, and LIT HERO:** they cannot say which file they recorded last, so `record stop` sends you to `co gopro files`.

## What acts at once

`photo` and `record` act without a preview. `photo` puts the camera into photo mode, `record start` into video mode, each with the settings it used last there. Nothing is deleted from the card, and no file on the computer is replaced.

A video goes on until `co gopro record stop`, a full card or an empty battery. It records sound too, so tell the people nearby.

## Files

- A long video is split by the camera. `GX010042.MP4` and `GX020042.MP4` are parts 1 and 2 of video 0042. `record stop` lists them all, and `get` takes several names.
- A burst or a time lapse of photos is one row with the number of pictures. Its name copies all of them.
- The time next to each file comes from the camera's own clock.
- A copy that breaks off leaves nothing half-finished. Run it again.

## Limits

One camera at a time. Not included: resolution and other settings, the live picture, Bluetooth, deleting, and RAW files beside a photo.

Sources: GoPro's [HTTP interface](https://gopro.github.io/OpenGoPro/http), [questions and answers](https://gopro.github.io/OpenGoPro/docs/faq/) and [code](https://github.com/gopro/OpenGoPro). Issue [#4249](https://github.com/openonion/connectonion/issues/4249).
