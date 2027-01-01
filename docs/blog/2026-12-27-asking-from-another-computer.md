# Asking from another computer

A personal agent in somebody's cloud is about to send a mail for its owner. It doesn't know if it may. The rules are in a notebook on the owner's computer at home, and so is the agent that knows them.

`co trust request` puts the question to that agent and waits. If a rule covers it, the answer comes back within a minute or so. If not, it waits in the owner's To Do for up to a day.

The two computers are rarely awake at the same time, so the question goes through the agent inbox that handoffs already use. It's sealed with the key of the one who should read it. The server in between can see that one agent wrote to another, but not what about.

Most of the design is about what an answer isn't. No answer is not a yes, and the command has its own exit code for that. The remote agent isn't told which rule was used, because the rules may mention other people. An agent the owner never put on the whitelist gets a no before any model reads its question.

A yes doesn't do anything on the owner's computer either. It's an answer. Letting the owner's agent carry out the approved step is a separate piece of work, and it isn't in this change.
