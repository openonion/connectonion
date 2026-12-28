# The night that forgot where it started

*2026-12-26*

Every night REM asks each mailbox who has written since the last round, and makes a page for people worth remembering. After a good answer it notes the time, and the next night starts from there. If a mailbox is down, the old note stays and nothing is lost.

A mailbox that has never answered has no note. The first night, REM starts from when the previous round began. If the mailbox times out, nothing is written down. The next night it does the same sum again, but the previous round is now the one that failed. Everyone who wrote before it is skipped, and nothing says so.

So REM now writes the starting time down before it asks, and removes it once the mailbox has answered.

Our first idea was to save it when the listing failed. That would have missed the more ordinary case. The same round reads new mail first, and a mailbox that fails there is not asked again that night, so the listing never runs and never fails. The test covers both, with an invented mailbox. We have not watched a real one recover overnight.

A failure handler only runs when the failure happens where you expected it. A starting point written down early does not depend on that.
