# co eeg

Read a brain-signal headband and compare it with your own usual.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co eeg devices                             # which headbands, and where you have a baseline
co eeg baseline --board muse-2             # two quiet minutes, saved as averages
co eeg read --board muse-2 --seconds 30    # theta, alpha and beta against your baseline
co eeg watch --board muse-2                # one JSON line each time a level changes
co eeg baseline --board synthetic          # a made-up signal, no headband needed
```

## What it is not

`co eeg` is not a medical device, and its numbers say nothing about health, mood or ability. A level is one thing only: this signal has more, less or about as much of a certain rhythm as in your own two quiet minutes. Do not tell a person how they feel because of it.

## Setup

```bash
pip install 'connectonion[eeg]'
```

This adds [BrainFlow](https://brainflow.org) (MIT, 31 MB), which reads the headband. It works with Muse 2, Muse S and Muse S Athena over Bluetooth, and with OpenBCI's Ganglion (Bluetooth) and Cyton (`--device`, the port of its USB dongle).

Switch the headband on and close its own app, because a headband talks to one program at a time. BrainFlow takes the first one it finds. Where several are near, name yours with `--device Muse-1A2B`.

## Baseline

Everyone's signal is different, and the same person's changes with how the headband sits. So a level needs a baseline first. Do what "usual" should mean while it runs, such as reading at the desk. Make a new one when you put the headband on again.

## What it prints

```json
{"levels": {"alpha": {"level": "higher", "times_baseline": 4.1}, ...},
 "electrodes": {"TP9": "good", "AF7": "good", "AF8": "noisy", "TP10": "good"}}
```

- `usual` means inside the range that nine of ten windows of the baseline stayed in. Even in a very even baseline, less than about a quarter more or less is `usual`.
- `theta` is 4 to 8 Hz, `alpha` 8 to 13 and `beta` 13 to 30. What lies below is mostly blinks and movement, and above mostly muscles, so neither is reported.
- An electrode is `noisy` when it moves or sits loosely, and has `no signal` when it does not touch. Such electrodes are left out. When fewer than half sit well, there is no level.

`watch` compares the middle of the last minute, so one blink or a turn of the head changes nothing. It prints its first line after a minute, then only changes.

## What is kept

- The baseline: one average for each electrode and rhythm, and a range, in `eeg-baselines.json` in `co`'s global folder. Delete that file to forget it.
- The signal itself, only with `read --output FILE`. `--recording FILE` plays it again.

Nothing is sent anywhere. What an agent does with the lines it reads is up to the agent and you.

Sources: [supported boards](https://brainflow.readthedocs.io/en/stable/SupportedBoards.html), [user API](https://brainflow.readthedocs.io/en/stable/UserAPI.html). Issue [#4301](https://github.com/openonion/connectonion/issues/4301).
