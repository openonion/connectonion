# 528 trips to the disk

*2026-12-26*

A pull request about Hacker News went red because of a test about mail. Nothing in the change came near mail. Run again, the same test passed.

That is the moment to press the button twice and move on. The stack trace was worth one look first. The test had been stopped at its 60 second limit inside `os.fsync`, the call that waits until the disk has really stored a file.

The test needs a notebook with a crowded table, so it saves 260 invented letters before it begins. Each save took the notebook's lock, and the lock writes down who holds it and waits for the disk. Then it was released, which waits for the disk again. We counted: 528 waits, 3.5 seconds on a laptop with a fast drive. On a busy machine with a slow one, the same count can pass a minute.

The code under test already accepts a lock that somebody else is holding. The setup now takes it once for all 260 letters. The count is 10.

The second repair in this change is smaller. A test checked what `co imessage check` says on a computer that is not a Mac, and it did so by hoping the computer was not a Mac. Our automatic checks run it on Linux, so nobody saw it fail there. It failed on every Mac we own. It now says which system it is pretending to be.
