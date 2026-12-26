# Second to answer

An agent asks a question. It shows up on the phone and in a program that is connected to the same session. The phone answers. A moment later the program answers too.

The Host handled that well. It keeps the first answer, drops the second, and tells the late one that the request is no longer waiting. The agent carries on with what the phone said.

Our own Python client took that message as the end of the call. It raised an error and never read the result, although the agent was still working on it.

Being late isn't a failure, so the client now keeps listening and returns what the agent says. An answer the Host can't match to any question is still an error, because then nobody has answered.
