# The word that was already in the deck

*2026-12-26*

`co` has many commands, and a list of commands does not tell anybody what to do on a Tuesday evening. So we wrote three everyday recipes: what you pay every month, the new words of an article as Anki cards, and what a paper letter wants from you. A recipe is a page that an agent reads and follows.

We followed each one step by step, with made-up mails and a made-up letter. The cards went into a real Anki.

The first step for a new word is to look it up, so that nobody learns it twice. Our deck held one French card, "le chat". Searching for `front:chat` found nothing, because Anki compares the whole front of the card. The agent would have added the cat a second time, and Anki would have let it, since "chat" and "le chat" are different fronts.

`w:chat` looks for the whole word anywhere on the card and finds it. That is the line in the recipe now. Chinese and Japanese have no spaces between words, so they get a line of their own.

The letter was a water bill, drawn a little crooked like a photo. Fourteen days from its date fell on a Saturday, so the answer became the Friday before. It also held a second date in small print, for objections. Our recipe had asked for "the date", and now it asks for both.

```bash
co copy everyday
```

Each recipe ends with what it never does. It does not pay, cancel or answer. A test reads the pages and checks that every command in them exists and takes the options they give it, so a recipe cannot fall behind the program.

The recipes are experimental. If one goes wrong, write to aaron@openonion.ai with what you asked.
