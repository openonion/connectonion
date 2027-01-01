# The token that was shorter than a day

For years the way to read your own Garmin runs from a script was a library that signs in as if it were the app. We do not build on those. Since October 2026 Garmin gives any person a key to their own data, with a small Python client to show how it is used. So `co garmin` exists now: activities, sleep, heart rate, one recording as a file.

The key ends. You choose 30 days to a year when you make it, and an agent that reads your sleep every morning will meet that day. We wanted to say so in advance, but nothing in Garmin's guide lets a program ask how long a key has left.

There is a hint in the same guide. The key is traded for a token that lives 24 hours, "or until the key expires, whichever comes first". A token with ten hours in it therefore belongs to a key with ten hours left. `co` reads that time and tells you. It costs no extra question to Garmin.

To check our reading of the rest, we put a small server in place of Garmin and sent it the same questions twice, once with Garmin's client and once with ours. The addresses matched. One header did not, and we changed ours.

The recording was tested with a real file from Garmin's own FIT kit. It arrives in a ZIP. If you ask for `run.fit` and the original turns out to be a GPX, you now get a sentence and no file, because a file with the wrong ending fails later, in another program.

The [guide](../cli/garmin.md) starts with what happens to the data.
