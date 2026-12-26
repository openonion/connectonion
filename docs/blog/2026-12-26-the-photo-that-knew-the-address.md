# The photo that knew the address

*2026-12-26*

The old camera stays in the drawer because writing the listing takes half an hour. An agent can look at the photos, write the text and hand it all to eBay. `co ebay` does the last part.

We tried it with two photos from a public collection of test pictures. The first is an ordinary snapshot, 640 by 480. Its file also says 43° 28' 2.8" north, 11° 53' 6.5" east, a spot in Italy, exact to a few metres. A phone writes the same thing into a picture of a camera on the kitchen table, and a listing on eBay is open to everybody.

We don't know what eBay does with that note. So `co ebay draft` writes every photo new before it uploads it. We opened the file that arrived on the other side: same picture, right way up, and none of the notes.

The word for the condition had a trap as well. eBay lists a camera as Used. Its programming interface wants a word instead, and [its own table](https://developer.ebay.com/api-docs/sell/static/metadata/condition-id-values.html) translates Used to `USED_EXCELLENT`. There is a `USED_GOOD` too, which sounds more honest for something with a dent, but that one means Good, a condition many categories do not have. `co` asks the category for its words, and the seller picks one of those.

Then we broke the connection just after a draft was made. The draft's name comes from the photos, so the same command found it again and changed its price. There was still one draft.

Publishing is a separate command, with a preview. `co ebay` is experimental. If it gets something wrong, write to aaron@openonion.ai with the command and what it printed, without your keys.
