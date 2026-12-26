# The robot that heard nothing

*2026-12-26*

Unitree makes a robot dog, the Go2, and publishes a Python SDK and a simulator for it. We wanted an agent to read the robot, let it walk a little, and above all stop it. We started in the simulator.

The SDK asks for an old version of its messaging library, with ready builds up to Python 3.10. `co` needs 3.11. So we tried the newest version of the library. It installed, the SDK loaded, it connected without an error, and no message ever came. Next to it, the old version read the same robot in a hundredth of a second. A stop command that connects and reaches nobody is worse than one that fails to install. `co unitree` now runs the SDK in a Python of its own, and refuses the newer library by name.

The simulator had a surprise too. It takes orders for single motors. Standing and walking are programs inside the real robot, so we wrote a stand-in for them, a plain trot, to have something to stop.

Then we measured stopping, in the middle of a walk.

Ctrl-C reached the robot in about 10 milliseconds, and killing `co` outright in 16. `co unitree stop` in a second terminal took two seconds, because `co` and the SDK each need one to start. The command now leaves a mark on the disk before it loads the SDK, and the walk looks for that mark ten times a second. That made it 0.9 seconds, and 1.6 on a second try while the computer was busy.

```bash
co unitree walk --forward 0.3 --seconds 2 --yes
co unitree stop
```

The emergency stop is still the remote in a person's hand.

`co unitree` is experimental. If your robot does something else than the command said, write to aaron@openonion.ai with the command and what it printed.
