# One command to sign in

Setting up co used to go like this. You run the setup. It says no mailbox is connected. It names two commands. You pick one, a browser opens, you say yes, you come back, and now you have to remember the other one.

Each command was fine. The person in the middle was doing the bookkeeping.

`co auth all` does the bookkeeping. It signs you in to OpenOnion if you aren't yet. Then it asks: Connect Google? Connect Microsoft? Connect Notion? Enter says yes to the first two, because setup reads your mail and calendar, and no to Notion. If something is already connected, it doesn't ask.

Things go wrong in the middle of this. You close the browser tab. Your company blocks the app. You press Ctrl-C because you picked the wrong account. None of that ends the run. It goes on to the next question.

At the end you get a short list: already connected, connected now, skipped, or not connected. The last two come with the command to try again. "Connected now" is read back from what was saved, not from the sign-in page saying thank you.

Slack, Asana, Feishu and Lark are not in the questions. They need an app or a token made by hand, and that is a poor way to meet someone. The list names them.
