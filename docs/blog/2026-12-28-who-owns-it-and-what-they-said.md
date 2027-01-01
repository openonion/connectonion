# Who owns it, and what they said

`co notion` could change a task's status but not its owner. It could read a page but not the comments on it. Both work now.

```bash
co notion update <task-link> --set "Owner=Ann Lee"
co notion update <task-link> --add "Project=<page-link>"
co notion comments <page-link>
co notion comment <page-link> "Done" --reply <thread-id>
```

Notion wants a user id for a person. You give a name or an email and `co` looks it up. If two people share the name, it stops and shows both emails.

Related pages have a trap. Notion hands over at most 25 of them with a page, and a write replaces the whole list. Adding one page to a list of thirty, done the simple way, would drop five. So `--add` and `--remove` read the full list first, and a test covers a list of thirty.

Comments have two limits that come from Notion. Resolved comments never come back. And a page's list leaves out comments made on a single block, so `co notion comments` says that below the list. Copy the block's link in Notion and give that to read or answer them.

Everything that writes shows a preview first, as before. An internal connection needs the comment permissions turned on in Notion; they are off by default.
