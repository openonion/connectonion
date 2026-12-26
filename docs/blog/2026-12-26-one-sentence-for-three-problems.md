# One sentence for three problems

*2026-12-26*

Someone sees an ad for a new roof, types a name and a phone number into a form inside Facebook, and waits for a call. The answer sits in Facebook until somebody looks. An agent could look every hour, if it could read the form.

Meta has an API for this, and `co meta` is a small layer over it:

```bash
co meta lead-forms
co meta leads FORM_ID --since 1d --only full_name,phone_number
```

It needs five permissions, and people get stuck there. While planning the errors we read a forum thread about lead ads. Meta had answered that the object "does not exist, cannot be loaded due to missing permissions", all in one sentence. The person in the thread never found out which half was true, and ended up exporting leads to a spreadsheet.

So `co meta` does not pass that sentence on alone. After a refusal it asks Meta a second question: what may this token do? If a permission is missing, the error names it. If Meta refuses that question too, the token itself has ended. If every permission is there, the error points to the form's ID and to Leads Access Manager, the place where a business limits who sees its leads.

We tried these paths against a stand-in server, and checked the server with Meta's own Python SDK. The stand-in had 130 leads on two pages, and there we decided one more thing. Meta's answers carry a ready-made link to the next page, and that link can hold the access token. `co meta` ignores the link and uses the plain cursor beside it.

`--only` prints just the answers you name, because these are people's phone numbers.

`co meta` is experimental. If Meta refuses you and the error does not help, write to aaron@openonion.ai with the command and what it printed.
