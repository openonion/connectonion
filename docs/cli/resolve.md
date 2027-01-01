# co resolve

Make a rough cut for DaVinci Resolve: a new timeline without the pauses, or of the parts you name.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co resolve cut talk.mp4 --output rough.fcpxml                    # without its pauses
co resolve cut intro.mp4 talk.mp4 end.mp4 --output rough.fcpxml  # several videos, in this order
co resolve cut talk.mp4 --parts 0:12-0:40,1:05-1:20 --output best.fcpxml
```

Then, in Resolve: **File > Import > Timeline**, and choose the file. This works in the free version and in Studio, from Resolve 18 on. Resolve makes a new timeline. The videos are not changed or copied, and every cut can be moved in Resolve.

`--parts` is for an agent that has read what was said, for example from a transcript with times, and chooses the good parts itself.

## Setup

[FFmpeg](https://ffmpeg.org/download.html) must be installed. Resolve does not have to be on this computer, but the timeline names each video by its full path. If Resolve runs elsewhere, put the videos at the same path there, or point Resolve to them.

## What counts as a pause

`co` first measures how loud the quietest moments of each video are. A pause is anything up to 10 dB above that for at least 0.6 seconds, and 0.15 seconds of it stay on both sides of a cut. The answer says what was measured:

```json
{"file": "/videos/talk.mp4", "seconds": 17.0, "kept_seconds": 11.4, "clips": 2, "pauses": 2, "quietest_db": -46.8, "pause_below_db": -36.8}
```

| Option | |
|---|---|
| `--pause 1` | only pauses of a second or more |
| `--margin 0.3` | leave more air around the words |
| `--below -30` | set the level yourself, in dB. Nearer to 0 cuts more |

Listen to the result. Soft speech over a loud room can look like a pause.

## Limits

- One timeline has one frame rate. Videos of different rates are refused, with the rate of each.
- A video whose frame rate changes, as many screen recorders make, is refused with the FFmpeg command that gives it a steady one.
- Only the first sound track is measured.
- A timeline file that exists is never overwritten.

## Work inside Resolve

For rendering, importing clips and changing projects, Resolve Studio 21.1 and later bring a [server of their own](https://digitalproduction.com/2026/09/08/resolve-21-1-adds-mcp-and-finally-gets-presets/) for agents, so `co` does not build a second one. The free version does not have it.

1. In Resolve Studio, choose **File > Setup AI Assistants**. It connects the assistants it finds, Codex among them.
2. `co mcp ls` lists the servers that Codex has, and [`co mcp`](mcp.md) calls their tools.

## How it works

The file is FCPXML 1.10, the format of Final Cut Pro. Resolve [reads it](https://forum.blackmagicdesign.com/viewtopic.php?p=850490) since version 18. A camera often starts its clock at another time than zero, and an editor looks for a clip by that clock, so the timeline carries the first timecode of each video. All times are exact fractions of a second, on frame borders.

Issue [#4285](https://github.com/openonion/connectonion/issues/4285).
