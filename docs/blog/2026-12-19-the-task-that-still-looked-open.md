# The task that still looked open

A Bot asks which day works. You choose Tuesday. The question disappears from To Do and the answer appears in History. An agent looking at the original Markdown file still sees an open question.

We reproduced that split with a fictional notebook. The SQLite preview deliberately preserved the files it imported. They made a useful record of the move, but an agent needed a reliable place to read the current answer.

The preview now gives the agent a separate directory, `markdown/tasks/`. When REM saves an answer, it records the need for a fresh copy in the same transaction. After the commit it reads the task back from SQLite and replaces the file. A person can use a text editor or a search tool to read it. Changing the file has no effect on the answer.

We tested recovery by blocking one file during a rebuild. A single progress counter left us with a bad choice. Stop there and unrelated tasks wait. Advance past it and we forget the missing copy. We gave each task its own pending marker instead. The second task appeared while the first was blocked. After we removed the obstruction, one more write restored the first copy and left the second file untouched.

The owner only had to answer once.
