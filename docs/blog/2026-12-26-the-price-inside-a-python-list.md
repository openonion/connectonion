# The price inside a Python list

*2026-12-26*

"Is this a good price?" needs two numbers: today's price and the usual one. SMZDM (什么值得买) is a well-known place to look in China, and its Haina platform opens the data to agents. `co smzdm` asks it:

```bash
co smzdm search "iphone16" --max 6000
```

The example on Haina's own page shows an iPhone at ¥5999. The usual price is there as well, and it took a moment to see how. The answer is JSON, and one field in it is a text that holds a Python list, single quotes included:

```
"price_tags": "[{'title': '常卖价', 'price': '¥5999'}, {'title': '历史最低', 'price': '¥5799'}, ...]"
```

A JSON parser refuses that. In the same answer, a sales count nobody knows is written as `"null"`, a word of four letters that passes for a value. `co smzdm` reads both and prints the comparison as numbers: 5999 today, 5999 usually, 5799 at its lowest. An agent can answer the question from one line.

Reviews had a quieter problem. Haina sorts them with every like in front, and our first draft showed eight points in all. A product with eight common likes would have looked perfect. The limit now counts for each kind, so the dislikes always show.

Haina also runs an MCP server, and the plan was to use that. Its page says a client gets the tool names after connecting, which takes a key. The plain interface has a page for each call with every field, so the command uses that one with the same key.

`co smzdm` is experimental and only reads. If a price is wrong, write to aaron@openonion.ai with the command and what it printed.
