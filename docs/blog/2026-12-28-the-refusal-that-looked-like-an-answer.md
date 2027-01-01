# The refusal that looked like an answer

*2026-12-28*

An agent asked `co/gemini-4-hydrogen` a question and got back a message in
Chinese about account verification. It looked like a broken model, or something
worse. It was our own server, saying that Gemini 4 is retired.

The client already had a clear error for this. `ModelRetiredError` names the
model and the one to use instead, and it waits for a 410 from the server. Three
days ago we wrote that no live call had been made to check it. This is the live
call:

```text
POST /v1/responses          410  model_retired
POST /v1/chat/completions   200  the notice, as the assistant's message
```

Agents use the second one. A 200 with text in it is an answer, so the agent
passed the notice on as the model's reply, and the clear error never ran.

The client knows the three retired names, so it now raises the error before it
sends anything. If the server retires another model later, the 410 still works.

The second refusal was about money. An account with a balance asked for another
model and got a 403. That is the rule: only a purchase opens the other models,
and credit you were given does not count, whether it was a bonus, a grant or a
transfer. But the message said "free credits" to someone looking at a balance
well above zero. It now says that a balance can be there and still not cover
the model.

Both changes need an upgrade. Previews 1.9.9a8 and 1.9.9a10 have Gemini 4 as
their default model, so they show the notice until you upgrade to 1.9.9a11 or
later, or name `co/gemini-3.6-flash` yourself.
