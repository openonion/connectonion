# Two keys for one door

`co rem open` printed a link, the browser opened it, and the page said "This page lost its session with REM". Pressing "Try again" gave the same page.

The link carries a secret from a file beside the agent's key. The Host reads the same file name before it lets the browser in. On a machine set up by `co init`, the Host runs in a folder of its own and speaks with the key in `~/.co`. It looked for the secret in its own folder, found none, and quietly wrote a new one. From then on each side held a valid secret, and they never matched.

The Host now reads the secret from wherever its key came from, so the link and the door use one file. A project with its own key keeps its own secret.

The regression test starts a Host both ways. On the old code, the one with the shared key fails.
