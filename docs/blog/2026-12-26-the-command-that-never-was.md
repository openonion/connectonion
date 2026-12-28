# The command that never was

*2026-12-26*

A key saved with `co env set ... --secret` is encrypted with your agent's own key. Get a new agent identity and the old ciphertext does not open any more. `co granola` handles that well, up to the last line. It tells you that the saved key cannot be unlocked and gives you the command to replace it.

The command was `co env set GRANOLA_API_KEY --secret --prompt`. There is no `--prompt`. It sounds right: it would ask for the key without showing it, and it may well have been what somebody planned to build. Paste it and you get "No such option", at a moment when one thing has already gone wrong and you are doing as you are told.

We found it by collecting every command that our own messages recommend and looking each one up. This one named an option that does not exist. A few lines further down the same file has the right command, stored once and used for the other messages. This one had been typed by hand.

It now uses the stored one. The test does what a person would do: it makes a key that cannot be opened, takes the command from the error, puts a made-up key in it, runs it, and then asks again for the key.

An error message with a command in it is a small piece of software. It should be run before it ships.
