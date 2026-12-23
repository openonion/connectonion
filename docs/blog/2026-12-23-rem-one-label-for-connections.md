# One label for Connections

*2026-12-23*

In Settings, every row has a label in the same type and colour. Connections had one
too, but it was drawn as ordinary bold text, so in the list it looked like content
and not like a setting.

It now uses the same label style as Interface language and Theme. The change is one
word in one line.

The test for this sheet had a second problem. It expected an ink colour the design
had since replaced, so it failed on machines with a browser and was skipped on those
without. It now expects the colour the design uses.
