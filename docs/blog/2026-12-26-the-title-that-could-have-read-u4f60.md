# The title that could have read \u4f60

*2026-12-26*

A Chinese team that publishes on WeChat writes in one place and pastes into another. WeChat has an official way to save a draft in an Official Account, so `co wechat-mp draft post.md --cover cover.png` does the carrying. A person still reads the draft and publishes it.

One sentence in WeChat's reference looked odd. For the title it asks for plain strings and warns against Unicode escapes. In JSON the two are the same: `"\u4f60"` and `"你"` mean one character, and every parser agrees. WeChat's warning suggests that it keeps the six characters it was sent.

So we looked at the bytes that our own HTTP library produces:

```
httpx 0.27.2   {"title": "\u4f60\u597d"}
httpx 0.29.0   {"title":"你好"}
```

`co` allows both versions. With the older one, the same command could have saved a draft titled `\u4f60\u597d`, and the answer would still have been a cheerful draft ID. `co wechat-mp` now writes the bytes itself, and a test looks at them.

WeChat is quiet about other things too. A picture on another site is dropped. A link to another site is not kept as a link. An agent that only sees "saved" would report a complete article. The command makes those changes before it sends anything and lists each one, so `[docs](https://example.com)` becomes `docs (https://example.com)` and the preview says so.

The account is asked for its drafts before the first picture goes up. If WeChat does not allow the account to use them, nothing is left behind in its library.

`co wechat-mp` is experimental. If a draft looks wrong, write to aaron@openonion.ai with the command and what you saw.
