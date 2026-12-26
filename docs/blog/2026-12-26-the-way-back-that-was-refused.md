# The way back that was refused

*2026-12-26*

`co browser` has a new default. The first time it opens the WTF Browser, it prints what that costs, and how to go back to the installed Chrome, where your old sign-ins are.

The way back did not work. By the time you have read the notice, the WTF Browser is open. One browser runs at a time, so the command we printed came back with "pinned to engine=wtf". The other suggestion, making Chrome the default, saved the setting and said nothing was in the way. The next command got the same refusal.

The missing step was to close the browser first. We knew that. The refusal itself says so. The notice had been checked for the right words, and it had them, but nobody had typed them in the order a new user would.

The notice now lists three commands: close, open a tab in Chrome, go to the page. Closing takes your tabs with it, so opening one again belongs in the list. `co browser config system` now tells you to close when the other browser is still open.

The new test reads the notice, takes the commands out of it and runs them in order against our own daemon, with the browser itself faked. It fails if any of them is refused. A printed command is part of the program, and it can have bugs like the rest.
