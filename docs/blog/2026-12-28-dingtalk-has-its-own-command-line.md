# DingTalk has its own command line, so we call it

`co dingtalk` could find a colleague and do nothing with them. It can now read your calendar, to-dos, documents and meeting notes, and create an event or a to-do, or send a message as your bot.

```bash
co dingtalk calendar --from 2027-01-04 --to 2027-01-08
co dingtalk todo-create "Send the contract" --assign USER_ID --due 2027-01-05
```

DingTalk publishes `dws`, an official command line that keeps the login and knows the API. Each command here is one call to it, and its answer is printed as it came. If DingTalk changes an endpoint, `dws` is the thing to upgrade.

Two things are ours. Anything that changes DingTalk is previewed first and happens with `--yes`. And a time can be written as `2027-01-05 14:00`: `dws` wants the time zone spelled out, so `co` adds this computer's.

The rest of `dws`, such as approvals and attendance, is still there under its own name.

No DingTalk account was signed in where this was written. The requests were checked with the dry run built into `dws`, which reads the flags and shows what it would send.
