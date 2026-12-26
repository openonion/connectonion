# The second video ended with the first

*2026-12-26*

An agent finishes a chart, and the biggest screen in the home hangs three metres away showing nothing. Most of those screens accept Google Cast, and an open source program called catt already speaks it. `co cast` puts catt behind five short commands.

The first video worked. We wrote a small stand-in for a TV that fetches what it is told to play and decodes it with ffmpeg. A picture sent to it came out with the same pixels.

Then we sent a video while the picture was still up. The command said the video was showing. The stand-in's log said it had received nothing.

catt serves the file itself, and it stops when the TV reports that playback ended. The TV had reported an ending: the picture's. catt took that for the end of the new video and closed the door before the TV came for the file. So `co cast` now clears the screen first and starts from a quiet TV. It also asks the TV what it is playing before it answers you.

```bash
co cast show ./chart.png --to living-room
co cast play ./clip.mp4 --to living-room
co cast stop
```

One more number surprised us. Starting a video took 39 seconds on a computer that reaches the internet through a proxy. catt was asking the proxy for a TV in the same room. Told to go directly, the same command took 9, and 3 when it was given the TV's address.

`co cast stop` compares the TV with what `co` put there. If somebody has started a film since, the film stays on.

`co cast` is experimental. If your TV stays dark, write to aaron@openonion.ai with the command and what it printed.
