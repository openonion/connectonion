# The note without a chapter

*2026-12-26*

WeRead, Tencent's reading app, published an interface for agents this year. You sign in on its page, copy a key, and an agent can see your shelf, your highlights and how long you read. We wanted one thing from it above all: a year of highlights as Markdown files that go straight into Obsidian or Notion.

`co weread highlights` asks two questions, because WeRead keeps two lists. One holds the sentences you marked, together with the names of their chapters. The other holds what you wrote yourself. A thought belongs under the sentence it was about, and both lists carry the same position numbers, so they can be joined.

Our trial server had a book with 130 thoughts and no highlights, and the export looked wrong. A thought in a chapter where nothing was highlighted arrived with a chapter number and no name. It landed under a heading called "Another chapter", behind everything else. The names only cover chapters with a highlight. Now the command fetches the table of contents when a note needs it, and the note goes where the book has it.

```bash
co weread notes
co weread highlights <book-id> --output notes.md
```

Reading the interface turned up a second decision. With every search, WeRead asks for the user's original question and a short summary of the conversation. An agent's conversation can hold anything. `co weread search` fills that field with the search words and sends nothing more.

`co weread` only reads, and it is experimental. If a note ends up in the wrong place, write to aaron@openonion.ai with the command and what you expected.
