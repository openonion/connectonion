# The score that asked for a number

An agent on `o4-mini`, the default model for a direct OpenAI key, did its work with `plugins=[eval]` turned on, and then `agent.input()` raised. The task had finished. The failure came from scoring it (#2701).

The eval plugin asks the agent's own model two side questions: what success should look like, and whether the turn got there. Both pinned a temperature, `0.2` and `0`, so the same turn would be scored the same way every time. OpenAI's reasoning models, the o-series and the gpt-5 family, accept only their default temperature and answer anything else with a 400. The first refusal was caught and logged. The second one came from a fallback that asked for the expectation again, had no `try` around it, and took the finished turn down with it.

A contributor, @sarankumar1325, found both halves in #2704. Their fix for the second half is in this change as they wrote it: a refused fallback costs the expectation, not the turn.

For the first half they removed the temperature from the plugin for every model. That stops the 400. It also means every model, not just the ones that refuse, scores at its provider's default, often 1.0. A turn could pass on one run and fail on the next, and the run history that compares evaluations across runs would be comparing noise. The users who never hit the bug would pay for the fix.

So the fix moved to where the model is known. The client already drops the sampling parameters Gemini 3.8 Flash no longer takes. OpenAI reasoning models now get the same treatment, directly, through OpenRouter, and on managed `co/` keys: the temperature is left out for them and nobody else, and `temperature=1`, the one value they accept, still goes through. The plugin keeps asking for `0`. `co ai`'s system reminder, which pinned `temperature=0` on the agent's model the same way and lost its reminder quietly instead of failing, is fixed by the same change.

The lesson is about where a compatibility rule belongs. A plugin cannot know every model it will be handed, and asking it to choose the safe value for all of them means the strictest model sets the behavior for everyone. The client knows which model it is talking to, so it is the one place that can make an exception without spreading it to other models.

What we did not check: a live call to each model. The tests stop at the request and look at what would have been sent.
