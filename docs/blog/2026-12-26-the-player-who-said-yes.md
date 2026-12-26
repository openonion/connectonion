# The player who said yes

*2026-12-26*

Agents ask small questions all day: merge these notes, send this draft, keep the old name. A game controller has two big buttons for that, and it lies on many desks. `co gamepad ask` buzzes it, shows the question, and prints `yes` for A and `no` for B.

The danger is obvious once you hold one. In a game, A is jump.

The first plan was to look for a full-screen game and stay silent if one was running. Operating systems can tell you that a window fills the screen. They are less sure about what it is, and plenty of people keep a terminal or a film full screen all day. Games also run in windows.

The controller knows better. SDL, the library that reads it, comes with a virtual controller for tests, so we wrote a small player that pushes a stick and jumps every 0.7 seconds. Then we asked "Delete the old notes?" with no protection at all. The answer arrived 0.7 seconds later: yes.

Now the controller has to lie still for one second before anything is asked. The same player gets no question and no buzz, and the agent reads:

```
The controller is in use, so the question was not asked.
unclear
```

Then we tried a racing game, where the player only holds a trigger down. SDL reports changes, and a trigger held steady changes nothing, so a second of listening heard nothing. The command also looks at where the sticks and triggers are now.

Somebody who rests for a second and then jumps can still say yes by accident. Ask for the things that matter another way.

`co gamepad` is experimental. If a button has the wrong name on your controller, write to aaron@openonion.ai with its model and what `co gamepad test` printed.
