# co qq could send to ids it never saw

`co qq send group <openid>` has worked since the command arrived. The help said where the openid comes from: "a bot event". `co` did not receive bot events. You needed another program to use ours.

Now `co qq` is an inbox, with the verbs `co telegram` and `co slack` have:

```bash
co qq receive -t 60               # the next message, one JSON line
co qq reply <message-id> "On it"  # answers in that chat
```

QQ can deliver events to a web address you host, or over a connection the bot opens itself. We use the second, so a laptop behind a home router works and there is nothing to expose.

QQ answers a private chat, a group, a guild channel and a guild direct message through four different paths, and the ids look alike. So a chat here is `group:…` or `user:…`, not a bare id, and `reply` never has to guess.

Two of QQ's rules shaped the rest. It closes the connection when a bot asks for a kind of message it is not allowed, without saying which, so the listener asks for fewer and tries again. And it refuses the same answer number twice for one message. We count only the answers that went through, so a retry after a broken connection is refused rather than posted twice.

This is experimental. It has run against a local server that speaks the protocol and against QQ's sign-in with a made-up bot id, which QQ refused as it should. It has not yet run with a real bot. LINE is not included: it only delivers to a public web address.
