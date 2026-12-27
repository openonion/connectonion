# Two red checks that were not the code

For a night, almost every pull request waiting to merge showed red, and none of them had caused it. Two checks on main were failing, so every branch built on main failed them too.

The first was a handoff test. Claude Code takes a handoff's prompt as one argument, and Linux caps one argument at 128 KB, so a long Chinese session has to be cut down before it is sent. The test checks that cut. But the code only cuts when Claude Code is actually installed, and GitHub's machines don't have it. On a laptop the test passed; on CI the prompt went out whole, at 400 KB, and the test failed. Handoff itself was fine. The test now says Claude Code is installed, which is the case it was written for.

The second was pypdf, which reads PDF attachments for `read_file` and REM and draws `co server invoice --pdf`. A security advisory was filed against 6.21.4, fixed in 7.2.0, and the dependency audit stopped every build. The floor is now 7.2.0 and the lock takes 7.4.2. Reading text out of a page, and writing a page in Courier, behave the same on the new version.

Neither change touches what ConnectOnion does. They put main back to the state where a red check means something is wrong with the pull request in front of you.
