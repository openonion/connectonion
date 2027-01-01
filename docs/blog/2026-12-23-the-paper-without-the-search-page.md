# The paper without the search page

I asked an agent for recent papers on tool use. It opened a browser, loaded arXiv's search page, read the HTML, clicked a result and read more HTML. The answer was fine. It took a browser session to get a title and an abstract that arXiv gives away through a public API.

`co arxiv` calls that API. There is no account to connect:

```bash
co arxiv search "tool use agents" --category cs.AI -n 5
co arxiv get cs/9901001
co arxiv pdf cs/9901001
```

arXiv answers in Atom XML, with line breaks inside titles and a paper's id buried in a URL. The command turns that into plain JSON, and does nothing cleverer. It does not summarise, because the agent reading it can do that better.

Ids needed the most care. A paper from 1999 is `cs/9901001`, with a slash in it. Used directly as a filename, that would ask for a folder called `cs`. The PDF is saved as `cs_9901001.pdf` instead. People also paste links, so `https://arxiv.org/abs/2401.01234v1` works anywhere an id does.

A bad query has a trap of its own. arXiv sends the error in the shape of a search result: one entry, titled "Error", by an author called "arXiv api core". The HTTP status is 400, so the command checks that first and prints arXiv's own reason. Otherwise an agent could have cited a paper called Error.

I ran all three commands against the live service before writing this, with one id in the new style and one in the old. The tests replay recorded answers, so they need no network.
