# The help page one floor up

A connection to another service fails in a hundred ways, and most of them are about setup: a key that expired, a permission nobody turned on, an ID from the wrong account. The setup line for each connection sits in its own help page. So when a request is refused, the error ends with where to look, such as `Next: co gitlab --help`.

That is what it was written to say. What it said was `Next: co --help`, the front page with every command there is, for every connection.

The code asks the command line library which command is running. That library is called Click, and for years there was one copy of it. Newer versions of Typer, which our commands are built on, carry a copy of their own. Our error asked the old copy, the old copy had no command running, and the code had a polite answer ready for that case: the front page. Nothing crashed. Nothing looked broken, because that page is real.

The tests did not notice, since none read the last line of a refused request. Three other files here had met the split before and already asked the right copy.

Now the error asks the copy that is running the command, and the test reads the last line, for a plain command and for one two levels down. A fallback that looks reasonable hides a fault well. When one exists, something should check that it is not the only answer anybody ever gets.
