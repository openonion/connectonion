# Who stops the robot

*2026-12-26*

[Pybricks](https://pybricks.com) lets a LEGO hub run Python, and its tool can send a program over Bluetooth. We wanted an agent to write a program, run it, read what the robot printed and try again. The plan was to call that tool with a time limit.

Pybricks also publishes a virtual hub: the hub's firmware, built for a computer, with simulated motors. We sent it a program that turns a motor forever and prints the angle.

Then we killed the command that had sent it, and started a second program. The hub answered that it was busy. The first program was still turning the motor, with nobody on the other end.

The firmware's source says what that means on a hub with Bluetooth. It stops announcing itself when a program starts, so once the connection is lost, nothing can connect again until the program ends. The person in the room has to press the button.

So a time limit that only gives up waiting would leave a robot driving. `co lego run` tells the hub to stop the program before it lets go of the connection. That holds at the time limit, on `co lego stop` from another terminal, on Ctrl-C, and when an agent's shell loses patience and asks the command to end.

```
angle 1187
angle 1437
The program was stopped (SystemExit).
{"ended": "time limit", "hub": "Rover"}
```

A broken connection and a hard kill stay out of reach. The error and the guide both say to press the button.

`co lego` is experimental. If your robot does not stop when it should, write to aaron@openonion.ai with the program and the hub you have.
