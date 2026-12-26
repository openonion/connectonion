# The door was on the other host

*2026-12-26*

V2EX is where many Chinese developers talk about new tools, and it has an official API. `co v2ex` was going to be a small job: read the reference, ask for the newest topics, print them.

The reference opens with a rule. Every address of API 2.0, it says, lives under `https://www.v2ex.com/api/v2/`. Further down the same page lists `topics/latest`, the newest topics of the whole site. We put the two together and opened the result without a token, expecting a refusal.

We got the site's 404 page, in six languages.

V2EX runs two copies of itself, `www` and `edge`. The help page exists on both, and the two versions differ: the one on `www` never mentions `topics/latest`. The one on `edge` lists it. Asked on `edge`, the same address gave the refusal we wanted:

```json
{"success": false, "message": "Token not found"}
```

So `co v2ex` talks to `edge` for everything.

The reference also has no example of an answer. It names the addresses and leaves out the fields. We could have written down what we guessed and dropped the rest. The command passes on every field V2EX sends instead. It removes the second copy of each text in HTML and shortens profiles to a name.

One thing is left out on purpose. The API lets PRO members post, and members report that accounts are closed for replies written by AI. An agent should not be able to lose your account for you, so there is no command that posts.

```bash
co v2ex latest
co v2ex topic 1201012
```

`co v2ex` is experimental. If it leaves something out, write to aaron@openonion.ai with the command you ran.
