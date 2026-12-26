# Nobody you can see is away

*2026-12-26*

"Can we plan the review next week?" depends on who is on leave. Many companies keep that in BambooHR, and `co bamboohr away` now asks it.

The first question was what an empty list means. BambooHR leaves out people whom your account may not see and says nothing about it. An agent that reads `[]` would tell you that everyone is in.

There is a second way to get a short list. BambooHR's own page about who is out lets each person save a filter, for example one department. Its Python library explains that the interface uses that saved filter as well, unless the request says `filter=off`. A filter saved last spring would shorten the agent's list today.

So `co bamboohr` always sends `filter=off`, and an empty answer says what it can and can't mean:

```json
{"away": [], "holidays": [], "note": "Nothing that you can see. BambooHR leaves out what your account may not see, without saying so, so this does not mean that nobody is away."}
```

Asking for leave had its own trap. A week off with a public holiday in it is four days, and if Friday is a half day in your company it is less again. The preview counts each day from the company's own calendar and shows the sum before anything is sent.

We tried all this on a copy of the interface with invented people, and sent the same eight requests through BambooHR's library to compare. They matched. Our copy was wrong twice, and the library refused its answers until we fixed it.

`co bamboohr` is experimental. If a day is counted wrong, write to aaron@openonion.ai with the command and what it printed.
