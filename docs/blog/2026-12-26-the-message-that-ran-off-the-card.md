# The message that ran off the card

*2026-12-26*

An agent can write a mail in a second. We wanted it to send something you can put on a fridge, so `co postcard` prints a photo and a few lines through Lob, a company that posts cards on request.

The back of a card is half taken: the address and the stamp need the right side. We allowed 450 characters for the message, which filled about two thirds of the space that was left, and called it done.

Then we set 450 Chinese characters in the same box. A Chinese character is about twice as wide as a Latin letter. The text ended at 5.78 inches on a card that is 4.25 inches high. A limit in characters would have accepted that message and printed most of it.

So `co postcard` counts printed lines. A capital or a Chinese character counts as two letters, a short message gets larger type, and one that doesn't fit is refused before Lob sees it.

```bash
co postcard send --front beach.jpg --message "Thank you!" --to ada.json
```

Without `--yes` that command only draws the card and saves both sides as a PDF. It uses Lob's test key, which prints nothing. `co` also refuses a live key in the place of the test key, because a preview that arrives by post is a poor preview.

Reading Lob's rules brought one more surprise. Every card that leaves the United States needs a return address in the United States. From Sydney to Sydney, that is a strange thing to ask. `co` says it at once, with the option that takes the address.

`co postcard` is experimental. If a card comes out wrong, write to aaron@openonion.ai with the command and the PDF.
