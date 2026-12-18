# A reply waits overnight. Whose turn is it?

Sarah emails during the day to ask for a call next Tuesday and an agenda. I don't answer before I go to sleep. In the morning, what should REM show me?

The old answer was a task. I opened Sarah's page, added "reply to Sarah", handed it to the writing Bot and waited for a draft. Our design review called that out: I was doing the Bot's job of noticing, and then watching it work. So we wrote down a rule, [Decision 006](https://github.com/openonion/design/blob/feat/bot-handoff-message/decisions/006-proactive-bots.md): Bots act first, and To Do is only where I approve, decide, or work through something together with a Bot.

## What the code already had

Most of the flow exists. The night already finds threads whose newest message isn't mine. A reply draft already records the thread version it answers. The send path already holds a message for ten minutes and never sends the same version twice.

What was missing is the thread between those pieces. The night draft is written by a REM stage, not by 往来管家, the correspondence Bot whose own pack says it drafts replies each night. Its conversation never hears about the draft. To Do reads from four different places and has no line that says why a card is there. When I confirm, nothing appears in the Bot's conversation, so the place that should tell the story of the work goes quiet at the moment it matters.

## What the contract says now

[`rem-proactive-bots.md`](../rem-proactive-bots.md) writes it down. A card is an approval, a decision or a piece of collaboration, and it carries a reason: 往来管家昨晚起草好了，约 30 秒可发出. Each Bot message gets an id, an author and links, so the card and the message can find each other. Confirming writes 我已确认，可以发送了。 into the conversation as my message, and the Bot's report follows. The answered card goes to History, and Sarah's page lists it.

This post ships with the contract only. The work is split into four issues, and none of it is measured yet.
