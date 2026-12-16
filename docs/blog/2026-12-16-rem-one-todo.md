# Which of these needs me?

In our test notebook, Sarah writes asking when we can talk next week. That night REM's correspondence Bot drafted a reply: Tuesday, online. In the morning I open REM to approve it. To Do shows the draft, but also a thread REM had already answered, a Bot "in progress" on pricing research, and a row saying a reply could not be prepared. Four rows, one of them mine.

The rule we wrote down on 2026-12-16 is short. To Do is only what waits on me: something that goes out in my name, a choice a Bot cannot make, or a Bot asking for my input. Everything else is progress, and progress belongs to the Bot's own conversation.

## Where the rows came from

To-Do-like data lived in four places: the morning's approval outcomes, Bot questions, Task records, and an import of Microsoft To Do that was also called `todos`. Each had its own idea of what a card was. None said why a card needed me.

Now one function reads Task records and returns every open question. Each card has a kind (approval, decision or collaboration) and a one-line reason. Sarah's draft becomes a Task on the next Host tick, with the Bot's reason: "Sarah asked when you can talk next week." A Bot at work has no open question, so it is not a card.

## Where answers go

The hard part was not showing cards. It was making an answer leave To Do and land in History in the same request. An answer is a line on the card's Task, with the device that gave it and the time, so History is read from the same records and never stored twice. If I undo a held reply, the undo is a line too, and the same question comes back.

The Microsoft import is now `microsoft_todo`. In code, To Do means one thing.
