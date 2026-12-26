# "Ask" means two things

We ran the Trust Agent on a real Host for the first time today, with an invented notebook. It answers an agent's questions from what you decided before, and sends the rest to you.

Most of it went as planned. A "never" line stopped a question about somebody's salary. A question about paying for a domain came to the owner without a model call. Then we set the provider to one that was not signed in on that computer, and got this:

```
ask  the Trust Agent could not answer: RuntimeError
```

The answer was right. A judge that can't work must never turn into a yes, so the owner is asked. But "ask" now stood for two things: your rules don't settle this, or nobody was there to read them. The second one is yours to fix, and the line didn't say how. Someone could go on answering every question by hand and conclude that the Trust Agent isn't much use.

The command now adds the first line of what the provider said, for example that its program was not found and where it looked. The record keeps the same line, with keys taken out.

A Host with no model for the Trust Agent at all had the same silence. It says so when it starts now, with the line to add.

When a system falls back to the safe answer, it should also say that it fell back, and why.
