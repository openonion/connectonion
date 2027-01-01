# The last five characters

A Lark message id looks like `om_dc13264520392913993dd051dba21dcf`. To answer that message you had to carry the whole thing from one command to the next.

Our own review of the command line kept asking for row numbers, as `co trust` has: list, then `reply 3`. For an inbox that is a trap. A message can arrive between the list and the reply, the rows move, and the answer goes to somebody else.

So the short form is the end of the id, as people shorten commit hashes from the front:

```bash
co lark reply 21dcf "On it"
```

The end of an id never moves. `co` prints the message it took, with the sender and the first words. If two messages end the same way it lists both and sends nothing. Four characters are the minimum.

Telegram needed one exception. Its ids are a chat and a number, `123.55`, and a group's chat is negative, so `-123.55` ends with `123.55` and is a message in a different chat. Anything with a dot is therefore read as a whole id.

It works in `reply`, `edit`, `delete`, `react`, `done` and `co whatsapp download`, on every inbox. `send` still wants the whole chat id, or a name where names work. On Telegram a short number may be a real person's id, and a guess there writes to a stranger.
