"""
Purpose: Where a simulated robot is, in numbers with names
LLM-Note:
  Dependencies: imports from [math, numpy, mujoco (extra), mujoco_sim/simulation.py] | imported by [mujoco_sim/controller.py, picture.py, cli/commands/mujoco_commands.py] | tested by [tests/unit/test_mujoco_state.py]
  Data flow: Simulation + one moment (MjData) → describe() → the dict `co mujoco state` prints and a controller gets
  State/Effects: none
  Integration: one shape for both readers: what an agent reads on the command line is what its controller is given
  Performance: called 50 times a simulated second by a controller, so names are looked up once per Simulation

Metres, seconds, radians, newtons. Tilt and heading are degrees, because they are for judging and not for computing.
"""

import math

from .simulation import engine, names


def base_body(model):
    """The body that carries the robot: of those that move freely, the one with the most joints. None if it is fixed."""
    mujoco = engine()
    free = [int(model.jnt_bodyid[joint]) for joint in range(model.njnt)
            if model.jnt_type[joint] == mujoco.mjtJoint.mjJNT_FREE]
    roots = [int(model.body_rootid[body]) for body in model.jnt_bodyid]
    return max(free, key=lambda body: roots.count(int(model.body_rootid[body])), default=None)


class Describer:
    """Says where the robot of one simulation is, at any moment of it."""

    def __init__(self, simulation):
        self.model = simulation.model
        self.bodies, self.joints, self.controls, self.sensors, self.sites = (
            names(self.model, kind) for kind in ("body", "joint", "actuator", "sensor", "site"))
        self.ranges = {name: _round(self.model.actuator_ctrlrange[index]) if self.model.actuator_ctrllimited[index]
                       else None for index, name in enumerate(self.controls)}
        self.meanings = {name: self._meaning(index) for index, name in enumerate(self.controls)}
        self.base = base_body(self.model)
        self.upright = engine().MjData(self.model)   # as the robot file draws it, before any pose is applied
        engine().mj_kinematics(self.model, self.upright)

    def describe(self, data) -> dict:
        found = {"time": _round(data.time)}
        if self.base is not None:
            found["base"] = self.pose(data)
        found["joints"], found["joint_speeds"] = self._joints(data)
        found["controls"] = {name: _round(value) for name, value in zip(self.controls, data.ctrl)}
        found["control_ranges"], found["control_means"] = self.ranges, self.meanings
        found["touching"] = self.touching(data)
        found["sensors"] = {name: self._sensor(data, index) for index, name in enumerate(self.sensors)}
        found["sites"] = {name: _round(data.site_xpos[index]) for index, name in enumerate(self.sites)}
        found["objects"] = self._objects(data)
        return found

    def pose(self, data) -> dict:
        """Where the base is, and how far it leans and turned from how the robot file draws it.

        Not from the start: a pose that already leans would count as upright. And not from the body's own z axis:
        in some files that points sideways.
        """
        now, before = (moment.xmat[self.base].reshape(3, 3) for moment in (data, self.upright))
        leaning = float((now @ before.T)[2, 2])   # the drawing's "up", carried along with the body
        turned = now @ before.T
        return {"body": self.bodies[self.base], "position": _round(data.xpos[self.base]),
                "velocity": _round(self._velocity(data)),
                "tilt_degrees": round(math.degrees(math.acos(max(-1.0, min(1.0, leaning)))), 1),
                "heading_degrees": round(math.degrees(math.atan2(turned[1, 0], turned[0, 0])), 1) + 0.0}

    def _velocity(self, data):
        import numpy
        mujoco = engine()
        both = numpy.zeros(6)
        mujoco.mj_objectVelocity(self.model, data, mujoco.mjtObj.mjOBJ_XBODY, self.base, both, 0)
        return both[3:]

    def _meaning(self, index: int) -> str:
        """What a number sent to this control asks for, such as "position of left_knee"."""
        mujoco, model = engine(), self.model
        moved = model.actuator_trntype[index]
        joint = moved == mujoco.mjtTrn.mjTRN_JOINT or moved == mujoco.mjtTrn.mjTRN_JOINTINPARENT
        what = self.joints[int(model.actuator_trnid[index][0])] if joint else self.controls[index]
        gain, bias = model.actuator_gainprm[index][0], model.actuator_biasprm[index]
        fixed = model.actuator_gaintype[index] == mujoco.mjtGain.mjGAIN_FIXED
        if fixed and model.actuator_biastype[index] == mujoco.mjtBias.mjBIAS_NONE:
            return f"force on {what}"
        if fixed and model.actuator_biastype[index] == mujoco.mjtBias.mjBIAS_AFFINE:
            if bias[1] == -gain:
                return f"position of {what}"
            if bias[1] == 0 and bias[2] == -gain:
                return f"speed of {what}"
        return f"see the robot file, for {what}"

    def _joints(self, data) -> tuple:
        mujoco = engine()
        positions, speeds = {}, {}
        for index, name in enumerate(self.joints):
            kind, place, speed = (int(field[index]) for field in
                                  (self.model.jnt_type, self.model.jnt_qposadr, self.model.jnt_dofadr))
            if kind == mujoco.mjtJoint.mjJNT_FREE:
                continue
            ball = kind == mujoco.mjtJoint.mjJNT_BALL
            positions[name] = _round(data.qpos[place:place + 4] if ball else data.qpos[place])
            speeds[name] = _round(data.qvel[speed:speed + 3] if ball else data.qvel[speed])
        return positions, speeds

    def touching(self, data) -> list:
        """Each pair of bodies in contact, strongest first. The one that can't move, such as the floor, comes second."""
        import numpy
        mujoco = engine()
        force, pairs = numpy.zeros(6), {}
        for index in range(data.ncon):
            geoms = data.contact[index].geom
            if min(geoms) < 0:   # cloth and soft bodies have no geom
                continue
            mujoco.mj_contactForce(self.model, data, index, force)
            bodies = sorted((int(self.model.geom_bodyid[geom]) for geom in geoms),
                            key=lambda body: (self.model.body_weldid[body] == 0, body))
            pair = tuple(self.bodies[body] for body in bodies)
            pairs[pair] = pairs.get(pair, 0.0) + float(force[0])
        return [{"body": a, "on": b, "newtons": round(newtons, 2)}
                for (a, b), newtons in sorted(pairs.items(), key=lambda item: -item[1]) if newtons >= 0.005]

    def _sensor(self, data, index):
        place, size = int(self.model.sensor_adr[index]), int(self.model.sensor_dim[index])
        return _round(data.sensordata[place] if size == 1 else data.sensordata[place:place + size])

    def _objects(self, data) -> dict:
        """Everything else that moves freely, such as a ball or a box."""
        mujoco = engine()
        return {self.bodies[body]: _round(data.xpos[body]) for body in
                (int(self.model.jnt_bodyid[joint]) for joint in range(self.model.njnt)
                 if self.model.jnt_type[joint] == mujoco.mjtJoint.mjJNT_FREE) if body != self.base}


def _round(value):
    """Four decimals: a tenth of a millimetre, and short enough to read. Zero is never -0.0."""
    if hasattr(value, "__len__"):
        return [round(float(item), 4) + 0.0 for item in value]
    return round(float(value), 4) + 0.0
