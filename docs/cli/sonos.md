# co sonos

Say a sentence out loud, or play a short sound, on one Sonos speaker at home.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co sonos players                                                   # rooms, whether music plays, which can speak
co sonos say "Dinner is at the door." --room Kitchen --volume 30   # a preview
co sonos say "Dinner is at the door." --room Kitchen --volume 30 --yes
co sonos say --file ./hello.mp3 --room Kitchen --yes               # your own MP3 or WAV
```

## Setup

1. Sign in at [developer.sonos.com](https://developer.sonos.com/), agree to Sonos's terms if they suit you, and make a control integration with a key. Each person uses their own. As redirect address give any https page you trust, such as your own site. It only has to open.
2. Save the three values, then connect:

```bash
co env set SONOS_CLIENT_ID <key>
co env set SONOS_CLIENT_SECRET <secret> --secret
co env set SONOS_REDIRECT_URI <the same https address>
co sonos connect                                 # prints a link; open it and approve
co sonos connect '<the address you end up on>'   # saves a sign-in that renews itself
```

The voice is the one this computer has: `say` on a Mac, `espeak-ng` on Linux (`sudo apt install espeak-ng`). `--voice` picks another, such as `cmn` for Chinese on Linux or `Tingting` on a Mac. For a better voice, or your own, make a file with [co elevenlabs or co minimax](experimental-integrations.md) and give it with `--file`. On Windows, use `--file`.

## What happens when it speaks

The computer serves the sound on the home network, under a name nobody can guess, and tells Sonos where it is. The speaker fetches it. Five seconds after the last fetch the file is gone again, and the command ends.

The answer says `speaker_fetched_it`. Sonos itself accepts a message before the speaker has looked at it, so the fetch is the sign that counts. It does not prove that anybody heard it.

`--urgent` gives the message high priority. Without it, a message cannot interrupt an urgent one.

## Before you speak

Everybody in the room hears it, and it cannot be taken back. Keep private things for a message to the phone, think of who sleeps at this hour, and ask your user which hours are quiet.

## Limits

- The computer and the speaker must be on the same network. A VPN or a firewall that blocks Python stops the speaker from fetching the sound, and the command says so after 20 seconds.
- Speakers that only run the old S1 app may not take messages. `players` shows `can_speak`.
- Sonos says that it may mix a message with the music that plays. It does not promise how each model does it.
- Sonos allows 600 requests a minute and 20,000 a day for one user.
- For speakers of other makers, use `co hass` with Home Assistant.

Sources: [audio clip](https://docs.sonos.com/reference/audioclip-loadaudioclip-playerid), [sign-in](https://docs.sonos.com/docs/authorize), [limits](https://docs.sonos.com/docs/quotas-and-spike-arrests), [terms](https://docs.sonos.com/docs/terms-of-service). Issue: [#4353](https://github.com/openonion/connectonion/issues/4353).
