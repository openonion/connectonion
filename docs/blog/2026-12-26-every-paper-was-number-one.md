# Every paper was number one

*2026-12-26*

Ask a language model for a reference and it can write one that looks right for a paper that does not exist. Researchers already keep the real ones in Zotero, and the Zotero app answers other programs on the same computer. So `co zotero` searches that library and lets Zotero write the citation.

We ran Zotero 11 with three papers in it. In APA the answer was good: `(Lewis et al., 2020)`, and a full entry for the reference list. We used Zotero's own Copy Bibliography on another paper, and its text matched ours word for word.

Then we asked for IEEE. Watson and Crick came back as `[1]`. So would any other paper. IEEE numbers papers in the order a text cites them, and Zotero was asked about one paper at a time. An agent that pasted five of these would produce five references, all called `[1]`. The command now recognises a numbered style and tells the agent to put in the paper's own number.

```bash
co zotero search "retrieval augmented generation"
co zotero cite AYHG4PMQ --style ieee
```

Searching had a gap too. We saved a PDF, put its text into Zotero's search index, asked for papers that mention a word in it, and got nothing. Zotero had found the PDF, but we had asked for papers only, and a PDF is filed one level below its paper. `--everywhere` now takes whatever Zotero finds and climbs to the paper above it.

Notes go the other way, into the library. Zotero asks the person at the computer first, in its own window, and Deny leaves everything as it was.

`co zotero` is experimental. If a citation differs from the one Zotero gives you, write to aaron@openonion.ai with both.
