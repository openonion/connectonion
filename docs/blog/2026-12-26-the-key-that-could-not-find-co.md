# The key that could not find co

*2026-12-26*

A Stream Deck is a small box of keys with screens in them. Pressing one is quicker than finding a terminal, and the screen can tell you how the work is going. `co streamdeck bind 3 --run "co ai 'Sort my inbox'"` puts an agent behind the third key.

Elgato's app runs plugins and talks to them over a local connection, and its documentation describes each message. The plugin is one file of about a hundred lines. It reads what `co` wrote down, runs the command when the key goes down, and turns the key blue, then green or red.

We wrote a stand-in for the app from that documentation and gave the plugin the surroundings that an app started from the desktop gets. Those are bare. A terminal knows where your programs are, because your shell has read your settings. An app has not. It knows `/usr/bin` and a few folders like it, and `co` is in none of them.

So `bind` writes down two more things: the folder you are in and the places your terminal looks for programs. The key then runs the command the way you would have typed it.

The first complete run found something else. The agent behind the key was meant to turn it orange with `co keys show 3 waiting`, and got a usage error. We had called the new command `co keys`. That name was taken: `co keys` shows your agent's address and credentials, and ours had quietly covered it up. The new command is `co streamdeck`, and `co keys` still does what it did.

After that the key went blue, orange, blue, green.

`co streamdeck` is experimental. If a key stays dark or red, write to aaron@openonion.ai with what `co streamdeck list` printed.
