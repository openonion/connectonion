# Work on a robot in simulation: `co mujoco`

**Experimental.** Works with MuJoCo 3.3 to 4.2. If something goes wrong, please open a
[GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

[MuJoCo](https://mujoco.org) is a physics simulator that robot builders use. Normally you write a Python script for it.
`co mujoco` lets an agent such as Claude Code or Codex use it with nine small commands: load a robot, move it, look at
a picture, and try again.

```bash
pip install 'connectonion[mujoco]'
```

On a Linux computer without a screen, pictures also need `apt-get install -y libegl1 libgl1-mesa-dri`.

## One simulation is one file

`load` makes a `.sim` file. Every other command takes that file, does one thing, and stops. Nothing runs in the
background, so time in the simulation stands still until you move it.

- **Try two ideas from the same moment:** `cp walk.sim try2.sim`.
- **Two agents:** give each its own file. If two commands change one file at the same time, the second one is refused.
- **Clean up:** delete the file.

| Command | What it does | Changes the file |
|---|---|---|
| `co mujoco load ROBOT SIM` | Starts a simulation and prints the robot's joints, controls and ranges | Makes it |
| `co mujoco state SIM` | Prints where everything is now | No |
| `co mujoco step SIM --for S [CONTROL=VALUE]...` | Sets controls, holds them, lets time pass | Yes |
| `co mujoco run SIM CONTROLLER --for S` | Lets your Python function drive, and sums up how it went | Yes |
| `co mujoco reset SIM` | Starts again from zero, with the robot file as it is now | Yes |
| `co mujoco rewind SIM SECOND` | Goes back to an earlier second | Yes |
| `co mujoco look SIM` | One picture of now | No |
| `co mujoco frames SIM` | The past as one sheet of pictures, for the agent | No |
| `co mujoco film SIM FILM` | The past as a `.gif` or `.mp4`, for you | No |

Every command prints one JSON object on stdout and names a good next command on stderr (on Windows, only in a
terminal). A refusal says what would be right, exits 1 and saves nothing. Exit 2 means the command line itself was
wrong.

## Try it

Save this robot as `robot.xml`. It is a box on two wheels, and its starting pose, `home`, leans 10 degrees forward.

```xml
<mujoco model="balancer">
  <option timestep="0.002"/>
  <worldbody>
    <light pos="0 0 3"/>
    <geom name="floor" type="plane" size="5 5 0.1" rgba="0.8 0.8 0.8 1"/>
    <body name="box" pos="0 0 0.05">
      <freejoint/>
      <geom type="box" pos="0 0 0.12" size="0.03 0.06 0.1" mass="1" rgba="0.9 0.4 0.1 1"/>
      <site name="imu"/>
      <body name="left_wheel" pos="0 0.08 0">
        <joint name="left_wheel" axis="0 1 0" damping="0.01"/>
        <geom type="cylinder" size="0.05 0.01" euler="90 0 0" mass="0.1"/>
      </body>
      <body name="right_wheel" pos="0 -0.08 0">
        <joint name="right_wheel" axis="0 1 0" damping="0.01"/>
        <geom type="cylinder" size="0.05 0.01" euler="90 0 0" mass="0.1"/>
      </body>
    </body>
  </worldbody>
  <actuator>
    <motor name="left_motor" joint="left_wheel" ctrlrange="-1 1"/>
    <motor name="right_motor" joint="right_wheel" ctrlrange="-1 1"/>
  </actuator>
  <sensor>
    <framezaxis name="up" objtype="site" objname="imu"/>
    <gyro name="gyro" site="imu"/>
  </sensor>
  <keyframe>
    <key name="home" qpos="0 0 0.05 0.9962 0 0.0872 0 0 0"/>
  </keyframe>
</mujoco>
```

Left alone, it falls over:

```bash
co mujoco load robot.xml balance.sim
co mujoco step balance.sim --for 2
co mujoco frames balance.sim --from left
```

Open `balance-frames.png`: eight frames, each with its time, position and tilt.

Now write a controller. `control(state)` gets exactly what `co mujoco state` prints, and returns the controls to change.
Save it as `balance.py`:

```python
def control(state):
    lean, lean_speed = state["sensors"]["up"][0], state["sensors"]["gyro"][1]
    speed = state["base"]["velocity"][0]
    push = 2 * lean + 0.1 * lean_speed + 0.4 * speed
    return {"left_motor": push, "right_motor": push}
```

```bash
co mujoco reset balance.sim
co mujoco run balance.sim balance.py --for 5
```

`run` answers with what you need to judge it: how far the robot moved, how much it leaned and when, whether it passed 60
degrees, what touched the ground and how often, and which controls you asked too much of. This one comes to rest
upright, about 9 centimetres from where it started.

## Working on a gait

1. `reset`, then `run`. Compare the summary with the last one.
2. If it fell, look at the `frames` of the half second before `tilt_passed_60_degrees_at`, with `--start` and `--end`.
3. Change one thing in the controller, and go again.

`rewind SIM 1.2` goes back to just before a fall, so you can try something else from there. The last two minutes are
kept, 30 frames a second. After you edit the robot file, `reset` reads it again.

## Where to get a robot

- [MuJoCo Menagerie](https://github.com/google-deepmind/mujoco_menagerie) has well-made models of real
  robots. Clone it and load a folder's `scene.xml`.
- A `.urdf` file loads too, if its meshes are where it says.
- [`examples/mujoco`](https://github.com/openonion/connectonion/tree/main/examples/mujoco) makes the Open Duck Mini, a
  small open-source walking robot, walk.

## Good to know

- Units are metres, seconds, radians and newtons. Tilt and heading are degrees from how the robot file draws
  the robot, before any pose. x is forward, y is left, z is up.
- What a control asks for depends on the robot. `control_means` says it: `position of left_knee`, `speed of` or
  `force on` (a torque, for a joint that turns).
- `step` refuses a value outside a control's range. `run` limits it and counts how often, because a controller that
  sometimes asks too much is normal.
- Some robot files let only the feet touch the floor. A robot like that sinks through it when it falls.
- `run` executes your Python file with your rights, like `python balance.py` would. Read a controller somebody else wrote
  before you run it. A `.sim` file holds only numbers and the path of the robot file.
- The same commands give the same result on the same computer and MuJoCo version. Another processor or version can differ
  in the last digits, and a walking robot turns those into a different step.
- A gait that works here is not proof that it works on the real robot.
