"""One MuJoCo simulation as one file, for agents that work on a robot (`co mujoco`).

Four small parts: `simulation` keeps the file and moves time forward, `state` says where the robot is in plain
numbers, `controller` drives it with a function the agent wrote, and `picture` draws it.
MuJoCo is the optional extra `connectonion[mujoco]`; nothing here is imported until a command needs it.
"""


class SimulationError(Exception):
    """A refusal in words an agent can act on. It ends on `Next:` when one command fixes it."""
