# Two Bots are waiting. Which one needs me?

In our test notebook, one Bot needs permission to share a presentation. Another has a product question. The old list said the same thing twice. Both were waiting for me. I had to open each conversation to find out which one I could answer.

The new [REM Bot list](../releases/1.9.8a23.md) shows the question where I was already looking. I can search for a word I remember from it. On a phone the list gets the whole screen until I pick a conversation.

## What happens to a half-written message?

I start answering one Bot, then open the other to check a detail. My first draft should still be there when I come back. REM keeps a draft per Bot in the current tab. The tradeoff is deliberate. Reloading loses the text, and a shared view cannot pick up my unfinished message.

We found a harder case by slowing down delivery. After I pressed Send, I could switch away and return to a fresh Send button with the same message still in the box. The first request was still in flight. Now the returning editor waits for that request. It clears the text on success and offers another try on failure.

A Bot can also ask me to approve an action. Only the controls on that question record my answer. Typing the word “yes” in a conversation stays a message.
