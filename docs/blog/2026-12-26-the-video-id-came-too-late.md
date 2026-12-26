# The video ID came too late

*2026-12-26*

An agent can write the script for a product video. HeyGen can make a presenter speak it, for money, in a few minutes. `co heygen` puts the two together.

HeyGen has its own command line program for this. It has a `--wait` option that orders the video, waits until it is done and then prints the result. That looked like the whole job.

The trouble is when the video's ID appears: at the end, with the result, or when the program's own time limit is over. We ended the program from outside after eight seconds, and it had printed nothing. Agents often run commands with a limit of a minute or two. A video that needs four minutes would be ordered, paid for and lost, because nobody ever saw its ID. The next thing an agent does is order it again.

So `co heygen` places the order first and prints the ID at once. Then it waits by asking every ten seconds. We cut it short in the same way and picked the same video up with the command it had printed:

```bash
co heygen save vid1 --output intro.mp4
```

An agent may also just repeat the first command. HeyGen lets a program send a key along with an order, and answers a repeated key with the first video for 24 hours. `co heygen` makes that key from the presenter, the words, the voice and the shape. Our first version also counted the title, which came from the file name, so saving to `b.mp4` in place of `a.mp4` would have bought a second video. The file name is no longer part of the key.

HeyGen does not say what a video costs before it is made. The preview shows a rough length in seconds and what the account has left.

`co heygen` is experimental. If it charges you twice, write to aaron@openonion.ai with the two video IDs.
