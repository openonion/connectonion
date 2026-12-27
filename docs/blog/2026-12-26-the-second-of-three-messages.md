# The second of three messages

*2026-12-26*

Send a Bot three messages. The first gets an answer. The engine fails on the second. The third gets an answer. Now read the chat back: the first message, its reply, the third message, its reply. The second one is gone, as if you had never written it.

We found this by reading the code, then made it happen with a stand-in engine that failed on purpose. When a turn failed, the Host saved the conversation as it was before the turn began. Your words were still in one other field, and your next message wrote over it. Every hosted conversation worked this way, not only Bots. "Try again" was the worst thing to say next, because the agent had no idea what to try.

Keeping the words was one line. Keeping them properly took three more. A conversation also counts its turns, and when a phone and the Host hold different copies, the higher count wins. Without counting the failed turn, a phone with the older copy would have erased the message again.

Pictures are not kept, only the words. An engine that refuses a picture would refuse it again on every later turn, and one bad photo would end the conversation. After a failure, the picture has to be sent again.

A failed turn is still something that was said. The answer is what went missing, and that is all that should.
