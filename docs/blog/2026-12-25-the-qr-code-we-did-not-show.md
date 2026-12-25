# The QR code we did not show

The plan for `co meituan` was simple. Meituan has an official travel search for agents, and its instructions sign you in with a QR code: install a helper called `pt-passport`, show the picture, scan it with the Meituan app.

Before installing the helper, we read what comes with it. It bundles a second package, `@sec/cliguard`, whose own description says it signs requests and keeps a background process that reports a device fingerprint. Its changelog adds that the process also checks for upgrades by itself.

That can be ordinary fraud protection for a company that takes payments. A hotel search should not leave anything running after it ends, though, so we looked for another way in.

The search tool itself, `ht-ai-open`, is a different program. It is easy to read: it takes a question and a city, sends one request to Meituan, prints the answer and ends. It reads its token from an environment variable, and Meituan's developer site lets an individual make a token. Whether that token suits this tool is the one thing we have not been able to check yet.

So `co meituan search` runs that tool and nothing else. You make the token yourself, `co` stores it encrypted, and it is passed to the search through the environment, so it never appears in the command line.

Two things follow from this choice. Setup takes longer than a scan, because Meituan's individual developer agreement asks for an ID check and accepts mainland Chinese citizens only. And the command covers only what that search covers: hotels, sights, trains, flights and packages. Sports venues and arcades are not among them, and the help says so, rather than letting someone ask for a badminton court and get a hotel next to one.

`--city` is required for a similar reason. Leave it out and Meituan's tool assumes Beijing. An agent that forgot the city would get a confident answer about the wrong one.
