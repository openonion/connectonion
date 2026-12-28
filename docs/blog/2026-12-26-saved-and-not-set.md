# Saved, and not set

*2026-12-26*

`co env set TELEGRAM_BOT_TOKEN ... --secret` says the token is encrypted, and `co env get` reads it back. Then `co telegram check` says the token is not set. Discord said the same. So did Feishu and Lark, whose own setup page tells you to save the app secret with `--secret`.

A plain setting lives in a file that `co` loads into its environment when it starts. An encrypted one stays out of there on purpose, so that every program `co` starts does not inherit it. A command that looks only at the environment will never see it. We had written one function that looks in both places, and moved Linear, Canny and Slack to it. The older chat platforms kept looking where they always had.

We found it by saving a made-up token and running the command that needs it, in that order, the way a person would. Each half had its own tests, and each half passed. The new test does both: it puts a value in the encrypted store and asks each platform whether something is missing.

There is more of this. Model keys such as `OPENAI_API_KEY` are still read from the environment only, so for now they have to be saved without `--secret`.

A message that says "saved" is a promise made for whoever reads the value later. The place to test it is there.
