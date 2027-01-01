# 521 trips to the disk

A pull request that had nothing to do with REM failed on a REM test. The test had passed its 60 second limit, and the stack trace ended inside `os.fsync`.

The test needs a notebook with 260 saved messages before it can begin. The helper saved them one at a time, and each save took the notebook's lock, which syncs two small files to disk. I counted: 521 syncs to set up one test. A Mac gets through them in seconds. A busy CI disk may not.

The helper now takes the lock once and saves all 260 inside it. The count is 3. The messages and the checks are the same.
