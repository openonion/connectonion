# co unitree

Read a Unitree Go2 robot dog, let it stand and walk, and stop it.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co unitree state --sim                                  # Unitree's simulator on this computer
co unitree state                                        # battery, mode, tilt, speed, position
co unitree stand --yes
co unitree walk --forward 0.3 --seconds 2 --yes
co unitree walk --turn 0.8 --seconds 2 --yes            # about a quarter turn to the left
co unitree stop
```

`stand` and `walk` print a preview until `--yes`. The preview shows the direction, speed, time, distance and the robot's battery.

## Safety

The robot walks without looking. It does not avoid people, stairs or walls. Keep a person next to it with the robot's own remote: that is the emergency stop, and `co` is not.

- A walk lasts 10 seconds at most, at up to 1 metre a second forward, 0.5 backward, 0.4 sideways and 1.5 radians a second of turning.
- A robot that does not confirm a stop first is never told to walk.
- **Ctrl-C** in the terminal of the walk is the fastest stop from the keyboard. If `co` is killed, the robot is told to stop as well.
- **`co unitree stop`** works from any terminal on the computer. It reaches the robot after one to two seconds, most of them for starting `co`. From another computer it takes about a second more.
- If the cable is pulled during a walk, no stop can reach the robot. What it does then is up to the robot.

`stop` is Unitree's `StopMove`: the robot stops and stays on its feet. Unitree's other call, `Damp`, lets the legs go limp, and `co` never uses it.

## Setup

Unitree's SDK needs a library (cyclonedds 0.10.2) that has ready builds up to Python 3.10, and `co` needs 3.11. So the SDK gets a Python of its own, on Linux or macOS:

```bash
uv venv --python 3.10 ~/unitree
uv pip install --python ~/unitree/bin/python git+https://github.com/unitreerobotics/unitree_sdk2_python
co env set UNITREE_PYTHON /home/you/unitree/bin/python    # the full path
co env set UNITREE_NETWORK eth0                           # the network interface with the robot's cable
```

A newer cyclonedds installs without a complaint, connects, and hears nothing from the robot. `co` checks for that and says so.

Which robots: this is the SDK for the Go2 EDU. A robot seller says that the Go2 Air and Pro do not accept it, and most people own one of those.

## The simulator

[unitree_mujoco](https://github.com/unitreerobotics/unitree_mujoco) is Unitree's own simulator:

```bash
git clone https://github.com/unitreerobotics/unitree_mujoco
uv pip install --python ~/unitree/bin/python mujoco pygame
cd unitree_mujoco/simulate_python       # set USE_JOYSTICK = 0 in config.py if you have no gamepad
~/unitree/bin/python unitree_mujoco.py
```

`co unitree state --sim` reads the robot in it. Battery and mode are `null` there, since the simulator has neither.

Standing up and walking are programs inside the real robot. Unitree's simulator comes without them: it takes orders for single motors only. `stand`, `walk` and `stop` say so with `--sim`, unless you run a program there that offers Unitree's `sport` service.

## Limits

- Go2 only. Unitree's B2, G1, H1 and others have other calls.
- No camera, no tricks such as flips, and no walking to a place.

Sources: [official SDK](https://github.com/unitreerobotics/unitree_sdk2_python), [simulator](https://github.com/unitreerobotics/unitree_mujoco). Issue: [#4248](https://github.com/openonion/connectonion/issues/4248).
