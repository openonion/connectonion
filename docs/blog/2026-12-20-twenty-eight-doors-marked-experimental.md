# Twenty-eight doors, each marked experimental

In October we wrote twenty-three small connectors in one afternoon: Google Docs, Airtable, Trello, HubSpot, Zendesk and the rest. Each was the smallest thing that worked against the provider's documented API. Then the branch sat. Nobody had an account for most of the services to test them on, and nobody wanted to ship a command that had never touched the real thing. By December, five of the twenty-three had been rebuilt properly on main (Sheets, OneDrive, Notion, Asana, Jira), and the other eighteen had gone two and a half months without a single user.

The turn came from the owner: these are experiments, and we haven't tested them. Ship them anyway, say so in the help, and let the people who do have a HubSpot account tell us what breaks. Real accounts don't come from waiting. They come from users.

So that's the rule now. Every one of these groups opens its `--help` with "Experimental:", says it hasn't been tested against a real account, and gives the issues page. A test walks all of them and fails if one forgets. Every write previews first and only goes through with `--yes`, so finding out what a command would do costs nothing. Ten connectors that had issues but no code at all joined the eighteen. Google Tasks, Meet and Teams transcripts, Maps, Hostaway, Guesty, Xero, and posting to Bluesky, Mastodon, Reddit and LinkedIn: twenty-eight in all.

Twenty-eight new top-level commands had a cost we only noticed because a test caught it. `co init` writes a list of every command into the user's own CLAUDE.md and AGENTS.md, one line each, so every agent session starts out knowing what `co` can do. Twenty-eight more lines would have grown that list by a third, from about 6,500 characters to 8,700, paid on every turn by every agent, mostly for services the user doesn't have. Now the experiments share one line: their names, the word experimental, and "read co <name> --help first". An agent that needs Trello finds it. One that doesn't pays for a dozen words.

Two details came from the older code meeting the newer. The October Confluence connector wanted its own `ATLASSIAN_*` settings even though `co jira` already stores the same site and token as `JIRA_*`. It reads those now, so one Atlassian token covers both. And Guesty allows only a handful of token requests a day, which a command-line tool asking afresh on every run would use up before lunch. Its token is kept until shortly before it expires.

We'll learn which of these matter from the issues people open. That's the experiment.
