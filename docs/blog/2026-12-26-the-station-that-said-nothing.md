# The station that said nothing

*2026-12-26*

`co radio play` has to come back quickly. An agent cannot sit and listen for an hour, so the player runs in the background and the command returns.

That leaves a question: did anything start? A player that has been launched is not a player that can be heard. We built a small radio station on a local server, with a steady tone and song titles, and then four ways for it to fail.

A missing stream was easy. mpv gave up in under a tenth of a second. A station that accepts the call and never sends a byte is worse. It looks exactly like one that is about to start. mpv let it go after 8.2 seconds, because we had told it to wait at most 8.

So `co radio` starts mpv and keeps asking it one thing: how far into the sound are you? The first answer above zero means it plays. In our trial that took about three seconds from the command, and a recording of the sound output confirmed the tone.

Asking the player also settled how to stop it. The usual way is to write down a process number and end that process later. If the player has died by then, the number may belong to something else. mpv can listen on a private socket instead. `co radio stop` says "quit" there. We killed the player outright and ran `stop`: nobody answered, so it reported that nothing was playing, and touched nothing.

```bash
co radio search --country Japan --tag jazz
co radio play STATION_ID --minutes 30
```

`co radio` is experimental. If a station plays in your browser and not here, write to aaron@openonion.ai with its ID.
