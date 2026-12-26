# The best recording had no sound

*2026-12-26*

Small satellites send radio signals all day, and volunteers record them with SatNOGS, an open network of ground stations. `co satnogs heard` was meant to answer one wish: let me hear a satellite that just flew over here.

We read the answers of the SatNOGS API for the last day. Near Bali, the station "I LOVE BALI" had a recording of the weather satellite METEOR M2-4, rated good. Its sound field was empty. It held eleven pictures of the clouds instead.

An agent that ranks recordings by rating and says "play this one" would have pointed at nothing. So every line now says what a recording holds: sound, pictures, decoded data. Pictures come first, together with frequencies meant for voices.

For Sydney, that order put this on top:

```json
{"satellite": "ISS (ZARYA)", "start": "2026-12-25T10:26:29Z", "station": "STH_CBR_TRACKER", "km": 200,
 "highest_degrees": 80, "signal": "Mode V/U FM - Voice Repeater CTCSS 67.0 Hz", "voice_channel": true, "sound": true}
```

The space station had passed almost straight overhead on Christmas evening, on the channel that radio amateurs talk through. Whether anybody spoke is for the listener to find out, and the guide says so.

The API had a second surprise. We asked for one satellite with a filter it does not know, and it ignored the filter and returned everybody's recordings. `co satnogs` therefore checks that each answer belongs to the station it asked about.

`co satnogs passes` works out the next passes on your own computer. For that METEOR pass, counted from 5 degrees above the horizon, our times differ from SatNOGS's own by at most one second.

`co satnogs` is experimental. If a pass comes at the wrong time, write to aaron@openonion.ai with the command and what you saw.
