"""Tell a nod from a shake in AirPods head movement (#4352). Pure functions, so every number here is tested offline.

A sample is (seconds, pitch, yaw), the angles in radians. The rule is made so that a doubt is never a yes: looking down
at a chopping board, turning to a noise, walking, chewing and nodding along to music must all come out as None.

- A swing is one movement between two turning points.
- A gesture is a run of quick swings with no pause at the turning points, then a still head.
- A nod is two swings or more, down and up. A shake is three or more, because a glance to the side and back is two.
"""

from math import degrees, pi, radians

NOD, SHAKE = radians(8), radians(10)   # smallest swing that counts
QUICK = 0.45          # seconds for the middle of a swing, from 20% to 80% of it
PAUSE = 0.45          # longest stop at a turning point; looking at something stops for longer
REST = 0.7            # still for this long before a gesture counts as finished
MOST = 10             # more swings than this in one run is music, not an answer
OTHER = 0.6           # the other axis may move this much of the main one
FASTEST = 15.0        # radians a second. Faster is macOS setting a new "straight ahead", not a head


def smooth_path(samples: list, axis: int) -> list:
    """The angle over time without the step at a half turn and without sudden new zero points."""
    path = [0.0]
    for before, now in zip(samples, samples[1:]):
        step = (now[axis] - before[axis] + pi) % (2 * pi) - pi
        path.append(path[-1] + (step if abs(step) <= FASTEST * max(now[0] - before[0], 0.005) else 0.0))
    return path


def swings(times: list, path: list, least: float) -> list:
    """Every swing of at least `least`: its two turning points, its size, and where its middle part began and ended."""
    turns, low, high, direction = [], 0, 0, 0
    for index, angle in enumerate(path):
        high = index if angle > path[high] else high
        low = index if angle < path[low] else low
        if direction >= 0 and path[high] - angle >= least:
            turns.append(high)
            direction, low = -1, index
        elif direction <= 0 and angle - path[low] >= least:
            turns.append(low)
            direction, high = 1, index
    if direction:
        turns.append(high if direction > 0 else low)
    found = []
    for first, last in zip(turns, turns[1:]):
        size = path[last] - path[first]
        done = [(path[index] - path[first]) / size for index in range(first, last + 1)]
        left = first + max(index for index, part in enumerate(done) if part <= 0.2)
        arrived = first + min(index for index, part in enumerate(done) if part >= 0.8)
        found.append({"size": abs(size), "from": left, "to": arrived, "left": times[left], "arrived": times[arrived]})
    return found


def _runs(found: list) -> list:
    """Swings that follow each other quickly, as lists. A slow swing belongs to no run."""
    runs = []
    for swing in found:
        if swing["arrived"] - swing["left"] > QUICK:
            runs.append([])
        elif runs and runs[-1] and swing["left"] - runs[-1][-1]["arrived"] <= PAUSE:
            runs[-1].append(swing)
        else:
            runs.append([swing])
    return [run for run in runs if run]


def _gesture(times: list, path: list, other: list, least: float, fewest: int):
    """When the first finished gesture on this axis ended, or None."""
    found = swings(times, path, least)
    for run in _runs(found):
        after = [swing["left"] for swing in found if swing["left"] >= run[-1]["arrived"] and swing is not run[-1]]
        still = min(after, default=times[-1]) - run[-1]["arrived"]
        beside = other[run[0]["from"]:run[-1]["to"] + 1]
        if (fewest <= len(run) <= MOST and still >= REST
                and max(beside) - min(beside) <= OTHER * max(swing["size"] for swing in run)):
            return run[-1]["arrived"]
    return None


def recognise(samples: list):
    """"yes" for a finished nod, "no" for a finished shake, None for anything else so far."""
    if len(samples) < 2:
        return None
    times = [sample[0] for sample in samples]
    pitch, yaw = smooth_path(samples, 1), smooth_path(samples, 2)
    ended = {"yes": _gesture(times, pitch, yaw, NOD, 2), "no": _gesture(times, yaw, pitch, SHAKE, 3)}
    return min(((when, answer) for answer, when in ended.items() if when is not None), default=(None, None))[1]


def measure(samples: list) -> dict:
    """What was seen, in numbers a person can send us when their nod is missed."""
    times = [sample[0] for sample in samples]
    seen = {}
    for name, axis, least in (("up_down", 1, NOD), ("left_right", 2, SHAKE)):
        path = smooth_path(samples, axis) if samples else [0.0]
        seen[name] = {"degrees": round(degrees(max(path) - min(path)), 1),
                      "swings": [{"degrees": round(degrees(swing["size"]), 1),
                                  "seconds": round(swing["arrived"] - swing["left"], 2)}
                                 for swing in swings(times, path, least)] if samples else []}
    return seen
