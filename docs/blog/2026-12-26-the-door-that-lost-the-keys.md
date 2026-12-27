# The door that lost the keys

Every WTF Browser release for Windows had passed its checks on a real Windows Server. Then we tried it the way a person does, through `co browser`, and it could not have worked once.

A driver such as Playwright controls the browser it starts through two pipes. It opens them and hands them to the program it launches. On Windows, the program it launched was a small desktop entry. That entry starts a helper, and the helper starts Chromium. Neither one passed the pipes along.

We rebuilt that shape on a Windows Server 2025 machine with ordinary Chrome at the end of it. Started directly, Chrome opened a page in two seconds. Started through two steps, it printed "Remote debugging pipe file descriptors are not open" and quit.

The order made it worse. The helper buys fifteen minutes before it starts the browser. So a Windows user would pay half a cent, see the launch fail, and get the installed Chrome instead.

Our release checks had missed it because they took the two halves separately. One drove Chromium directly. The other opened the desktop entry and connected to it later, the way you attach to a browser that is already running. Nobody had started the entry from a driver.

Onionwright 0.0.20 starts Chromium itself on Windows, and `co` now refuses an older driver there. Until that driver is installed, `co browser` opens the installed Chrome and nothing is charged.
