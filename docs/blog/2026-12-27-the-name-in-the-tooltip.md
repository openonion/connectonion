# The chat name in the tooltip

The project page showed a single word under Sources, “WeChat”. I had chosen Hide labelled passages. In Chrome the link still had the title “Source: WeChat, subject ‘SecretStudio’”. A screen reader could announce the same name.

The row and its citation made separate decisions. The row hid the message preview. The citation hid the sender but added the conversation subject back into its accessible name. [The fix](https://github.com/openonion/connectonion/issues/4707) gives both the same rule for WeChat. In either restricted view, the reader shows the channel and date. Switching back to Show all restores the message.

A screenshot missed the bug. The browser test now checks the row's HTML and search text for the invented subject, sender, message and source ID. It also switches back and checks that the message returns.
