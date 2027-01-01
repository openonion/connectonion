# co postcard

Send one real, printed postcard: a photo on the front, your words on the back.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co postcard send --front beach.jpg --message "Thank you!" --to ada.json         # a free preview, saved as postcard.pdf
co postcard send --front beach.jpg --message "Thank you!" --to ada.json --yes   # prints and posts it, and costs money
co postcard status psc_5c002b86ce47537a
co postcard cancel psc_5c002b86ce47537a --yes
```

[Lob](https://www.lob.com) prints and posts the card from the United States.

## Setup

Make a Lob account and copy both keys from its dashboard, under Settings, API Keys.

```bash
co env set LOB_TEST_KEY test_... --secret
co env set LOB_LIVE_KEY live_... --secret
```

The preview uses the test key, and Lob prints nothing for it. `co` refuses a live key in the test place and the other way round.

## The address

A JSON file with Lob's own names:

```json
{"name": "Ada Example", "address_line1": "210 King St", "address_city": "San Francisco",
 "address_state": "CA", "address_zip": "94107", "address_country": "US"}
```

`address_line2` and `company` are optional. `address_country` is always needed: Lob takes an address without a country for one in the US.

**To another country:** Lob asks for a return address in the US on every such card. Give it as `--from sender.json`, in the same shape. Without one, a card to Australia or China can't go out through Lob.

## The preview

Without `--yes`, Lob draws the card and `co` saves both sides as a PDF (`--out`, by default `postcard.pdf`). Look at it before you go on. The answer also shows the address as Lob will print it, the day it should arrive, and what happened to the photo:

- `cut_off_at_the_edges`: how much of the photo is lost, because the card has its own shape.
- `turned_on_its_side`: a tall photo is turned, so the card is held upright to look at it.
- `sharp`: false when the photo has fewer than 1875 x 1275 pixels. Less than half of that is refused.

The message takes the left half of the back. About 450 letters fit, or 200 Chinese characters.

## Cost, and changing your mind

Your Lob account pays for each card. Lob's API gives no price, so look at [lob.com/pricing](https://www.lob.com/pricing). A card to another country costs more.

`send` prints `cancel_before`. Until then `co postcard cancel` stops the card and it costs nothing. New accounts have 4 hours. After that the card is at the printer.

If the connection breaks, repeat the same command. Within 24 hours Lob makes one card for the same photo, message and address.

## Not included

Several cards at once, other sizes, letters, and Lob's own templates.

Sources: [Lob's API](https://docs.lob.com/), [card sizes](https://help.lob.com/print-and-mail/designing-mail-creatives/mail-piece-design-specs/postcards), [other countries](https://help.lob.com/print-and-mail/building-a-mail-strategy/international-mail), [cancelling](https://help.lob.com/print-and-mail/building-a-mail-strategy/managing-mail-settings). Issue [#4279](https://github.com/openonion/connectonion/issues/4279).
