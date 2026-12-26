# One slow tab no longer holds the others

Issue #2884 came from four agents sharing one `co browser`, each in its own tab, each capturing a local page of about 20 MB. They kept getting stuck. Most of that was fixed earlier, when each tab got its own queue. Three smaller things were still there.

The first was a lock. Every command, on any tab, first checks that its tab still has a page, under one lock shared by all tabs. When a page had to come back, after the browser restarted or after a tab sat idle, the trip back to its address happened inside that lock. That could take up to 30 seconds, and every other tab waited for it. Now the lock covers only picking the page. The trip back happens under the tab's own lock, so the other tabs carry on.

The second was time limits. `go_to` gave every page 30 seconds, and a big page simply failed. It now takes `--timeout`, and the daemon waits as long as you asked. `run_page_script` and `set_viewport` had no limit of their own, so on a page too busy to answer they sat until the daemon gave up at 120 seconds. They now stop at 60 and 30 seconds and say the page is busy. Both limits can be raised with `--timeout`.

The third was what an agent was told after the browser died. Its tab was simply gone. Now the tab keeps its place, and its next command reopens the page at the same address. Only the address comes back. Form input, scroll position and the page's script state do not, and that command's reply says so once, on stderr, so JSON output still parses.

The cost is a small file next to the browser's socket. It holds the tab list and each tab's address, only you can read it, and the next daemon deletes it when it starts. `co browser close` keeps no tabs, so it deletes the file too.
