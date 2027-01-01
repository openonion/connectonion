# co podcast

New episodes of the shows you follow, their transcripts with times, and the ten minutes that matter as a sound file.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co podcast follow https://podnews.net/rss            # a feed address, or a name with a free key
co podcast new --since monday                        # episodes, newest first, each with an id
co podcast transcript 3fa21c07 --search "code review"
co podcast transcript 3fa21c07 --from 12:40 --to 22:10
co podcast cut 3fa21c07 --from 12:40 --to 22:10 --out walk.mp3
co podcast unfollow "Podnews Daily"                  # also deletes what was kept for that show
```

## Setup

Nothing for a show whose feed address you know. Most shows link their RSS feed on their own site.

To find a show by name, get a free key at [api.podcastindex.org](https://api.podcastindex.org), an open directory of podcasts:

```bash
co env set PODCASTINDEX_KEY <key> --secret
co env set PODCASTINDEX_SECRET '<secret>' --secret
```

`cut` and `transcript --make` need [FFmpeg](https://ffmpeg.org/download.html) on your PATH.

## What each command prints

- `follow` prints the show's title. When a name fits several shows it follows none and lists them with their feeds.
- `new` prints JSON: id, show, title, time, link, minutes, and whether the show publishes a transcript. A show that cannot be read is named under `failed`, and the others are still listed.
- `transcript` prints passages of about half a minute, each with the time to jump to in any player. `--search` keeps the passages that hold all of your words. It reads the transcript that the show publishes, in WebVTT, SRT or JSON.
- `cut` prints the new file and the times it really used. The part grows to whole sentences, and each end then moves to the quietest moment next to it, so a long sentence can add up to half a minute. Without a transcript it looks for the longest pause within 5 seconds.

## When a show publishes no transcript

Make one on your own computer with a model of `co asr`. It is free, and nothing is uploaded.

```bash
pip install 'connectonion[asr]'
co asr install moonshine-tiny-en                     # English, 30 MB. paraformer: Chinese and English, 234 MB
co podcast transcript 3fa21c07 --make moonshine-tiny-en
```

The smallest model needed 3 minutes for an hour of speech on two processor cores. It gets names wrong, so check a quote against the sound.

## Copyright and limits

- A cut is for your own listening. `co podcast` publishes and shares nothing. When you write about an episode, name the show, link the episode and quote little.
- Loading an episode counts as one listener for the show, so it is loaded once and kept in `podcast/` in co's folder (`~/.co`). An hour is often 50 to 150 MB. `unfollow` deletes it.
- A show for paying listeners needs the private feed address that the show gave you. That address is a password: `co podcast` keeps it on this computer and prints it nowhere.
- A feed can name any address. `co podcast` opens none inside your own network, unless the feed itself is served from there, and stops at 2 GB for a sound file.
- Many transcripts name no speaker. The output says so, because an agent should not guess who said something.
- Some shows put different advertisements into each download, which moves every time in the transcript. `cut` says so when the file is not as long as the show claims.

Not included: transcripts published as plain text or as a web page, chapters, playing sound.

Sources: [transcripts in feeds](https://github.com/Podcastindex-org/podcast-namespace/blob/main/docs/tags/transcript.md), [Podcast Index API](https://github.com/Podcastindex-org/docs-api). Issue: [#4401](https://github.com/openonion/connectonion/issues/4401).
