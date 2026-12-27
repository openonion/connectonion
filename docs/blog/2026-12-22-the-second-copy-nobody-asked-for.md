# The second copy nobody asked for

An agent had been doing expense claims for a customer for weeks. It had been put on the server by hand, in a folder with a slightly different name. One day we updated it the proper way, with `co deploy --to`.

The deploy said it had succeeded. The customer's agent had not changed at all. Beside it was a second one: same skills, new address, and none of the logins the work depends on. The customer talks to the agent by its address, so for them the update never happened.

co only ever looked in one place: the folder with the project's name. Not there meant new.

Now a first deploy asks around before it touches anything. Every agent running on the machine answers a simple question: what is your name, your address, what can you do? If one of them is this agent, co stops and tells you where it is, which user runs it, and how to update that one instead. That is a line in a settings file and the same command again.

If you did want a second agent, there is `--new`. If nothing like it is running, nothing changes: no question, no extra step.

It can only find an agent that is running. And when the old copy was installed in some other way entirely, in a container for example, co will say that it can't update it, rather than pretend.
