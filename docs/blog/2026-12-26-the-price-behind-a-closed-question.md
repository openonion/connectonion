# The price behind a closed question

*2026-12-26*

Samsung began to charge for its SmartThings API this winter. The plan costs 4.99 US dollars a month and is sold in nine countries. Home Assistant's integration needs it. So we planned `co smartthings` as a command for people who pay, with a warning in the first line of its help.

The plan page has a list of questions at the bottom, and each answer stays hidden until you click. One of them asks whether the plan affects the command line. The answer is that most of it is free, and that only the commands for making and managing apps need a plan. SmartThings has an official command line with its own sign-in, and `co smartthings` was going to use it anyway. The warning became a note about the price of something else.

The trial had its own surprise. We ran the real command line against a small pretend SmartThings server and asked for 22 degrees. The server answered `FAILED`. The command line printed this and exited with 0:

```
Command executed successfully
```

It prints that line without looking at what the answer says. So `co smartthings set` asks the device afterwards, and prints `"confirmed": false` when the old temperature is still there.

`co smartthings wait washer` returns when a wash is over. It asks every four minutes, and every minute near the end. Our pretend wash of seven minutes took six questions, and the command returned 45 seconds after the end.

`co smartthings` is experimental. If it calls a wash finished too early, write to aaron@openonion.ai with what `co smartthings status washer` printed.
