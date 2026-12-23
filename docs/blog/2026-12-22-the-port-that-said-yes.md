# The port that said yes

On Windows, `co ai` worked the first time. Open it again while the first one was still running, and it came up looking healthy: banner, address, everything. In the chat it stayed offline.

Before starting, co asks the system whether port 8000 is free, by borrowing it for a moment. We asked in the way that is right on a Mac and on Linux. On Windows the same request means "let me in even if someone is sitting there", and Windows said yes. So co announced itself, then tried to open the port for real, and failed with an error that scrolled past.

Now co asks each system in its own way. A taken port stops `co ai` before it announces anything, and the message says what to type:

```
[host] Port 8000 is already in use — an earlier `co ai` still running, or another program?
       Close it, or use another port: co ai --port 8001
```

The advice was off too. It used to talk about editing a settings file that `co ai` does not read its port from.

We have checked how the question is asked, not yet the answer from a real Windows machine. That comes next.
