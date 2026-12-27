# The contacts nobody saved

An agent asked to "send Nadia the deck" needs one thing before it can write anything: Nadia's address. On Outlook it could already ask, with `co outlook contact search nadia`. On Gmail there was nothing to ask. The agent searched old mail for her name and hoped the first match was the right Nadia.

So the obvious fix was to copy Outlook's three verbs to Gmail: add, list, search, the same output, the same order of columns. That part took an afternoon, and it would have been nearly useless.

In September we measured the owner's own Google account while fixing nameless people pages. It had zero saved contacts. It also had 385 "other contacts", the people Gmail quietly remembers because the owner once wrote to them. That is how most people use Gmail: nobody types contacts in, the mail does it for them. A search over saved contacts would have answered "no contacts matching nadia" for almost everyone, which is the most confident way to be wrong.

So `co gmail contact search` reads saved contacts first and then the people you wrote to, shows each address once, and says which list it came from. In JSON that's `"source": "saved"` or `"other"`, so an agent can tell a contact someone chose to keep from one Gmail filled in by itself. If the login never granted the other-contacts permission, search reads only the saved ones and doesn't fail.

`add` had its own trap. Agents retry. One that saves a contact, loses the response, and tries again would leave two Nadias behind. Before it creates anything, `add` now looks for that address among the saved contacts. If it's there, nothing is written and the command says "Already saved".

Each command checks for its own permission. Reading needs `contacts.readonly`, adding needs `contacts`, and a login without the right one is told which permission is missing and to reconnect with `co auth google`. The longer test is the next real account. We want to see how often the answer comes from the people someone wrote to rather than the contacts they saved. Our guess is nearly always.
