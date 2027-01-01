# co heygen

Turn a script into a video of a presenter who speaks it, with [HeyGen](https://www.heygen.com).

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co heygen left                                  # what your account has left to spend
co heygen presenters                            # HeyGen's presenters; --mine for your own
co heygen voices --language Chinese             # only when you want another voice
co heygen video <presenter-id> --input-file script.txt --output intro.mp4          # preview
co heygen video <presenter-id> --input-file script.txt --output intro.mp4 --yes    # makes it
co heygen save <video-id> --output intro.mp4    # fetch a video that was already ordered
```

For a voice without a picture, use [`co elevenlabs`](experimental-integrations.md#elevenlabs).

## Setup

```bash
curl -fsSL https://static.heygen.ai/cli/install.sh | bash   # HeyGen's own program
heygen auth login                                           # your own HeyGen account
```

The program runs on macOS and Linux. On Windows, use it inside WSL. HeyGen's program keeps the sign-in; `co` never sees it. An API key spends API credit, and `heygen auth login --oauth` spends your subscription's.

## What it costs

A video uses paid credit, and its length decides how much. HeyGen gives no price beforehand, so the preview shows what it can: the length of the script in seconds, roughly, and what your account has left.

One video is paid for once:

- The video's ID appears as soon as HeyGen has the order. If the command is cut short after that, `co heygen save` fetches the video, and orders nothing.
- The same presenter, words, voice and shape within 24 hours give the same video again, also under another file name. This includes a video that failed, so change the script before you try that one again.

A video often takes some minutes. `--minutes` sets how long to wait, 20 by default.

## Presenters are AI-made

Say that the presenter and the voice are AI-made wherever you publish the video. A presenter of the kind `digital_twin` or `photo_avatar` may show a real person: use one only when that person agreed to these words.

Not included: making a presenter or a voice from a person, translating videos, templates, and scenes from a prompt. HeyGen's own program does these.

Sources: [HeyGen CLI](https://developers.heygen.com/docs/cli), [its source](https://github.com/heygen-com/heygen-cli), [issue #4286](https://github.com/openonion/connectonion/issues/4286).

A missing balance (`null`) means the account did not return a recognized numeric balance. It does not mean zero.
