# Twenty pictures a month

*2026-12-26*

`co figma` could read a design as data: a tree of frames, layers and numbers. An agent building a login page from it had never seen the login page. It also had no way to take an icon out of the file.

Figma has an endpoint for this. You name a layer, it draws the picture and answers with a link to download. We expected a small wrapper, and then read the page on limits. A person with a View or Collab seat gets 20 of these requests a month.

That number changed three things.

One command sends one request, however many layers it names. Before that request, `co` looks at the folder. If a file with that name is already there, it stops and Figma is never asked.

The third came from a trial against a local server that checks every message with Figma's own API description. We let one of two images fail on download. Our first version said "run it again", which would have spent a second request on a picture that Figma had already drawn. Figma keeps each picture for 30 days, so the command now saves what it can and prints the link of the one that failed:

```bash
co figma export <file-key> 12:34 12:56 --format svg --output icons/
```

```json
{"node": "12:34", "link": "https://...", "problem": "Figma made 12-34.svg, but its link answered HTTP 404, ..."}
{"node": "12:56", "saved": "icons/12-56.svg", "bytes": 1037}
```

A pasted link from Figma works as well as an ID, with the frame already in it.

`co figma` is experimental. If it saves the wrong layer, write to aaron@openonion.ai with the command you ran.
