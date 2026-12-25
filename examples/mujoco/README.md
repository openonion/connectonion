# An agent makes the Open Duck Mini walk

[Open Duck Mini](https://github.com/apirrone/Open_Duck_Mini) is a small walking robot that anyone can print and build.
`open_duck_walk.py` makes it walk in the MuJoCo simulator, through [`co mujoco`](../../docs/cli/mujoco.md).

```bash
pip install 'connectonion[mujoco]'
git clone --depth 1 https://github.com/apirrone/Open_Duck_Playground
co mujoco load Open_Duck_Playground/playground/open_duck_mini_v2/xmls/scene_flat_terrain.xml duck.sim
co mujoco run duck.sim open_duck_walk.py --for 60
co mujoco film duck.sim duck.gif --from left
```

The last test, on Linux with MuJoCo 4.2 and the robot at commit `b9be205`: 60 seconds without falling, 8.2 metres
forward, 7 centimetres off a straight line. It waddles: the body leans up to 19 degrees.

Two limits. The controller asks a little more of the knees and hips than they can do, and `run` says so. And it was only
ever tried in simulation, on a flat floor, never on the real robot.

The robot's files belong to their authors and aren't copied here.
