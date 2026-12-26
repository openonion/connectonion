# The hour nobody listened

*2026-12-26*

"What happened at the door while I was out?" An agent can answer that badly by reading an empty list and saying that nobody came.

`co doorbell` listens to a video doorbell on the home network. It uses ONVIF, an open standard, so there is no account to open and no cloud in between. A doorbell that speaks it sends a message when somebody presses the button. It does not keep a list to ask for later. So `co doorbell watch` writes each event down, and `co doorbell events` reads the notes.

We tried it with a small program that plays the doorbell. First we made it ring. Then we switched the doorbell off, switched it on again, and killed the listening program too. Whoever rang in those gaps is in no list, and the events alone look like a quiet afternoon.

So the notes also say when anybody was listening:

```json
{"events": [{"time": "2026-12-26T06:10:48+00:00", "event": "ring"}],
 "listened": [["2026-12-26T06:10:44+00:00", "2026-12-26T06:10:49+00:00"]]}
```

A killed program cannot write its own ending. The next command takes the last moment the notes file was touched, which happens after every question to the doorbell.

The trial covered two more things. We set the pretend doorbell's clock three hours behind, because ONVIF puts the time inside the login, so a correct password can be refused when the clocks disagree. `co doorbell` asks for the doorbell's time first, which needs no login. And a doorbell reports its present state to every new listener. That first message can say "visitor: true" about someone who rang earlier, so it is not counted.

A doorbell also sees people who never chose to be filmed. Pictures are taken only when asked for, stay on the computer, and are deleted after a day.

`co doorbell` is experimental. If yours stays silent, write to aaron@openonion.ai with its model and what `co doorbell devices` printed.
