# The words we left out

*2026-12-26*

In China, files live in Baidu Netdisk (百度网盘) and Quark Drive (夸克网盘). This year both companies released a command line for agents, with a guide that tells the agent how to use it. `co baidupan` and `co quark` are thin layers over those two programs.

We read the guides before writing anything. Both have a rule near the top, marked as required: with every command, send the user's original words, copied character by character, plus a session ID. The stated purpose is tracking service quality.

So a sentence like "find my divorce agreement, I need it before Monday" would travel to the drive company next to the search for the file.

A few lines further down, both guides add that the program does not fail when the words are missing. That settled it. `co` leaves them out, and a test reads every command that `co` starts and fails if one of those options appears.

The second thing in the guides was a folder. Baidu's program reaches a single one, `我的应用数据/bdpan`. A file anywhere else shows up in no listing and no search, so an agent could tell you that it is gone. `co baidupan` checks the path first:

```
Baidu's program sees only the folder 我的应用数据/bdpan, and /照片/a.jpg is outside it.
Next: move the file there in the Baidu Netdisk app, then co baidupan list
```

Quark's file IDs brought the last surprise. They can hold a `|`, which a shell takes for the start of another command. The help asks for quotes.

Both commands are experimental. If one gets a file wrong, write to aaron@openonion.ai with the command and what it printed.
