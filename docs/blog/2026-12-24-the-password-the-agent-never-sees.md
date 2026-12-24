# The password the agent never sees

An agent that fetches an invoice gets as far as the sign-in page. Until now it had two choices there: ask you for the password, which puts it in the conversation for good, or open a window and wait for you to come and type. Aaron asked for something like LastPass, with one difference: the one asking is an agent, and it gets permission for a moment, not a login.

We already had the box. REM's Keys page can import saved logins from Chrome or a password manager and keeps the passwords in the macOS Keychain. What was missing was a way to use one without reading it out.

`co vault fill acme-mira -t billing --for "download the December invoice"` is that way. The agent names a login, never sees a value, and your phone asks you: this account, on this site, for this agent, in its own words. You allow it with your face or finger, and one yes signs in once.

The obvious plan was that the command fetches the password and hands it to the browser, like any other text to type. We decided against it. A command is written down in too many places, from the shell's history to a log, and each of them would need its own exception. It was simpler for the command never to have the password at all. It carries the login's name, and the part that runs the browser does the rest in one go: ask you, fetch the password, type it, send the form, and empty the field if the site didn't take it. Nothing else can use the tab until that's over.

Where to ask took us two tries. The first version put up a window on the Mac, and Aaron turned it down the same day: the question belongs on the phone, not on the computer. He was right for two reasons. You're often not at the computer when an agent works, which is the point of having one. And the computer is where the agent is, so a window there is something it could click itself. Now the question goes to OpenOnion Auth on your paired phone, and the yes comes back signed by a key that the phone only uses after your face or finger. There's no window on the computer to fall back to. No phone, no password.

That moved the waiting too. A window has to be answered while the agent stands there. On a phone, the question can stay open for ten minutes after the command has given up. You allow it from the bus, the agent runs the same command again, and it's in.

The last decision was when not to ask. If you're asked about everything, you stop reading. So `co` checks what it can first: the page's address is the saved one, the form sends to that same site, and it isn't a form for a new password. A look-alike address never reaches you as a question.

What this doesn't do matters as much. The passwords are in the Mac's Keychain, so it works on a Mac only, with `co ai` running. It isn't a wall against an agent that sets out to steal: something already running as you can do a lot that no command of ours can prevent. It means an ordinary agent doing ordinary work never has your password to lose. It's marked experimental because every test so far used made-up logins and an emulated phone.
