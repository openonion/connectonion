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

### December 26

The labels were in the right order when we checked [#3743](https://github.com/openonion/connectonion/issues/3743) again. On a 390-pixel phone, the English row still needed 385 pixels inside a space just 342 pixels wide. The Chinese version fit. The status counts had to stay on one line, pushing the arrow out of view.

The counts can now wrap, and “Add source” stays together. The browser test opens Settings at 320 and 390 pixels in both languages, checks the width of the link itself, and follows it to the translated Connections heading.
