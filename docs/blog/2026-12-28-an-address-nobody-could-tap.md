# An address nobody could tap

`co bluesky post "New release: https://docs.example.com"` published exactly that, and the address was plain text. Nobody could tap it. Bluesky does not look for links in a post. The program that posts has to say where each one starts and ends.

It counts in bytes, not in characters. In "新版本 🎉 https://…" the address starts at character 6 and at byte 15. Count characters and the link lands on the wrong part of the text.

`co bluesky post` now marks each address, and leaves out a full stop or a closing bracket that belongs to the sentence. To check it, we took 900 public posts and ran their text through the same code. 157 of them spelled out a full address. In 154 our marks were exactly where the authors' own apps had put them. The other three had no marks at all: their addresses are plain text on Bluesky today.

Posting was also a one-way street. Now there is a way to hear back and answer:

```bash
co bluesky replies
co bluesky reply at://did:plc:abc/app.bsky.feed.post/3kabc "Thanks!" --yes
```

A reply has to name two posts: the one it answers and the first one in the thread. The command looks both up, so an answer deep in a conversation stays in that conversation. If the post is gone, nothing is published.

We have not published through these commands on a real account yet. The formats come from Bluesky's published schemas and from public posts.
