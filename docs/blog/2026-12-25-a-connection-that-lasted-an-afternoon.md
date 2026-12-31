# A connection that lasted an afternoon

You could connect Dropbox to `co` before lunch and find it broken by the evening. Dropbox access tokens end after a few hours. We asked people to paste one into their settings, and the guide admitted that renewing it was their job.

Dropbox has a second kind of token for this. It does not end by itself, and its only use is to ask for new access tokens. You don't get one from the button on the app's settings page. You get it by approving a link that asks for offline access, then trading the short code Dropbox shows you.

So there is one new command, in two steps. `co dropbox connect` prints the link. `co dropbox connect <code>` makes the trade and saves the result encrypted. An agent can run both, and the only part left for a person is reading the page and pressing approve. After that, `co dropbox list` gets a new access token when the old one runs out, and keeps it for the next command.

A token pasted by hand still works as before, for as long as Dropbox accepts it. Someone who wants to look at one folder once does not need any of this.

You still have to create your own Dropbox app first and save its key and secret. That is more setup than signing in with Google, and a shared OpenOnion app would remove it, at the price of an app that Dropbox reviews and we look after.
