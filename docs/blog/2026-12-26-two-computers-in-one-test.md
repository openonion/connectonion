# Two computers in one test

*2026-12-26*

Before a release, `co` used to answer one question about the package it was about to publish: does it install, and does `co init` work with the network off? Everything else was trusted, because the same code had passed its tests on `main`.

Those tests fake a lot, and they should, since they run hundreds of times a day. A handoff between two people is checked inside one process that pretends to be both of them, with a dictionary where the server would be. Nothing in it ever takes 49 MB from one home directory, encrypts it, sends it in parts and unpacks it in another.

So a release now does whole jobs with the exact wheel it is about to upload, on Linux, macOS and Windows. Alice hands Bob a file with a Chinese name and 49 MB of random bytes. Bob accepts it, asks a question, gets an answer and says he is done, and every step is the real `co` command in a home directory of its own. The other jobs put a file on Google Drive and fetch it back, run a scheduled command, and order a coffee through a web page in Chrome.

None of this touches an account. The two copies of `co` meet at a small server that runs inside the test and knows only the calls a handoff makes. Google Drive gets the same treatment: `co` still calls www.googleapis.com, and the test decides who answers.

The first try on GitHub's machines taught us more about the test than about `co`. On a Mac, Chrome wanted a Keychain that a brand new home directory does not have, and waited for someone to click. On Windows, our clean environment had left out the user's name, and Python refused to start without one.

```bash
pytest tests/e2e/release -m slow   # the same jobs, with the co on your PATH
```
