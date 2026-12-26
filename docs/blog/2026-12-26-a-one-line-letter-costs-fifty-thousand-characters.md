# A one-line letter costs 50,000 characters

*2026-12-26*

`co deepl file offer.docx --to zh` sends a Word file to DeepL and saves the Chinese version next to it. Keeping the layout is DeepL's work. Ours was to send the file, wait, and fetch the result, which DeepL hands over once.

Before writing that, we read how DeepL counts. A text file costs the characters it holds. A Word, PowerPoint or PDF file costs at least 50,000, even with a single line in it. The free trial has 1,000,000 characters in all. An agent that translates a folder of twenty short letters has used it up.

The same pages hold a second surprise. On that free plan DeepL may keep what you send for ever, and personal data is forbidden.

An agent cannot guess either of these from a command line. So `file` prints a preview first, with both facts in it, and sends nothing until `--yes`. It also looks for `offer-zh.docx` before anything leaves the computer. DeepL charges at the download, and a translation with no place to go would be paid for and lost.

DeepL publishes a mock server for testing, and we ran every command against it. It can be told to fail. The first refusal it sent came out of `co` as the single word `None`, because one line of ours threw away DeepL's reason. Now the reason is printed, and a test holds it there.

Sentences do not need any of this. For those, the agent's own model is enough, and the help says so.

`co deepl` is experimental. If a file comes back broken, write to aaron@openonion.ai with the command and the kind of file.
