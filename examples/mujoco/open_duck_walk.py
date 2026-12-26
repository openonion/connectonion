"""Makes the Open Duck Mini walk in MuJoCo, for `co mujoco run`. README.md has the commands.

Each foot follows a path: on the ground it slides back, in the air it lifts and goes forward, half a step apart. Two
corrections keep the duck up: the feet move with how far it pitches, and the hips roll with how far it rolls.
The numbers came from a random search that rewarded staying up and walking straight for 20 seconds.
"""

import math

STEPS_PER_SECOND = 1.8974   # full cycles, a step of each foot
STRIDE, LIFT = 0.0314, 0.0070   # metres, half a step's length and its height
HIP_HEIGHT, HIP_WIDTH = 0.1161, 0.1374   # metres, radians
ON_GROUND = 0.5114   # share of a cycle
SWAY, SWAY_PHASE = 0.1329, -0.1098   # radians, cycles
FOOT_FORWARD, TOE = 0.0018, -0.0441   # metres, radians
PITCH, PITCH_SPEED = -0.0459, 0.0001   # metres of foot per unit of lean, and per rad/s
ROLL, ROLL_SPEED = -0.4049, 0.0589   # radians of hip per unit of lean, and per rad/s
STRAIGHT = 0.0210   # radians of hip per radian off course
BONE = 0.07865   # metres, thigh and shin alike


def leg(forward, height):
    """Hip, knee and ankle angles that put a flat foot this far forward and this far below the hip."""
    reach = min(math.hypot(forward, height), 2 * BONE * 0.999)
    knee = 2 * math.acos(reach / (2 * BONE))
    hip = -(knee / 2 + math.atan2(forward, height))
    return hip, knee, -(hip + knee)


def foot(phase, stride, lift):
    """Where a foot is in its cycle: metres forward of the middle, metres off the ground."""
    phase %= 1
    if phase < ON_GROUND:
        return stride * (1 - 2 * phase / ON_GROUND), 0.0
    in_air = math.pi * (phase - ON_GROUND) / (1 - ON_GROUND)
    return -stride * math.cos(in_air), lift * math.sin(in_air)


def control(state):
    up, turning = state["sensors"]["upvector"], state["sensors"]["gyro"]
    start = min(1, state["time"])   # the first second grows from standing to full steps
    phase = STEPS_PER_SECOND * state["time"]
    shift = PITCH * up[0] + PITCH_SPEED * turning[1] + FOOT_FORWARD
    roll = (SWAY * start * math.sin(2 * math.pi * (phase + SWAY_PHASE)) + ROLL * up[1] + ROLL_SPEED * turning[0])
    controls = {}
    for side, offset, sign in (("left", 0.0, 1), ("right", 0.5, -1)):
        forward, lifted = foot(phase + offset, STRIDE * start, LIFT * start)
        hip, knee, ankle = leg(forward + shift, HIP_HEIGHT - lifted)
        controls[f"{side}_hip_yaw"] = STRAIGHT * math.radians(state["base"]["heading_degrees"])
        controls[f"{side}_hip_roll"] = sign * HIP_WIDTH + roll
        controls[f"{side}_hip_pitch"] = sign * hip   # the right hip's motor is mounted the other way round
        controls[f"{side}_knee"] = knee
        controls[f"{side}_ankle"] = ankle + TOE
    return controls
