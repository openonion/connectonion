# An address with the end missing

*2026-12-27*

An agent's address is `0x` and 64 more characters. Nobody types that. People copy it, and sometimes the copy stops early: a log line was cut, or a folder happened to be named after the first 40 characters.

In September someone gave such an address to `co proxy share`. The command accepted it and kept retrying a host that could not exist. We fixed that command and moved on.

Today we tried the same address on its neighbours. `co call` said this:

```text
connect failed
```

`co remote-browser` said the same. Both are true. Neither tells you that the address is short, so you go and look at the network, the firewall and the other machine.

Now all of them ask the same question before dialling:

```text
'0x21a6aaaa' is not a complete agent address — one is 0x followed by 64 hex characters; this has 8.
Copy the agent's whole address, then: co call 0x... <command>
```

`co call`, `co send`, `co remote-browser` and `co proxy` share one check, in one place. `co remote-browser config` uses it too, so a short address is no longer remembered for later.
