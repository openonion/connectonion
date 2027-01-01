# The listener that went deaf

*2026-12-26*

A washing machine that is online knows when it is done. LG pushes that moment to anyone who asks, and `co thinq listen washer --once` waits for it and ends. An agent can run it in the background and tell you that the washing is ready.

LG publishes a Python package for this, `thinqconnect`. It signs in, asks for a certificate, and opens a line to LG's message service. We used it unchanged and built a pretend LG around it: a small web server with the answers from LG's documentation, and a real MQTT broker that demands the certificate.

The first message arrived within a second:

```json
{"device": "Washer", "event": "WASHING_IS_COMPLETE", "at": "2026-12-26T10:04:32+00:00"}
```

Then we restarted the broker while `listen` was running, and sent another message ten seconds later. Nothing came. The program was alive and connected, and it would have waited forever.

A broker remembers what each client wants to hear, for a while. Ours had forgotten. The package connects again by itself after a break, and it does not repeat its request. The library underneath reports, at every new connection, whether the broker still remembers. `co thinq` now listens to that report and asks again when the answer is no. The same test then printed both messages.

There was a smaller surprise in starting a wash. LG refuses it unless somebody switched on remote control at the machine. The state already says whether that is so, and `co thinq start` reads it first and tells you to walk over there.

`co thinq` is experimental. If your washing finishes and nobody tells you, write to aaron@openonion.ai with the command and what `co thinq status` printed.
