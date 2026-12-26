# One question, two Bots, three starts

I asked my manager Bot to check a small Python expression with the code Bot. My message appeared in 80 milliseconds. The specialist saw the question almost 40 seconds later.

The trace showed three separate Codex starts. First the manager wrote a request file. The specialist read the question and answered. Then we started the manager again, replayed the original request with the answer attached and waited for a summary. The three account refreshes alone took about 17 seconds.

Skipping the refresh looked tempting. [An earlier integration failure](https://github.com/openonion/connectonion/issues/874) showed why we kept it. Codex could report a signed-in account and still reject the first turn.

We tried giving the manager a tool called `rem_consult` for the lifetime of its temporary thread. Codex calls it with a Bot name and a question. The Host starts the specialist in a separate read-only thread and passes the answer back through the tool. The manager is still there, waiting. It has the original question in context.

In four isolated runs the specialist started after 10 to 15 seconds. Each run used two Codex starts. All four produced the correct answer and left an unrelated approval waiting for its owner. The test used a WebKit page connected to the Host through a test bridge. It says little about a weak mobile connection.

One test uncovered a problem after the answer had already left the specialist. Closing the client while the specialist worked still let the callback try to write the result. The callback now checks the active thread, turn and live connection before replying. Closing the provider client takes away its route back.
