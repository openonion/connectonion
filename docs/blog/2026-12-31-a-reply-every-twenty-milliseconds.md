# A reply every twenty milliseconds

Our test agent had 120 milliseconds to return a result. It spent 240 milliseconds sending keepalives, then returned the result. The caller accepted it.

Each keepalive told the caller the connection was alive. The caller answered and gave the agent another 120 milliseconds. An agent could keep that up all afternoon without finishing the command.

We now start the timer when `co call` begins looking for the agent. In one test the lookup runs out of time before a socket opens. The caller suggests checking `co host --status` on the other computer. In the keepalive test we count the commands the agent received. It got one.

That's the case where the wording matters. If the command was to send a file, it might already be on the other computer. The caller has stopped waiting. Check whether the file arrived before sending it again.
