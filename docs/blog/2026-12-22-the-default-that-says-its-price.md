# The default that says its price

In September we took the paid browser out of the default. `co browser go_to example.com` could start charging on any machine that had Onionwright installed and some credit, and nobody had asked for it. The fix was a rule: nothing charges unless you type the engine's name.

The rule worked, and it hid the browser. Most people run `co browser`, get refused by the first site that checks for automation, and conclude that the tool does not work. The browser we built for exactly that was one flag away, in a sentence they never read.

So the default is the WTF Browser again. What was wrong in September was not the choice of browser. It was that money moved and nothing said so. This time three things are different.

**The price comes first.** The first bare command on a machine prints what it costs, how to stop it and how to keep free Chrome, before anything is sent. Every command that opens a browser after that prints one line: which browser, and the price.

**It is small.** $0.005 for 15 minutes until June 2027, a fifth of the list price. Lowering it turned out to be the hard part. The amount is part of what the client signs before each interval, and every released client and every browser build checks that it is exactly $0.025, so that a server cannot quietly raise it. That check also refuses a lower number. A new price would have stopped every installed browser at its next renewal. The server now charges the signed amount and gives $0.02 back in the same transaction, and nothing installed has to change.

**It gives way.** It may lack an account, a balance, a network or a build for your computer. Then the same command opens your installed Chrome and says which of those it was. Only `--engine wtf`, typed by name, treats that as an error.

Some people keep what they had. A default saved with `co browser config` stays, and `auto`, which we once described as "never a paid session unless one is asked for", still means that where it was saved. CI jobs stay on Chrome, where nobody would read the notice. So does `BrowserAutomation()` in your own code, which has no place to print one.

Two costs remain. The WTF Browser has its own profile, so sites you signed in to with the old default need signing in again, or a copy of their cookies. And it charges while it is open, not while it is busy: a browser forgotten overnight costs a few cents. `co browser close` is now worth typing.

What we did not check: a real paid session on this path. The tests fake Onionwright and the server; the server's own tests run the charge and the refund on a real PostgreSQL, and its replies were read by the released Onionwright 0.0.18.
