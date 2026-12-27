# The address inside the name

*2026-12-26*

We went through the Gmail commands before a release, reading the raw messages they build. The test sender was called 张三. `co gmail reply` said it had replied. The message it built had this as its recipient: `=?utf-8?b?5byg5LiJIDx6aGFuZ0BleGFtcGxlLmNuPg==?=`.

A mail header can only hold plain ASCII, so a name like 张三 has to be encoded. The address next to it must stay readable, because that is the part a mail server uses. Python's older message class does not know which header holds people. We gave it a name and an address as one piece of text, and it encoded all of it. The address was still in there, where no server would look.

What surprised us was how close the right answer was. Reply with `--all` was correct, since it splits the recipients to remove duplicates and puts them back one by one. Drafts were correct too, because they use Python's newer message class. Only a plain reply and a plain send were wrong, and those are the ones people use most. Every test for them had an English name.

Now each name is encoded and each address is left alone, for To, Cc and Bcc, and for mail scheduled with `--at`.

This was found and checked with invented mail against a fake Gmail. We have not watched a real server handle the old header.
