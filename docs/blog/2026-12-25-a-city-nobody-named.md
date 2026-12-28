# A city nobody named

`co meituan search "外滩附近的酒店"` looks like a complete question. A person reading it knows the Bund is in Shanghai. Meituan's search tool has a separate field for the city, and when nobody fills it in, it uses Beijing.

An agent would not notice. It would get an answer, in the right format, about the wrong place.

So the new `co meituan` command asks for `--city` every time. Leave it out and the command stops with one line, before anything is sent. That is the only strict thing about it.

The rest is thin on purpose. Meituan already publishes a search tool for agents, `ht-ai-open`, and `co` runs that tool once per question and prints its JSON unchanged. It finds hotels, sights, trains, flights and holiday packages. It books nothing. `co meituan` uses a token that you make on Meituan's developer site; `co` stores it encrypted and never puts it on the command line.

Sports venues and arcades are not in that search, and the help says so. Otherwise someone asks for a badminton court and gets a hotel next to one.

Two details came from reading the tool before wrapping it. It waits up to two minutes for an answer, and our wrapper used to give up after thirty seconds, so this command waits longer. And a query that starts with a dash would have been read as an option, so the question is passed as one piece.

One thing is still open: whether a token from the developer site suits this tool. The issue stays open until that has been tried.
