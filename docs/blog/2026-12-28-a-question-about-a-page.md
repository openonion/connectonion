# A question about a page

`co fetch` reads a web page. Add `--prompt` and it answers one question about the page instead of printing all of it.

```bash
co fetch https://docs.example.com/install --prompt "What comes first?"
```

The question went to `co/gemini-3.8-flash`, a name written into the tool in September, when that was everybody's default. The default has moved since. Today an account that has not bought credit can call one model, `co/gemini-3.6-flash`. So on a new account `co fetch` read the page, asked the wrong model, and answered that you need to buy credit. The `web_fetch` tool that agents use did the same.

It no longer names a model. It uses the default, like the rest of ConnectOnion, so the next time the default moves this moves with it. The pull request review action still has to name one, so it now names the free model, and a test checks that the name stays on the free list.

We found it through our own website. A check there asked for `co/gemini-3.7-flash` and failed three pull requests for the same reason.
