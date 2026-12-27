---
description: Three new experimental commands, co quickbooks, co kakaotalk and co icloud, and why a saved refresh token is not enough for QuickBooks.
tags: [CLI, Tools]
---

# The token that replaces itself

Most connectors in `co` start the same way: you save a key once, and every command reads it. QuickBooks does not work like that. You save a refresh token, `co` trades it for an access token, and Intuit may answer with a different refresh token. From then on the one you saved can stop working. A command that kept reading the setting would be fine today and locked out later.

So `co quickbooks` uses your saved token once. After that it keeps the newest one in its own token file, and when an access token is refused it drops only that and asks for another. The test plays Intuit: it hands out a new refresh token every time and fails if the old one is ever sent again.

`co kakaotalk` needed the same thing, so both share it. KakaoTalk is smaller than people may hope. Kakao lets an app send a message to your own chat. It has no way to read your chats or write to a friend as you, and the help says so before you set anything up.

`co icloud` needs no login at all. A Mac already keeps iCloud Drive as a folder, so the command lists it, searches names and copies a file out. A file can be there in name only, with its contents still in iCloud, and the list marks those.

All three are experimental. QuickBooks and KakaoTalk have only been tested offline, against the requests their documentation and Intuit's own SDK describe. If one fails with your account, please open an issue.
