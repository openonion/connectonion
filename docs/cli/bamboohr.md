# co bamboohr

See who is away, ask for your own leave, and check a new colleague's welcome papers in BambooHR.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co bamboohr away --next 14d                       # names and dates, and company holidays
co bamboohr balance                               # your own leave, by kind
co bamboohr balance --on 2027-01-22               # what you will have on that day
co bamboohr request --from 2027-01-18 --to 2027-01-22 --type Vacation         # a preview
co bamboohr request --from 2027-01-18 --to 2027-01-22 --type Vacation --yes   # goes to approval
co bamboohr onboarding "Mia"                      # welcome papers: sent, opened, finished
```

## Setup

In BambooHR, open your account menu and make a key under API Keys. If the menu has no such entry, ask your BambooHR admin. Then save the first part of your company's address, and the key:

```bash
co env set BAMBOOHR_COMPANY acme                  # for acme.bamboohr.com
co env set BAMBOOHR_API_KEY <key> --secret
```

The key can do in BambooHR what you can do there.

## Staff records

- `co bamboohr` never asks for pay, bank details, ID numbers, health, home addresses or performance notes. It has no command that changes or deletes a record.
- `away` prints names and dates, and not the kind of leave.
- `balance` and `request` are only for the person who owns the key.
- Nothing is saved on your computer.
- What an agent reads goes to the model that you chose. Check your company's rules on staff records first.

## What an empty answer means

BambooHR leaves out what your account may not see, and does not say so. So when `away` finds nobody, it prints "Nothing that you can see" with a note.

`away` also ignores the filter that you may have saved on BambooHR's own Who's Out page. With that filter on, colleagues outside it would be missing.

## Asking for leave

`--type` takes the name that your company uses. A wrong name prints the ones you may ask for.

The preview lists every day with its hours or days. It uses your company's working week and leaves out weekends and company holidays. It also shows how much leave you would have on the last day before this request. `--yes` sends the request into the normal approval, and it stays a request until someone approves it. Leave that you already have in the same time stops the command.

Half days and cancelling are done in BambooHR.

## New colleagues

`onboarding` says whether the welcome papers were sent, opened and finished, and what they ask for: personal details, a photo, answers about themselves. The result echoes your search as `query`. If several people match, try a full name. The command keeps directory names and job titles out of the results. BambooHR shows the single onboarding tasks only on its own pages.

Sources: [who's out](https://documentation.bamboohr.com/reference/get-a-list-of-whos-out-1), [time off](https://documentation.bamboohr.com/reference/time-off), [BambooHR's Python SDK](https://github.com/BambooHR/bhr-api-python). Issue [#4375](https://github.com/openonion/connectonion/issues/4375).
