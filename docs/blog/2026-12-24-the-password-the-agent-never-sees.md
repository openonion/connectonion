# The password the agent never sees

An agent that fetches an invoice gets as far as the sign-in page. Until now it had two choices there: ask you for the password, which puts it in the conversation for good, or open a window and wait for you to come and type. Aaron asked for something like LastPass, with one difference: the one asking is an agent, and it gets permission for a moment, not a login.

We already had the box. REM's Keys page can import saved logins from Chrome or a password manager and keeps the passwords in the macOS Keychain. What was missing was a way to use one without reading it out.

`co vault fill acme-mira -t billing --for "download the December invoice"` is that way. The agent names a login, never sees a value, and your Mac asks you: this account, on this site, for this agent, in its own words. One yes signs in once.

The obvious plan was that the command fetches the password and hands it to the browser, like any other text to type. We decided against it. A command is written down in too many places, from the shell's history to a log, and each of them would need its own exception. It was simpler for the command never to have the password at all. It carries the login's name, and the part that runs the browser does the rest in one go: ask you, fetch the password, type it, send the form, and empty the field if the site didn't take it. Nothing else can use the tab until that's over.

The other decision was when to ask. If you're asked about everything, you stop reading. So `co` checks what it can before it asks: the page's address is the saved one, the form sends to that same site, and it isn't a form for a new password. A look-alike address never reaches you as a question.

What this doesn't do matters as much. It works on a Mac only, and somebody has to be sitting there. It isn't a wall against an agent that sets out to steal: something already running as you can do a lot that no command of ours can prevent. It means an ordinary agent doing ordinary work never has your password to lose. It's marked experimental because every test so far used made-up logins, and no one has pressed Yes on a real Mac yet.
