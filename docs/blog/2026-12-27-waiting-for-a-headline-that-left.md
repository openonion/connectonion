# Waiting for a headline that left

*2026-12-27*

The REM reader has more than a hundred test files that open it in a real Chrome. CI does not run them, so they are only as true as the last person who did.

We ran them on main last night, and most went red before testing anything. In thirteen files, 12 of 271 tests passed. The page itself was fine. We opened the same invented notebook in the same browser and there was the first screen: To Do, one item waiting, nothing broken.

The tests were waiting for something else. Before each check, eighteen lines asked for the big number that used to head the first screen. The first screen became a To Do list in the middle of December and the number went away. Every test that started there waited thirty seconds and gave up.

Those lines now wait for the page's title, as nineteen others already did. In the same thirteen files, 128 tests pass.

The other 137 now fail for their own reasons, which is what a test is for. Most look for cards and calendar strips that the new first screen does not have. Whether each one should be rewritten or removed depends on what the page is meant to do now, and that is a separate piece of work.
