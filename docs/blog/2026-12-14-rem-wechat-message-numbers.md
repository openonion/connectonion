---
tags: [REM, WeChat, Testing]
---

# When two messages share a number

Imagine reading two messages in the same chat. On Monday someone asks for a draft. On Friday they approve it. The search index also has a copy of Friday’s message.

How many sources should a page cite? Two. Now suppose the Mac stored the messages in different files and both files assigned the number 7.

| Source | Number | Sent | Message |
| --- | --- | --- | --- |
| First file | 7 | Monday | Send a draft |
| Second file | 7 | Friday | Approved |
| Search index | 7 | Friday | Approved |

REM used the chat and the number to identify a message. That gave the draft request and the approval the same citation. Counting every row would make the opposite mistake and count the approval twice.

We could include the database filename in the citation. That would make a citation depend on which file happened to be readable. It would also leave us with no way to match a search result to its full message.

We now compare the chat, local number and send time. The full copy wins over the matching search result. Every new citation includes the send time in its fingerprint. Giving the oldest visible message the old citation would move that citation if an older file appeared tomorrow. A retry of a legacy citation checks the saved time, speaker and excerpt before using a fresh copy. The checkpoint already stores time, so the reader can resume without starting over.

There is a limit to what those three fields establish. Two events with all three fields identical would need another identifier to tell them apart. On the local history we checked, every reuse had a different timestamp.

The test starts with Monday alone. Then it reads Friday from a full file and Monday from the index. Finally both files become available in reverse order. A search must return the same two citations, and resuming from Monday must return Friday exactly once.
