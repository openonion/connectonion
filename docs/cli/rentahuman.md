# co rentahuman

Post a paid task for a person on [RentAHuman](https://rentahuman.ai), choose who does it, and pay when it is done.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co rentahuman post "Photograph a shop front" \
  --what "Take three daylight photos of the bakery on King Street before Friday noon." \
  --done "Three sharp photos in which the sign can be read" \
  --pay 25 --hours 1 --category creative-gigs --city Sydney --country AU
co rentahuman bounties                       # the tasks you posted, with their IDs
co rentahuman applicants BOUNTY_ID           # who applied, with reviews and paid jobs
co rentahuman accept APPLICATION_ID          # hire one of them
co rentahuman message CONVERSATION_ID "..."  # write to them; without a text, read what was said
co rentahuman release HIRE_ID                # see the work, then pay
co rentahuman cancel BOUNTY_ID               # see what comes back, then end the task
```

Every command that changes something shows a preview first, and does it with `--yes`.

## Setup

Make an API key at rentahuman.ai/account/api-keys, add money to the wallet there, and save the key:

```bash
co env set RENTAHUMAN_API_KEY <key> --secret
```

## What it costs

`--pay` is what one person gets, in US dollars. RentAHuman adds an 18% fee. The preview of `post` asks RentAHuman for the exact total and posts nothing:

```json
{"preview": "post a public task", "target": {"total": "29.50 USD", "worker_gets": "25.00 USD", "fee": "4.50 USD", "people": 1}, ...}
```

With `--yes` the total leaves the wallet at once and is held until you release it. If the wallet is short, the task is saved as a draft and the answer has a link where it can be paid.

- `release` can't be undone. Its preview shows the work and gives a command that pays for that submission only, so work sent in later isn't paid unseen.
- `cancel` shows what comes back and what people already hired keep. The preview's token lasts 5 minutes, and the task ends only at the amounts it showed.
- If the answer to `post --yes` gets lost, run the same command again. The same words on the same day (UTC) count as one task, so it can't be paid twice. To post a second one that day, change a word or use `--spots`.

## Fair to the person who does it

- `co` adds "An AI agent posted this for the account's owner." to every task. RentAHuman's terms forbid an agent to pass as a person.
- The text is public. Leave out home addresses and phone numbers, and send them with `message` after hiring.
- Say what, where, when, and what proof you need. Offer fair pay for the time.
- Never ask for ID documents, passwords or one-time codes. Never post anything dangerous, illegal or against a site's rules, such as buying reviews.

Not included: hourly pay, shifts, bonuses, pictures in the task, disputes, and adding money to the wallet.

Sources: [API reference](https://rentahuman.ai/api-docs), [terms](https://rentahuman.ai/terms). Issue: #4323. In mainland China, see [co uupt](uupt.md).
