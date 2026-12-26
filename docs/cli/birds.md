# co birds

Name the birds in a recording, or at the microphone, on your own computer.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co birds name morning.m4a                                             # each species, its score, and when
co birds name morning.m4a --lat -33.87 --lon 151.21 --date 2026-12-26   # only what lives there then
co birds name morning.m4a --place "Centennial Park, Sydney"           # a name needs the key of co maps
co birds listen --minutes 10 --lat -33.87 --lon 151.21                # one JSON line when a bird starts
co birds listen --minutes 60 --save clips                             # and its 3-second clip
```

## Setup

```bash
pip install 'connectonion[birds]'
```

It also needs [FFmpeg](https://ffmpeg.org/download.html) on your PATH, so a phone's `.m4a` voice memo or a video works as it is. The installed programs take about 600 MB. The first use downloads the sound model (174 MB), and the first use with a place downloads the place model (115 MB). After that no internet is needed.

## What each command prints

`name` prints one JSON object. `heard` holds each species with:

- `name` and `scientific`
- `score`: the model's best score for it, from 0 to 1. It is a guess, and not a chance of being right.
- `sure`: true from a score of 0.5, or from what you give as `--sure`. Scores under 0.25 are not told.
- `segments` and `at`: in how many 3-second pieces it was heard, and the first ten times.

`listen` prints one line when a bird that it is sure of starts to call: time, name, score. A bird that keeps calling is told again after a minute of silence. On Windows, give the microphone's name in `--microphone`.

## Give the place

Without a place the model chooses among every animal it knows, about 11,700 species from all continents. With a place and a date it chooses among the ones that are expected there at that time of the year, for example some 250 in Sydney. `--date` is the day of the recording and today by default.

Frogs, insects and mammals are named too. People, dogs, engines and sirens are not told.

## Privacy

Recordings stay on your computer. A microphone also hears people: `listen` keeps no sound without `--save`, and with it only clips in which it heard a bird and recognised no human voice. The rules on recording people where you live still apply.

## The model and its rules

The names come from BirdNET 3.0 and its place model 4.0, by the BirdNET team at the Cornell Lab of Ornithology and Chemnitz University of Technology. Both are Apache 2.0. `co birds` is a separate program that they neither made nor endorse. It never loads the older 2.4 models, which are for non-commercial use only.

Their [acceptable use policy](https://github.com/birdnet-team/birdnet-V3.0-dev/blob/main/ACCEPTABLE_USE.md) rules out poaching, and looking for rare species in order to harm them. Check a sighting before you report it, and think twice before you publish where a rare bird lives.

Sources: [birdnet](https://github.com/birdnet-team/birdnet), [BirdNET 3.0](https://github.com/birdnet-team/birdnet-V3.0-dev). Issue: [#4309](https://github.com/openonion/connectonion/issues/4309).
