# iMessage CLI (`co imessage`)

> **Experimental, macOS only.** Problems? Write to aaron@openonion.ai or open
> https://github.com/openonion/connectonion/issues (issue #1919 is where this
> started).

Apple has no iMessage API. But every Mac signed in to Messages keeps the whole
history in a local SQLite database, `~/Library/Messages/chat.db`, and can send
through the Messages app. `co imessage` uses exactly those two things: it reads
the database (read-only) and sends with Messages' own AppleScript. The same
verbs as [`co whatsapp`](whatsapp.md) and [`co telegram`](telegram.md), and
three that read the history already on the Mac, as [`co wechat`](../wechat-read.md)
does for WeChat.

```bash
co imessage recent                      # your chats on this Mac, newest first
co imessage read +61412345678           # one chat's newest messages, oldest first
co imessage search "invoice"            # every chat, newest match first

co imessage check                       # macOS, database readable, Messages signed in
co imessage listen                      # poll chat.db; every new message → ~/.co/inbox/imessage/
co imessage receive                     # block for the next message, take it, print one JSON line
echo "on it" | co imessage reply 8F1C2A3B-4D5E-4F60-9A7B-1C2D3E4F5A6B   # answer in that chat
co imessage send +61412345678 "running late"
co imessage send "iMessage;+;chat123456789" "Lunch?"   # a group, by its chat id (quote it)
co imessage done 8F1C2A3B-4D5E-4F60-9A7B-1C2D3E4F5A6B  # took it, decided not to answer
co imessage consume -- claude -p        # one command per message, stdout is the reply
co imessage ls                          # what is waiting
co imessage chats                       # which chats have spoken, with their chat ids
co imessage log -f                      # everything, as it arrives
```

It sends **as you**: your Apple ID, from your Mac. Everyone you message sees
it come from you, so start with `send` to yourself or a friend who knows.

## Setup

Three things, all on the Mac:

1. **Messages is signed in.** Open Messages > Settings > iMessage and sign in
   with your Apple ID. `co imessage check` asks Messages whether an iMessage
   account is enabled.
2. **Full Disk Access for the app co runs in.** macOS protects
   `~/Library/Messages`. Open System Settings > Privacy & Security > Full Disk
   Access and add the app that runs `co`: Terminal, iTerm, your editor, or the
   app your agent runs in. Quit and reopen that app afterwards; the permission
   applies to new processes only. Without it, `check` says that macOS will not
   let this process read the database.
3. **Automation permission, once.** The first time `co imessage check` or
   `send` talks to Messages, macOS asks whether your terminal may control
   Messages. Click OK. If you clicked Don't Allow, turn it on under System
   Settings > Privacy & Security > Automation, under your terminal's name.

`check` exits 3 and names the step for whichever is missing. It may open the
Messages app, because asking Messages whether it is signed in starts it.

| variable | what |
|---|---|
| `CO_IMESSAGE_DB` | another database path (default `~/Library/Messages/chat.db`) |
| `CO_IMESSAGE_EVERY` | seconds between polls (default 2, at least 0.5) |

## Read and search the history

`recent`, `read` and `search` read `chat.db` itself. They need Full Disk Access
(step 2 above) and nothing else: no listener, no Automation permission. They
only read. Nothing is sent, messages stay unread in Messages, and the inbox
queue does not change.

```bash
co imessage recent -n 50                          # chat id, direct or group, time, name, last message
co imessage read "Climbing" -n 100                # a group by its name
co imessage read 0412345678 --since 7d            # a phone, with or without its country code
co imessage search 合同 --chat sam@example.com     # one chat only
co imessage search "invoice" --json               # one JSON object per line
```

- **One person is one chat.** Messages keeps separate rows for iMessage and SMS
  with the same number; `read` shows them together, in order.
- **Naming a chat:** a phone number, an email, a group's name (or part of it),
  or a chat id from `recent`. When several chats fit, `read` lists them and
  exits 1. Names saved in Contacts are not read yet, so `read Mum` finds
  nothing: use the number.
- **`search`** looks at message text and file names. Upper and lower case match.
- **What it cannot see.** Only messages on this Mac are read. With Messages in
  iCloud on, older ones may not have been downloaded. When some text could not
  be decoded, `search` says how many messages that was.
- Times are the Mac's local time; `--json` gives UTC.

Exit codes: 0, also when nothing matches; 1 when no chat, or more than one,
fits the name; 3 when macOS, Messages or Full Disk Access is missing.

`chats` and `log` are different: they show what `co imessage listen` received.

## What lands

- **Every incoming message** in a direct chat, with `mentioned: true`.
- **Every incoming message** in a group chat, with `mentioned: false`. A host's
  `listen:` with the default `mention_only` does not answer a group, because it
  would answer as you in front of everyone; `receive` and `consume` still see it.
- **Your own messages**, typed on your iPhone or Mac or sent by `co`, go to
  `own.jsonl`, never the queue, so nothing answers you. `log --chat <id>` shows
  them marked `from_me`.
- **Never**: Tapbacks, edits, group renames and member changes.

A first `listen` starts from the newest message in the database, so years of
history are not queued. After that, the last message handled is saved in
`imessage-cursor.json` in the inbox directory, and a restart carries on from
there, including anything that arrived while it was stopped.

## What a message looks like

```json
{"id":"8F1C2A3B-4D5E-4F60-9A7B-1C2D3E4F5A6B","chat":"iMessage;-;+61412345678",
 "sender":"+61412345678","sender_name":"","text":"are you free tonight?","kind":"text",
 "quoted":null,"mentioned":true,"chat_type":"direct","at":"2026-12-19T09:12:44Z"}
```

- **`id`** is the message's `guid` in chat.db.
- **`chat`** is the chat's `guid`: `iMessage;-;<handle>` for a direct chat,
  `iMessage;+;chat…` for a group (`any;-;…` on newer macOS). `send` takes it
  back as it is; quote it in the shell, because of the semicolons.
- **`sender`** is the phone number or email the message came from.
  `sender_name` is empty: names live in Contacts, which `co` does not read.
- **`text`**: newer macOS often leaves the `text` column empty and keeps the
  words in `attributedBody`; `co` reads them from there. If it cannot, the text
  is `[message text could not be read]` and `kind` is `unreadable`, so a
  consumer can say so rather than guess.
- **`kind`** is `text`, or `image` / `video` / `audio` / `document` for an
  attachment, whose text is then `[image]` and so on when it has no caption.
  `media.path` is the file in `~/Library/Messages/Attachments`, already on the
  Mac; if iCloud has not downloaded it yet, `media.error` says so.
- **`quoted`** is the message an inline reply answers, read from chat.db.

## Sending

`co imessage send <who> "text"` takes a chat id from `co imessage chats`, or a
phone number with its country code or an email on iMessage (sent to that
participant of your iMessage account). `co imessage reply <id>` sends to the
chat the message came from.

Text and recipient are passed to `osascript` as arguments, never pasted into the
script, so quotes and newlines in a message are just text. Messages' AppleScript
returns nothing on send, so `co` reads the new message's `guid` back from
chat.db and prints it; if the row has not appeared within five seconds it
prints `unconfirmed-<time>` instead, and the message may still have gone.

What it cannot do (Messages' AppleScript has no command for them): reply inline
to a specific message (a reply is a plain message in the same chat), edit,
unsend, Tapbacks, and pictures or files (`--image`, `--file`). `edit`, `delete`
and `react` exist so the verbs match every provider; they exit 1 and send
nothing. A phone number that is not on iMessage is not sent as SMS.

Sending needs macOS 11 or later.
