# Sign in again, for a full Drive

*2026-12-26*

When Google refuses a request it usually answers with the number 403. `co` read that number and said "Next: co auth google". For a missing permission that is right. But Google uses the same 403 when the storage is full, when too many requests came at once, when the service is switched off for the project, and when a file belongs to somebody who has not shared it. In all of those you could sign in again, approve everything, and get the same refusal.

We had a reason for saying so little. Google's error text can repeat part of a mail, so we never print it, and that stays. What we had missed is that the answer also carries a short code, such as `storageQuotaExceeded`. The code is a word from a fixed list. We now read only the code and say the rest in our own sentence.

The same caution was hiding our own words. "Cannot parse time. Use YYYY-MM-DD HH:MM" came out as "Invalid input or unsupported file", because one rule covered every bad value. Showing them all would have been a mistake too: Python's HTTP library quotes the whole header when it dislikes one, and the header holds the sign-in token. So the message is shown when our code raised it, and stays general when a library did.

The codes were tested with made-up answers in Google's documented shapes, not by filling up a real account.
