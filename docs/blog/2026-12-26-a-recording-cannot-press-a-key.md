# A recording cannot press a key

*2026-12-26*

"Your call is important to us", and then forty minutes of music. `co twilio hold` calls the number for you, waits, and rings your phone when a person answers.

The plan was to listen for the change from music to a voice. That is hard to get right, because the queue talks too: a friendly recording says hello every two minutes. It also needs a public address where Twilio can send the sound.

So the call asks. Every 15 seconds it says that it is automated, that somebody is waiting, and that a person should press any key. No recording does that. It costs something too: whoever answers has to press the key, and some will hang up instead.

Without any sound to judge, the whole call fits into a flow that Twilio runs by itself. The laptop can sleep.

The first plan for that flow was one step that repeats itself for an hour. Twilio's documentation has an error for exactly this, 81001: a step may not loop back on itself too many times. A step may repeat its message up to 99 times, though. We ran the sentence through a speech program to see how long it takes: 8.5 to 10.9 seconds, so about 15 with a pause. An hour is 240 rounds, and the flow now holds three steps in a row, of 99, 99 and 42.

We built a small stand-in for Twilio that walks the flow, and checked each request against the API description that Twilio publishes. Then we made the stand-in slow to dial and cancelled a hold right after starting it. The command said that it was cancelled. The stand-in placed the call anyway: `co` had looked too early to see it. `--cancel` now says when it saw no call yet, and a second `--cancel` hangs up what came later.

`co twilio hold` is experimental. If a call goes wrong, write to aaron@openonion.ai with the command and what it printed.
