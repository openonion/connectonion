# Sonos said yes and the room stayed quiet

*2026-12-26*

The food is at the door and the phone is on silent in another room. An agent that knows this could say so out loud, where the person is. Sonos has an official interface for it, called audio clip: you send the address of a sound, and one speaker plays it.

The sound has to live somewhere the speaker can reach. `co sonos` keeps it on your own computer. It serves that single file on the home network under a random name, and takes it away again when the speaker has it.

We built a stand-in for Sonos's cloud from its public pages, and a pretend speaker in a container that really fetches the file. Then we told the speaker to ignore us. The cloud still answered with success and a clip number, because that is what Sonos's pages describe: the command returns once the clip is scheduled, before anything plays.

An agent would have reported that the message was spoken.

The missing piece was already there. This computer hands out the file, so it knows whether anybody came for it. `co sonos say` now waits for that. If no fetch arrives within 20 seconds, it says that nothing was heard, and names the usual causes: another network, a VPN, a firewall.

```bash
co sonos say "Dinner is at the door." --room Kitchen --volume 30 --yes
```

On our setup the file answered while the message was going out, a guessed name on the same port got a 404, and a few seconds later the connection was refused.

Without `--yes` the command only shows what it would say and where, with a reminder that everybody in the room will hear it.

`co sonos` is experimental. If your kitchen stays quiet, write to aaron@openonion.ai with the command and what it printed.
