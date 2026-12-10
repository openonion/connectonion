# One link for IT

An assistant for a company director was meant to read two organisations' mail,
calendars and Teams: his own company's and a sister company's. Most companies
block employees from approving apps, so the second organisation's IT admin
needed to approve OpenOnion once. We sent him a consent link we had put
together by hand. He clicked Accept and landed on a line of JSON:

```
{"detail":"Invalid or expired state"}
```

He told us it had failed, and asked to try again in person next week.

Three things were wrong, and only the first was visible.

**The page.** Microsoft sends an admin back to the app's reply address, which
is our sign-in callback. That callback only knew the `co auth microsoft` flow,
which carries a `state`; an admin's answer has none. It now answers with a page
that says *Approved* and names the tenant, or gives Microsoft's error code and
who can approve.

**The link.** The hand-built link used Microsoft's older consent endpoint,
which approves only what the app registration lists. `co auth microsoft` asks
for more than mail: OneNote, OneDrive, SharePoint, Teams chats, To Do. If the
registration's list were short, the admin would approve, every user would
still be refused, and nobody could see why. There is now one link,
`/api/v1/oauth/microsoft/admin-consent`, that names every scope the CLI asks
for. Approve once and nobody is asked again.

**The command.** When Microsoft said "Need admin approval", `co auth
microsoft` said only that IT might need to approve OpenOnion. It now prints the
link while it waits, on a refusal and on a timeout, so the person signing in
forwards it instead of asking us.

What we could not measure: Microsoft checks the scopes and the reply address
only after an administrator signs in, so the first real approval is the end to
end test. The two organisations stay two sign-ins, one env file each.
