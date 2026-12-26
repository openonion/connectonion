# The code sample that lost its link

*2026-12-26*

A good technical article in China often appears on Juejin, CSDN and Zhihu. Each site wants its own summary, its own number of tags and its own way of taking the text. We found no official way for a program to publish on any of them.

`co article prepare post.md --for juejin,csdn,zhihu` does everything before the last click. It checks the limits, writes one folder for each site and prints the steps. A person pastes the text and publishes it.

Pictures decided the design. A Markdown file says `![](diagram.png)`, and that file is on your disk. Paste the text into a website and the picture is a broken box. So each picture becomes a line such as `【图 1】`, and `picture-1.png` waits in the folder. Links to your own files keep their words and lose their address.

That means changing somebody's text, and an article about code is full of things that look like links and are samples. We ran it over the 1,848 Markdown files in this repository. It could read 1,836 of them, and we compared every piece of code before and after. Of 33,267 pieces, 2 had changed, both in one file.

The rule we wrote ended a code block at any line that starts with three backticks. Markdown ends it only when nothing else stands on that line. In one long guide the two readings drifted apart, and samples lost their links. With the rule corrected, the count is 0.

The other 12 files have front matter that is not valid YAML, all for the same reason: a colon in a sentence without quotes. The command now names the line and says to add them.

`co article` is experimental. If a site shows something else than your file, write to aaron@openonion.ai with the command and what you saw.
