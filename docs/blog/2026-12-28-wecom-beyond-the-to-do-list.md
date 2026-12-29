# WeCom beyond the to-do list

`co wecom` could find a colleague and handle to-dos. It now also reads the calendar, documents and meeting notes, creates an event, and sends a message as your bot.

```bash
co wecom meetings --search "weekly" --from 2027-01-04
co wecom send "The report is ready" --chat CHAT_ID
```

WeCom publishes `wecom-cli`, which keeps the login. Each command here is one call to it. Sending goes through the bot, not through you: `co wecom chats` lists the last 20 chats the bot is in, and the preview shows the text and the chat before anything leaves.

Finishing a to-do has a choice in it. WeCom can finish it for you, or for everyone it was given to. `co wecom todo-done` finishes your part, and `--everyone` has to be asked for.

`wecom-cli` has a dry run, but it lets a wrong field through. So every request was compared with the field definitions the tool itself publishes, for its version 1.2.1 and 1.3.6. No WeCom account was signed in, so nothing has been read from or sent to a real company yet.
