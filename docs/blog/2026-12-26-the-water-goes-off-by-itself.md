# The water goes off by itself

*2026-12-26*

FarmBot is an open source robot that drives over a vegetable bed and waters it. We wanted an agent to be able to say "five seconds of water for the spinach".

The obvious program says "water on", counts to five and says "water off". If the laptop goes to sleep at three, nobody says the second part.

FarmBot's orders can hold several steps, so `co farmbot water` sends all of them together: up, across to the plant, water on, wait, water off. The robot keeps the list and works through it.

We had no robot. FarmBot publishes the software that runs on one, so we compiled the part that reads the orders and put a pretend bed underneath, one that writes down where the arm is and when the water runs. Then we killed our own program while the water was on. The robot finished its four seconds and closed the water.

A stop also behaved. The robot locks, drops the rest of the list, and does not pick it up again after the unlock.

Reading that code showed a trap we had missed. Each order starts at once, next to the one that is running. Send "move" while the spinach is being watered, and the arm drives off with the water still on. So `co farmbot` asks the robot first, and refuses to move it while water runs.

```bash
co farmbot plants
co farmbot water 42 --seconds 5 --yes
co farmbot stop
```

If a stop gets no answer, the command says that nobody knows whether it worked, and points to the red button on the robot.

`co farmbot` is experimental. If your bed gets wet in the wrong place, write to aaron@openonion.ai with the command you ran.
