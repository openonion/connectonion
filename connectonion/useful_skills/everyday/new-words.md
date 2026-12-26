# New words: today's reading becomes Anki cards

Result: up to ten cards, each with a word, its meaning and the sentence it came from.

## Needs

Anki open on this computer, with the AnkiConnect add-on (code 2055492159), and a deck. `co` cannot make a deck: if the language has none, ask the person to create it in Anki.

## Ask first

The text (a file, a link or pasted words) and the level, if you do not know it. Take the language of the meaning from the language they write to you in.

## Steps

1. Get the text. For a link: `co fetch https://example.com/article`
2. Choose at most ten words that are useful at this level. Leave out names. Write each as a dictionary has it: a noun with its article, a verb in its base form.
3. See the decks, then look up each word without its article:

   ```bash
   co anki decks
   co anki search "w:chat" -n 5
   ```

   `w:` finds the whole word inside any field, so "le chat" is found as well. `front:chat` finds only cards whose front is exactly "chat". For Chinese and Japanese, which have no spaces, use `"front:*犬*"` and look at what comes back. `"total": 0` means the word is new.
4. Show the list: word, meaning, sentence. Let the person strike words out.
5. Add the words that are left, one command each, with today's date as the tag:

   ```bash
   co anki add "French" "le chat" "the cat<br><i>Le chat dort.</i>" --tag co-2026-12-26 --yes
   ```

   A card is HTML: write `<br>` for a new line, and `&lt;` for a "<" that belongs to the text. If Anki is not set to English, its note type "Basic" has another name; give it with `--model`.
6. Check with the tag: `co anki search "tag:co-2026-12-26" -n 20`. The total is the number of cards added that day.

## Answer

The number of new cards, the deck, and the words you left out because a card exists. Say how to undo it: in Anki, Browse, search for the tag, delete.

`co anki sync --yes` brings the cards to the phone. Offer it. It needs an AnkiWeb account signed in inside Anki. Anki may ask on the screen which side to keep, and that choice is the person's.

## Never

Do not change or delete cards that were there before. Do not make a second card for a word that has one. Do not invent a sentence: quote the text, or leave it out.
