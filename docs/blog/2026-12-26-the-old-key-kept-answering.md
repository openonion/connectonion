# The old key kept answering

*2026-12-26*

You have an API key in `keys.env`, in plain text. You decide to do better, make a new one, and save it with `co env set KEY ... --secret`. The answer is a check mark and the word "encrypted". A line below, it suggests `co env get KEY`, so you run it, and it prints the old key.

Both answers were honest. The new key was encrypted. The old one was still in the file, and the file is read first, because we did not want the encrypted store to change what an existing setup resolves to. That was a careful rule for people who never used the store. For the person who had just used it, it meant that the old key stayed in use, and that the plain copy they wanted gone was still on the disk.

We tried the other commands with a made-up key. `co env` did not list the encrypted one. `co env unset` said there was no such setting. The store had functions for listing and removing from the day it was written, and nothing called them.

Now saving a secret takes the plain line out of the file and says so. `co env` lists the name, closed, and `unset` removes it wherever it is.

A second place to keep something is easy to add. Every verb that knew about the first place then has to learn about the second, and the one that writes was only the start.
