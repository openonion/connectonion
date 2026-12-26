# Twenty-four tools, one route each

*2026-12-26*

Many Chinese-speaking users keep documents in Yuque and quick notes in flomo. Both companies publish a server for agents, and our plan was to run Yuque's npm package and put a few plain commands on top.

Its README has a line that changed the plan: each tool maps to exactly one Yuque API route. Searching is one web request. So is reading a document, and so is adding a note. `co yuque` now makes those requests itself. It needs no Node.js, and it is one file of about a hundred lines.

Yuque's package still did a job for us. We wrote a small copy of the server to test against, and a copy written by the people who test with it proves little. So we let Yuque's own program talk to it first. It searched, opened a document and saved a note there. Then `co yuque` did the same.

```bash
co yuque search "onboarding"
co yuque show <id>
co flomo add "Ask three users about pricing" --yes
```

Reading that source also showed what an empty answer means. A sheet or a board comes back with a title and no text. `co yuque show` says that the document may be a sheet and gives the link to open.

flomo was the other way round. Its guide has the address and the token and never names a tool. `co flomo` asks the server for its list and uses the one note tool that takes a text and nothing else. We tried it with three invented sets of names. Two worked, and with the third it refused and showed how to look.

Both are experimental. If one picks the wrong thing, write to aaron@openonion.ai with the command and what it printed.
