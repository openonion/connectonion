# Sign in with a password the agent never sees: `co vault`

**Experimental, macOS only.** Tested with made-up entries, not yet with a real Keychain or a real dialog. Try it on an account you don't mind losing first.

An agent that has to sign in somewhere asks for a login by name. You get the question on your Mac's screen. On your yes, `co` types the password into the page itself. The agent learns whether it worked, and never gets the password.

The logins are the ones on REM's Keys page (`co rem open` → Keys), where you can import them from Chrome, Edge, Brave, the Keychain or another password manager's export. The passwords stay in the macOS Keychain.

## Use it

```bash
co vault find acme
```

```text
acme-mira    mira  app.acme.example
acme-deploy  -     (no site saved, fill cannot use it)
Next: co vault fill acme-mira -t <tab> --for "<why>"
```

Open the site's sign-in page in your own [browser tab](browser.md), then:

```bash
co browser tab open billing --who billing-agent --for "December invoices"
co browser -t billing go_to https://app.acme.example/login
co vault fill acme-mira -t billing --for "download the December invoice"
```

```text
submitted at app.acme.example. The page is now https://app.acme.example/invoices
This yes is used up.
```

What the owner sees:

```text
Sign in to app.acme.example as mira?

Who: "billing-agent", working on "December invoices"
Why: "download the December invoice" (its own words)

co fills in the password from your Keychain. The agent never sees it, and stays
signed in on this site afterwards.

                                               [ No ]  [ Yes, once ]
```

| Exit code | Meaning |
|---|---|
| 0 | The form was sent and the site moved on |
| 1 | No, or it didn't work. The message says which. |
| 2 | Something is missing from the command |
| 3 | No answer within 75 seconds. Run the same command again later. |

## What one yes covers

- One sign-in, on that site, in that tab. The next one is a new question.
- Nothing after the sign-in. The browser keeps the login, as it always does, so the agent stays signed in there.

## What `co` checks before it asks

- The page's address is the one saved with the entry: the same host, over https. `app.acrne.example` is not `app.acme.example`, and neither is `login.acme.example`.
- The form sends to that same site, and doesn't put the password in the address.
- It is a sign-in form, not one that sets a new password.

If one of these fails, you aren't asked. The page is checked again after your yes.

## Where the password does not go

The command carries the login's name, never the password, and no output or log of `co` has it. `co` holds the tab
while it types and sends, so no other command can look at the page in between. If the site doesn't let it in, `co`
empties the field before it lets go. `co approvals --class credentials` shows each question and what came of it.

## What it can't do

- **It isn't a wall against a program already running as you.** An agent with a shell or with control of the page that sets
  out to steal a password can still look for one. This keeps passwords away from an ordinary agent doing ordinary work.
- Someone has to be at the Mac to say yes.
- One-time codes, forms inside a frame, passkeys and API keys don't work yet.
- The site a login belongs to comes from its Keys page. Read the site in the question before you say yes.
