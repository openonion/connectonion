# Connected, but no key

`co env set` can lock a key away: add `--secret`, and it is stored encrypted instead of in a plain text file. We recommend it for keys you would not want to read aloud on a call.

Then you start an agent on that key, and it says "OpenAI API key required."

The odd part is that another command had just said the opposite. `co rem config models` asks each provider what it offers, and there OpenAI showed as connected. Two parts of the same program looked for the same key and disagreed.

The model code read the process environment. The encrypted store is never copied there, on purpose, because anything in the environment is handed to every program an agent starts. The provider list used our own lookup, which checks the environment, then the settings file, then the store.

So the fix is one word in eight places: the models now use that lookup too. OpenAI, Anthropic, Gemini, Groq, Grok, OpenRouter and Mistral all find a key saved with `--secret`, and so does transcription. A key in your shell still wins, and so does one passed in code.

A host also tells you at start which key pays for its model calls. For a saved key it would have said "set in the agent's own code", so it now names the setting and says how it was saved.

This is the second time we fixed this mistake in two days. The chat platforms had it yesterday.

It was checked with made-up keys. No model was called.
