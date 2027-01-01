# A file has no caption on Lark

`co lark send --file` used to refuse, and an agent with a PDF for a Lark group had to send it by email. Now it sends the file:

```bash
co lark send "Ops Room" "The March invoice" --file invoice.pdf
```

On WhatsApp the text beside a file is its caption: one message, one id. Lark has no captions, so the same command sends two messages, the text and then the file.

Two messages can half succeed. So the file is uploaded before either is posted, because the upload is where a file is usually refused: too big, or the bot lacks permission. If it is refused, the chat sees nothing.

Replies had a subtler problem. Lark drops a repeated reply when it carries the same key, and we make that key from the text. A file message holds only the name Lark gave the upload, and that name is new every time, so a retry would have posted the file twice. The key for a file now comes from its bytes.

A picture can be up to 10 MB and any other file up to 30 MB. Bots made before this need one more permission, `im:resource`. The refusal prints the link that grants it.
