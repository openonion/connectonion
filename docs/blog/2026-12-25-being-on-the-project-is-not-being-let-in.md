# Being on the project is not being let in

A project in REM has a list of members: who is involved, and what each one does. The obvious way to share a project is to let the members read it. We don't.

A member is a fact about the work. An agent writes it down because someone's name came up in a mail: a site admin, a client, a supplier who has to approve something. If that line also opened the project, an agent could let somebody in by taking notes.

So access is a second thing, with its own command: `co project share harbour-search --with people/fern.md`.

**The agent that runs it doesn't decide.** Code refuses first, for someone who is blocked or who the owner said should never hear about it. Then the Trust Agent reads the owner's written policies, and has to quote the line it goes by. If neither settles it, the owner gets one card on their To Do. The agent is told that it is waiting, and goes on with something else.

REM already kept a policy file for each person and project, and every opening in one has to point at a decision in the record. I reused both. There was one trap. The owner can also approve a single reply that mentions the project, and that leaves a yes in the same record, to the same person, about the same page. Taken for access, one approved mail would have opened the whole project. A test now sends that reply, gets the yes, and checks that the door stays shut.

**What a reader gets is worked out each time.** Updates marked sensitive are left out, and so are the paths of local folders, the sources behind each task and anything on the reader's `never` list. If a sensitive update was the last to change the summary, there is no summary, because the older one would be wrong.

Nothing is sent, either. The command prints what may be passed on, and passing it on is a message like any other. Someone else's agent can't fetch it from your machine yet.

I tested this with a made-up project and made-up people. It hasn't run on a real notebook, and no real model has judged a case.
