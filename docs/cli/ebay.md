# co ebay

From photos of something you don't need to a listing on eBay, with a private draft in between.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co ebay category "film camera"               # find the category
co ebay category 15230                       # what it asks for: details and conditions
co ebay draft ./front.jpg ./back.jpg --title "Canon AE-1 film camera" --description "Works. Small dent." \
  --price 180 --category 15230 --condition Used --detail Brand=Canon --yes
co ebay publish <draft-id> --yes             # now anybody can buy it
co ebay listings
co ebay end <draft-id> --yes
```

`draft`, `publish` and `end` print a preview until you add `--yes`.

## eBay and AI, before you start

- eBay's user agreement, in force since February 2026, bars automated means and names bots driven by language models, unless eBay permits them ([report with the text](https://www.valueaddedresource.net/ebay-bans-ai-agents-updates-arbitration-user-agreement-feb-2026/)). Using eBay's official API with your own approved keys may be such a permission. The text does not say so.
- eBay's [API licence](https://www.edp.ebay.com/join/api-license-agreement) bars training AI on eBay's content.
- `co ebay` only uses the official API, on your own account. Whether to use it is your decision.

## Setup

1. Join [eBay's developer programme](https://developer.ebay.com) and make a key set. Under User Tokens, add a redirect address; eBay gives it a name, the RuName.
2. Save four settings:

   ```bash
   co env set EBAY_CLIENT_ID <id> --secret
   co env set EBAY_CLIENT_SECRET <secret> --secret
   co env set EBAY_RUNAME <name>
   co env set EBAY_SITE EBAY_AU          # or EBAY_US, EBAY_GB, EBAY_CA, EBAY_DE, EBAY_FR
   ```
3. Run `co ebay connect`, open the link, agree, and give the address you land on to `co ebay connect '<address>'`.

Keys from eBay's sandbox have `SBX` in the ID. With those, `co` only talks to the sandbox, where buyers and money are not real.

On eBay you also need business policies for postage, payment and returns (account settings, Business policies). With several of one kind, `co` lists them and you name one with `--policy <id>`. eBay also wants to know where you post from: add `--postcode 2000` to the first draft.

## The draft

- **Photos:** 1 to 24, at least 500 pixels on the longer side. `co` writes each one new before it uploads it, without the place, time and phone that the camera stored in it. HEIC photos have to be saved as JPEG first.
- **Condition:** every category has its own words. Use one that `co ebay category <number>` prints. A worn camera is `Used`; `Good` is another condition, which only some categories have.
- **Details:** the ones a category requires. `co` refuses a draft that lacks one and names it.
- **The same photos are the same draft.** Run the command again with another price or text and the draft changes. It also finds a draft whose ID you never saw because the connection broke. When the listing is online, `draft` refuses to touch it.

The photos don't show everything. Before `publish`, ask the seller about faults, age and what is in the box.

## The listing

`publish` shows title, text, photos, condition, price, postage and eBay's listing fees, and with `--yes` puts it up at a fixed price until it is sold or ended. eBay's share of a sale is not part of the listing fees. `end` takes an unsold listing down and leaves the draft.

`listings` shows only what was made through this API, so nothing that you listed on eBay's own site.

Not included: messages from buyers, auctions, offers, several pieces of one item, price suggestions, buying and searching.

Sources: [what a listing needs](https://developer.ebay.com/api-docs/sell/static/inventory/publishing-offers.html), [conditions](https://developer.ebay.com/api-docs/sell/static/metadata/condition-id-values.html), [sign-in](https://developer.ebay.com/api-docs/static/oauth-consent-request.html). Issue [#4351](https://github.com/openonion/connectonion/issues/4351).
