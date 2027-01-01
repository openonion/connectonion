# The default that had been switched off

`auto_debug_exception()` promises that when your program crashes, a model looks
at the live variables and tells you why. Its default model was `o4-mini`, and
OpenAI switched `o4-mini` off on October 23. After that date the helper could
only add one grey line under the traceback, starting with "AI analysis failed".

It was not the only one. `co auth` told people what a purchase would unlock:
`co/gpt-5`, `co/o4-mini` and `co/claude-sonnet-4`. By December 11 their own
providers had shut down all three.

## What changed

- `co auth` and the docs lists offer only models that still exist.
- The debug helpers use the same default as every Agent, `co/gemini-3.6-flash`.
  They used to need an `OPENAI_API_KEY`; now they use your ConnectOnion sign-in.
- `OpenAILLM`, `AnthropicLLM`, `GroqLLM` and `OpenRouterLLM`, created without a
  model name, pick one that is still served.
- With your own OpenAI key, `Agent(model="gpt-6-luna", tools=[...])` can call its
  tools. OpenAI's Chat Completions accepts tools on the newer models only with
  reasoning turned off, and reasoning is on by default. We now turn it off when
  tools are sent and you have not chosen a level yourself.

If your own code names one of the three, it needs a new name too.
