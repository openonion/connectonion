# When is it safe to send my second message?

I asked the Product Bot how to shorten an application. A moment later I remembered one detail. Keep the open source work.

The first request took 15 seconds to answer in an isolated Codex run. The second reached the Host while the first was running. The Host knew it had turned the second request away. The client saw the same error it would have seen if a reply had vanished on the network.

A timer alone cannot tell those cases apart. Retrying every failure risks repeating work the Bot already started. Asking me to retry every failure makes me guess what happened on another device.

The Host can give the client one narrow promise. It checked the current question, session and owner and refused this message before calling the Bot. The receipt names the task, revision and message ID. Only that result permits automatic retry. The next attempt clears the permission before asking the Bot, so a crash leaves an uncertain outcome. That costs another local write and keeps a timeout from turning into an automatic resend.

I tested the boundary with a synthetic task in SQLite and a real Codex session. When the first answer arrived, the test submitted the same second message twice. At 58 seconds the conversation contained two user messages and two replies. The original question was still open. Keeping a detail in a draft and choosing which version to submit are separate decisions.
