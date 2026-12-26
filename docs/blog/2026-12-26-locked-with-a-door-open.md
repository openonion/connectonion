# Locked, with a door open

"Is the car charged, and can you warm it up before I leave?" is a fair thing to ask an agent. So we wrote `co tesla`: check the battery, the doors and the climate, set the charging, lock it.

We had no Tesla on the desk. We did have Tesla's own open-source code. A car takes a command only when it is signed with a key its owner approved, and Tesla publishes both halves of that: the program that signs, `tesla-control`, and the library that checks a signature. So we built a small pretend car from the checking half and pointed the real `tesla-control` at it.

The first surprise came before any command. The usual one-line install fails:

```bash
go install github.com/teslamotors/vehicle-command/cmd/tesla-control@latest
# The go.mod file for the module providing named packages contains one or more replace directives.
```

It has to be cloned and built from the folder. An agent would have met that error with nobody around, so `co tesla` now prints the commands that work.

Then we locked the pretend car. It answered that it was locked. It also still had a rear door open, because we had left it that way in the test data. A real app shows you a picture of the car, and you notice. An agent that reads only "locked: true" says "all done" and you walk away. After every command `co tesla` reads the car back and prints all of it:

```json
"doors": {"locked": true, "open": ["passenger rear door"], "seconds_old": 2}
```

Setting the charge limit to 80 when it is already 80 went the other way. The car refuses, with "already_set". That looks like a failure and is not one. So a refusal is also followed by a reading, and if the car is already how you asked, the answer is `"confirmed": true`.

A parked car sleeps most of the day. Asking it anything live gets no answer, and waking it costs battery and about two US cents. Since November Tesla also keeps what the car last reported. `co tesla status` uses that when the car sleeps, and says how many seconds old each part is. Three hours old is fine for the battery. For "did I leave a door open", you may want `co tesla wake --yes` first.

There is no unlock, on purpose. Setting it up takes your own Tesla developer app and a web domain, because we do not want to hold keys to anybody's car.

`co tesla` is experimental, and the pretend car knows only what Tesla's code and documents say. If yours answers differently, write to aaron@openonion.ai with the command and what it printed.
