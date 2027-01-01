# A page you can correct again

This week REM's people and project pages moved into a SQLite file. The Markdown files are still in the notebook folder, but they are copies now, read-only, and REM never looks at them. That closed a whole class of bugs where the index and the files disagreed. It also took something away. Someone who opened `people/greta-holloway.md` to fix a misspelled name could no longer do it, and someone who wanted a page gone could delete the file and watch it come back at the next update.

Two commands put that back. `co rem edit "Greta Holloway"` opens the page in your editor and saves it when you close the window. An agent has no editor, so it copies the file, changes the copy and passes it with `--body-file`. `co rem delete "Greta Holloway"` takes the page out. Both take `--undo`, and because of that neither asks "are you sure?" first.

Editing was the short half. REM may be writing the same page at night while your editor is open, so the save checks that the page is still the one you started from. If it changed, nothing is overwritten and your version stays in a file the error names.

Deleting took more thought, because pages aren't only made by people. REM maps a mailbox and makes a page for everyone you write back and forth with. A page removed from the database would have returned the next time Greta sent a mail. The first idea was to reuse the mark that says an address is a bot, but that mark is a claim about Greta, and it would be false. So the database remembers the addresses, chat handles or folders the deleted page was known by. The four places that make these pages from mail, contacts and coding sessions check that list first. Undoing the delete, or moving the archived file back by hand, clears it.

Trying the commands turned up one more thing. An empty edit is refused, and the error used to suggest the delete command for people who meant that. REM prints the command named in an error as the next step, and agents follow next steps. An agent that piped in nothing by accident would have been told to delete the page. The error still mentions deleting, but no longer as a command to run.

Organisation and skill pages are still plain files, so you edit those the way you always did.
