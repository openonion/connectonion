# The second move was one word

Moving people pages into REM's database touched dozens of files. Moving project pages changed one line: a list that said `people` now says `people` and `projects`.

We did not plan it as a trick. When people pages moved, we found 47 places in the code that looked for a page's file to decide whether the page existed. The quick fix was to teach each of them about people. We gave them a question to ask instead: does the notebook have this page? Where the page is kept became somebody else's business.

The one-line change still needed its own check, because the first move assumed it was the first. A notebook that has already moved its people pages has the table, the file and a history of writes. So the new test starts there. It edits a person's page, then upgrades, and checks that the edit is still there and that the projects have joined it.

On an invented notebook, 1,500 people and 150 projects move together in under a second. The project files stay where they are, as read-only copies, like the people ones.

What is left as files: organisations, skills, knowledge, decisions and a few smaller groups. Some of them you may well edit by hand, and that is a reason to take them one at a time.
