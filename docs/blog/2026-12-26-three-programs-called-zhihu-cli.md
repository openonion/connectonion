# Three programs called zhihu-cli

*2026-12-26*

Zhihu (知乎) is where many Chinese developers ask which agent framework to use. It now has an open data platform, with an official command line for agents, `zhihu-cli`. The plan for `co zhihu` was a thin layer on top: run that program, print its answer, and when it is missing, print how to install it.

So we looked for the install step. npm has a `zhihu-cli`. PyPI has one too. Neither is Zhihu's. The one on npm describes itself with "safe account workflows, and publishing", and Zhihu's own documents name no way to publish.

The official one comes as a zip file from Zhihu's site, meant to be handed to an agent as a skill. Its page says what it can do and leaves out the names of its commands.

A layer that runs whatever is called `zhihu-cli` on your computer could hand your account to a stranger's program. The same documents describe the platform's web API in full, with every field, limit and error code. `co zhihu` uses that, and no other program.

Reading the limits changed one more thing. Answers that Zhihu cannot show are filtered out after a page is counted, so a page can come back empty while more follow. An agent that stops at an empty page reports a question nobody has answered. `co zhihu answers` goes by Zhihu's own end mark and prints the command for the next page. This is a made-up question with 21 answers:

```json
{"answers": [], "in_total": 21, "next": "co zhihu answers 123 -n 20 --offset 20"}
```

`co zhihu` is experimental and only reads. If an answer looks wrong, write to aaron@openonion.ai with the command you ran.
