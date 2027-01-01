# The full line that looked fine

*2026-12-26*

A video call breaks up. The cause can be the Wi-Fi, the router or the line, and an agent could not ask the router anything. `co router check` now measures each step and names the slow one.

The plan was to use delay. Ping the router from the computer, ping the internet from the router, and compare. We started a real OpenWrt router in a container and gave it a line of 5 megabits.

The first test was easy. We threw away part of the ping answers on the computer's side, and `check` said "this computer to the router". Then we switched off the machine that played the internet, and it named the line.

The busy line was the third test. One download filled it: the router counted 4.95 megabits per second, out of 5. `check` said that every step was fine. The pings had gone from 0.1 to 31 milliseconds, which is no reason to blame anything. Six downloads at once made it 82, still a delay that many healthy lines have.

So a delay cannot tell a full line from a long one. The traffic counter can, once the size of the line is known. That number is on the internet bill, and an agent can ask for it:

```bash
co router check --line-mbps 5
```

```json
{"slow_step": "the line is full", "traffic": {"down_mbps": 4.9, "up_mbps": 0.07}}
```

Without the number, `check` still prints the traffic, and its note says what it could not judge.

ASUS and OpenWrt are read over your own `ssh`. UniFi has an official API on the console at home. `co router` only reads, and it never shows which sites somebody visits.

It is experimental. If it blames the wrong step, write to aaron@openonion.ai with what it printed.
