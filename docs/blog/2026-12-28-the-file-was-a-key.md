# The file was a key

When somebody sends a Lark bot a file, `co lark` writes it down: who sent it, its name, and a key. The key means nothing outside Lark. An agent reading its inbox knew that a file had arrived and what it was called, and could not open it.

`download` turns the key into a file:

```bash
co lark download om_dc13
```

It prints the path. The same command works for pictures and videos, and `co feishu` has it too.

We ran it on files a real bot had already received. Pictures and a 70 MB video came down. Two others were refused, because Lark does not let a bot download anything over 100 MB. One video was refused with "File not in msg". Lark no longer returned that message's content, so it had probably been recalled. Lark's codes say little to a reader, so the command now explains both and says what to ask the sender for.

The sender chooses the file's name, and a name can look like a path. The saved name starts with the message id, and slashes become underscores, so a file cannot pick its own folder.
