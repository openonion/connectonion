# The hundred and first person

`co gdrive access <id>` answers one question: who can open this file? People ask it before they share something wider, or after someone leaves a team.

For most files it was right. For a file in a shared drive with a long list of people, it could stop after the first hundred and say nothing about it.

Google Drive hands out that list in pages when the file lives in a shared drive. Each answer carries a small token if there is more to fetch. We never asked for the token, so Drive never mentioned it. The output looked complete, with no count and no warning.

A short list of files is a nuisance. A short list of who has access is worse, because the reason to run the command is to find the name you did not expect, and that name can be on the second page.

`co gdrive list` already followed the pages. The access command was written later and missed the habit. It now does the same loop.

What made this hard to see is that nothing was wrong on the machines we test on. A file in My Drive comes back whole, however many people it has. Only a large shared drive shows the difference, and we do not have one with more than a hundred people. We checked the fix with made-up answers in two pages.

When a service can answer in pages, the field to ask for first is the one that says there are more.
