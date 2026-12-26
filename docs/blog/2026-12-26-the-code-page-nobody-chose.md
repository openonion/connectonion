# The code page nobody chose

Python on Windows reads a file in whatever encoding the computer was sold with. On an English machine that is cp1252, which has no Chinese in it at all. On a Chinese one it is cp936, which has no emoji.

We had met this one file at a time. An inbox message, a listener's log, the clipboard: each was fixed when somebody hit it. So this time we asked a different question. Where does `co` still leave the choice to the computer?

A script that reads our own source found about 130 places. Most handle version numbers or run only on a Mac. Some twenty carry a person's own words, and those are the ones that broke. A handoff written in Chinese could not be passed to Codex. `/export` stopped partway through a conversation. A sender whose Git name is 洋葱 signed their mail in gibberish. A Lark listener could not catch up on its history after the first Chinese message.

Mail was the part we worried about most, and it held. We ran `co outlook` and `co gmail` on a Windows Server with a made-up mailbox, and listed, read and sent the same line of Chinese, emoji and accents. Every byte matched.

One failure had nothing to do with characters. A handoff in English is dated "6 Dec", and the code asked for the day with `%-d`. Windows has no such format, so writing the date raised an error.

Linux and macOS use UTF-8 whatever the code says, so none of this can fail there. The new tests run on Windows for each pull request.
