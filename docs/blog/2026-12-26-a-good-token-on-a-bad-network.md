# A good token on a bad network

*2026-12-26*

You are on a train and your Discord bot has gone quiet. You run `co discord check`, which exists for this moment. It says: "Discord did not accept the bot. Next: copy the token again from the Developer Portal."

Nothing is wrong with the token. The request never left the train. But the advice is clear, so you open the portal. Discord shows a token once, when it is made, so the only way to copy it again is to reset it. Now the bot on your server at home is down too.

This is not a report from a real bot. We ran the checks with the network cut off and made-up tokens, and then thought about where the advice leads. Telegram sent us to @BotFather. Slack said it twice, once for each of its two tokens.

The check asked one question, "did that work?", and had one explanation for no. There are two. The platform can answer that the token is wrong, or there can be no answer at all. The first is about the token. The second says nothing about it.

They are separate now. Without an answer, the check says that Discord could not be reached, that the token was not checked, and to run it again when you are back online.

Advice printed under an error gets followed, so it should not cost more than the error did.
