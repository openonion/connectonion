"""The geometry behind co room (#4405): seen from above, in metres. A point is (x, z); z grows down the page.

`answer` tries an item at every spot where it touches something, 5 cm too big and then 5 cm too small, because a scan is
a few centimetres off.
"""

import math
from html import escape

STEP = 0.05      # the floor is walked in cells of 5 cm
WALK = 0.325     # half of the 70 cm to walk, less half a cell
SLACK = 0.05     # how far a scan may be off
GRADES = ["unknown", "fits", "measure by hand", "only in the way", "does not fit"]
TOUCH = 0.01     # overlaps smaller than this are noise
SHELL = 0.17     # RoomPlan draws USDZ walls and floors 16 cm thick, outwards


def area(points: list) -> float:
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in _edges(points))) / 2


def _edges(points: list) -> list:
    return list(zip(points, points[1:] + points[:1]))


def outline(points: list, triangles: list) -> list:
    """The border of a floor mesh: the edges on its top face that belong to one triangle only, in order."""
    count, after = {}, {}
    for a, b, c in zip(triangles[::3], triangles[1::3], triangles[2::3]):
        if max(abs(points[i][2]) for i in (a, b, c)) < 1e-6:
            for edge in ((a, b), (b, c), (c, a)):
                count[frozenset(edge)] = count.get(frozenset(edge), 0) + 1
    for a, b in (edge for edge, times in count.items() if times == 1):
        after.setdefault(a, []).append(b)
        after.setdefault(b, []).append(a)
    border = [min(after)] if after else []
    while border:
        onward = [i for i in after[border[-1]] if i not in border]
        if not onward:
            break
        border.append(onward[0])
    return [points[i][:2] for i in border]


def shrink(points: list, by: float) -> list:
    """Move every side of the floor inwards: a USDZ floor reaches under the walls, by as much as it is thick."""
    points = [p for before, p, after in zip(points[-1:] + points, points, points[1:] + points[:1])
              if abs((p[0] - before[0]) * (after[1] - p[1]) - (p[1] - before[1]) * (after[0] - p[0])) > 1e-4]
    turn = 1 if sum(a[0] * b[1] - b[0] * a[1] for a, b in _edges(points)) > 0 else -1
    sides = []
    for (ax, ay), (bx, by_) in _edges(points):
        length = math.dist((ax, ay), (bx, by_))
        nx, ny = -(by_ - ay) / length * turn, (bx - ax) / length * turn
        sides.append((nx, ny, nx * ax + ny * ay + by))
    corners = []
    for (a, b, c), (d, e, f) in zip(sides[-1:] + sides, sides):
        cross = a * e - b * d
        corners.append(((c * e - b * f) / cross, (a * f - c * d) / cross))
    return corners


def trim_walls(walls: list, border: list) -> None:
    """Cut off the piece that a USDZ wall reaches past the corner of the room."""
    for wall in walls:
        for one, other in ((0, 1), (1, 0)):
            end, far = wall["ends"][one], wall["ends"][other]
            whole = math.dist(end, far)
            for corner in border:
                if math.dist(corner, end) < SHELL < whole and abs(math.dist(corner, end) + math.dist(corner, far) - whole) < 0.005:
                    wall["ends"][one] = corner
        wall["width"] = math.dist(*wall["ends"])


def gaps(walls: list, border: list) -> list:
    """Sides of the floor, from half a metre up, where the scan has no wall: a way through, or a corner nobody scanned."""
    found = []
    for a, b in _edges(border):
        length, start, last = math.dist(a, b), None, a
        for step in range(int(length / STEP) + 2):
            along = min(step * STEP, length)
            point = (a[0] + (b[0] - a[0]) * along / length, a[1] + (b[1] - a[1]) * along / length)
            open_here = along < length and not any(
                math.dist(point, p) + math.dist(point, q) < math.dist(p, q) + 0.02 for p, q in (w["ends"] for w in walls))
            if open_here and start is None:
                start = last
            elif not open_here and start is not None:
                if math.dist(start, point) >= 0.5:
                    found.append({"kind": "gap", "ends": [start, point], "width": math.dist(start, point)})
                start = None
            last = point
    return found


def _inside(point, corners: list) -> bool:
    x, y = point
    hits = [(b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0] > x for a, b in _edges(corners) if (a[1] > y) != (b[1] > y)]
    return sum(hits) % 2 == 1


def _apart(a: list, b: list) -> bool:
    """Whether two convex shapes, or a shape and a line, overlap by no more than TOUCH."""
    for shape in (a, b):
        for p, q in _edges(shape):
            nx, ny = q[1] - p[1], p[0] - q[0]
            length = math.hypot(nx, ny)
            if length > 1e-9:
                mine, theirs = ([(nx * x + ny * y) / length for x, y in one] for one in (a, b))
                if max(mine) <= min(theirs) + TOUCH or max(theirs) <= min(mine) + TOUCH:
                    return True
    return False


def _cells_near(corners: list, reach: float) -> set:
    """The floor cells closer than reach to a convex shape or a line, or inside it."""
    found = set()
    for (ax, ay), (bx, by) in _edges(corners):
        long2 = (bx - ax) ** 2 + (by - ay) ** 2 or 1
        for i in range(int((min(ax, bx) - reach) // STEP), int((max(ax, bx) + reach) // STEP) + 2):
            for j in range(int((min(ay, by) - reach) // STEP), int((max(ay, by) + reach) // STEP) + 2):
                x, y = i * STEP - ax, j * STEP - ay
                t = min(1, max(0, (x * (bx - ax) + y * (by - ay)) / long2))
                if math.hypot(x - t * (bx - ax), y - t * (by - ay)) < reach:
                    found.add((i, j))
    return found | _cells_in(corners)


def _cells_in(corners: list) -> set:
    xs, ys = zip(*corners)
    return {(i, j) for i in range(int(min(xs) // STEP), int(max(xs) // STEP) + 2)
            for j in range(int(min(ys) // STEP), int(max(ys) // STEP) + 2) if _inside((i * STEP, j * STEP), corners)}


def _pieces(cells: set) -> list:
    """The connected parts of a set of cells, the largest first."""
    left, parts = set(cells), []
    while left:
        part = {left.pop()}
        queue = list(part)
        while queue:
            i, j = queue.pop()
            beside = {(i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)} & left
            left -= beside
            part |= beside
            queue += beside
        parts.append(part)
    return sorted(parts, key=len, reverse=True)


def _door_zones(room: dict) -> list:
    """The floor that must stay free on both sides of a door, as deep as its leaf: a scan does not say which way it
    opens. Wider than 120 cm counts as two leaves. Openings and gaps have no leaf and keep 70 cm to walk."""
    zones = []
    for way in room["doors"] + room["openings"] + room["gaps"]:
        (ax, ay), (bx, by) = way["ends"]
        deep = 0.7 if way["kind"] != "door" else way["width"] if way["width"] <= 1.2 else way["width"] / 2
        dx, dy = -(by - ay) / way["width"] * deep, (bx - ax) / way["width"] * deep
        zones.append([(ax + dx, ay + dy), (bx + dx, by + dy), (bx - dx, by - dy), (ax - dx, ay - dy)])
    return zones


def _turned(points: list, angle: float) -> list:
    c, s = math.cos(angle), math.sin(angle)
    return [(x * c - y * s, x * s + y * c) for x, y in points]


def _spots(room: dict, width: float, depth: float, taken: list):
    """Every place where the item stands free and touches something on two sides, for each direction the walls have."""
    lines = _edges(room["outline"]) + [wall["ends"] for wall in room["walls"]]
    angles = []
    for a, b in sorted(lines, key=lambda line: -math.dist(*line)):
        angle = math.atan2(b[1] - a[1], b[0] - a[0]) % (math.pi / 2)
        if math.dist(a, b) > 0.5 and all(0.05 < abs(angle - other) < math.pi / 2 - 0.05 for other in angles):
            angles.append(angle)
    for angle in angles:
        shapes = [_turned(shape, -angle) for shape in [*lines, *taken]]
        border = _turned(room["outline"], -angle)
        boxes = [(*map(min, zip(*shape)), *map(max, zip(*shape)), shape) for shape in shapes]
        for w, d in {(width, depth), (depth, width)}:
            xs, ys = ({round(edge, 2) for shape in shapes for p in shape for edge in (p[axis], p[axis] - side)}
                      for axis, side in ((0, w), (1, d)))
            for x in sorted(xs):
                for y in sorted(ys):
                    if _inside((x + w / 2, y + d / 2), border) and _free(x, y, w, d, boxes):
                        yield _turned([(x, y), (x + w, y), (x + w, y + d), (x, y + d)], angle)


def _free(x: float, y: float, w: float, d: float, boxes: list) -> bool:
    """Whether a spot overlaps none of the shapes. The shape in the way goes to the front: the next spot is close by."""
    for index, (left, top, right, bottom, shape) in enumerate(boxes):
        if x + w > left + TOUCH and x < right - TOUCH and y + d > top + TOUCH and y < bottom - TOUCH \
                and not _apart([(x, y), (x + w, y), (x + w, y + d), (x, y + d)], shape):
            boxes.insert(0, boxes.pop(index))
            return False
    return True


def _backs(room: dict, rect: list) -> list:
    """For each side of the item: (long side or not, how much of it has a wall behind it, the number of that wall)."""
    found, longest = [], max(math.dist(*rect[:2]), math.dist(*rect[1:3]))
    for p, q in _edges(rect):
        side, behind = math.dist(p, q), {0: 0}
        for number, wall in enumerate(room["walls"], 1):
            (ax, ay), (bx, by) = wall["ends"]
            ux, uy = (bx - ax) / wall["width"], (by - ay) / wall["width"]
            if max(abs((y - ay) * ux - (x - ax) * uy) for x, y in (p, q)) < 0.05:
                start, end = sorted((x - ax) * ux + (y - ay) * uy for x, y in (p, q))
                behind[number] = max(0, min(end, wall["width"]) - max(start, 0))
        found.append((side > longest - 0.01, min(1, round(sum(behind.values()) / side, 1)), max(behind, key=behind.get)))
    return found


def _rank(backs: list) -> tuple:
    """Sorts spots: first the ones with a long side against a wall, then with a short side in a corner."""
    return tuple(-max((share for long, share, _ in backs if long is which), default=0) for which in (True, False))


def _walkable(room: dict) -> set:
    free = _cells_in(room["outline"])
    for shape in [wall["ends"] for wall in room["walls"]] + _edges(room["outline"]):
        free -= _cells_near(shape, WALK)
    for thing in room["objects"]:
        free -= _cells_near(thing["corners"], WALK)
    return free


def _leaves_a_way(rect: list, before: list, must_reach: list) -> bool:
    """Whether one can still walk up to the item and to a quarter of the free floor at each door and piece of furniture."""
    near, after = _cells_near(rect, WALK), set()
    for part in before:
        after |= _pieces(part - near)[0] if part - near else set()
    return any(part & near for part in before) and all(4 * len(after & cells) >= len(cells) for cells in must_reach)


def _stand(room: dict, width: float, depth: float) -> tuple:
    """(can it stand, its corners on the plan, what is wrong with that)."""
    things, zones, walkable = [thing["corners"] for thing in room["objects"]], _door_zones(room), _walkable(room)
    before, must_reach = _pieces(walkable), [walkable & _cells_in(zone) for zone in zones]
    must_reach += [walkable & _cells_near(thing, WALK + 2 * STEP) for thing in things]

    def spots(more, taken):
        return sorted(_spots(room, width + more, depth + more, taken), key=lambda rect: _rank(_backs(room, rect)))

    for says, more in (("fits", SLACK), ("measure by hand", -SLACK)):
        for rect in spots(more, things + zones):
            if _leaves_a_way(rect, before, must_reach):
                return says, rect, None
    for taken, why in ((things + zones, "Wherever it can stand, less than about 70 cm is left to walk to a door or to a "
                        "piece of furniture."), (things, "It can only stand where a door opens or people walk in.")):
        found = spots(0, taken)
        if found:
            return "only in the way", found[0], why
    return "does not fit", None, "No free piece of floor is large enough."


def _way_in(room: dict, sides: list) -> dict:
    """Whether the item, turned on its best side, goes through the widest door or opening."""
    ways = room["doors"] + room["openings"]
    if not ways:
        return {"answer": "unknown", "why": "The scan shows no door."}
    door = max(ways, key=lambda way: way["width"])
    small, middle = sorted(sides)[:2] if len(sides) == 3 else (min(sides), 0)
    spare = min(door["width"] - small, door["height"] - middle)
    number = (room[door["kind"] + "s"]).index(door) + 1
    way = {"answer": "fits" if spare >= SLACK else "measure by hand" if spare > -SLACK else "does not fit",
           "through": f"{door['kind']} {number}", "door_width_cm": round(door["width"] * 100),
           "item_smallest_side_cm": round(small * 100)}
    if len(sides) == 2:
        way["why"] = "Without a height, only the item standing upright was checked."
    return way


def _place(room: dict, rect: list) -> str:
    """Where the item stands, in words that a person facing the wall can follow."""
    long, share, number = max(_backs(room, rect), key=lambda back: (back[1] > 0, back[0], back[1]))
    if not share:
        return "Free in the room, not against a wall. The plan of --out shows where."
    a, b = room["walls"][number - 1]["ends"]
    middle = [sum(p[axis] for p in rect) / 4 for axis in (0, 1)]
    if (b[0] - a[0]) * (middle[1] - a[1]) - (b[1] - a[1]) * (middle[0] - a[0]) < 0:
        a, b = b, a  # now the room is on the right hand from a to b, so a is on the left of who faces the wall
    length = math.dist(a, b)
    left = min(((x - a[0]) * (b[0] - a[0]) + (y - a[1]) * (b[1] - a[1])) / length for x, y in rect)
    return (f"{'Long' if long else 'Short'} side against wall {number}, starting {max(0, round(left * 100))} cm from the "
            "left end of that wall as you face it.")


def answer(room: dict, width: float, depth: float, height: float = None) -> tuple:
    """(the answer in words and numbers, the item's corners on the plan or None)."""
    ground = room["ground"]
    room = {**room, "objects": [thing for thing in room["objects"] if thing.get("corners")
                                and (height is None or thing["bottom"] - ground < height)]}
    says, rect, why = _stand(room, width, depth)
    stands = {"answer": says, **({"place": _place(room, rect)} if rect else {}), **({"why": why} if why else {})}
    way_in = _way_in(room, [side for side in (width, depth, height) if side])
    worst = max(says, way_in["answer"], key=GRADES.index)
    note = ("A scan is a few cm off: under 5 cm to spare is \"measure by hand\". Stairs, lifts, the hall and the turn "
            "behind the door are not in the scan.")
    if room["from_usdz"]:
        note += " A USDZ floor can miss a niche; ask again with the JSON export if the app has one."
    return {"answer": worst, "stands": stands, "gets_in": way_in, "note": note}, rect


def svg(room: dict, rect: list = None, label: str = "item") -> str:
    """A floor plan at 1 cm to a unit: walls black, doors orange, openings grey, gaps red dashes, windows blue, item green."""
    walls = room["walls"]
    xs, ys = zip(*room["outline"], *(end for wall in walls for end in wall["ends"]))
    left, top, wide, high = min(xs) - 0.6, min(ys) - 0.6, max(xs) - min(xs) + 1.2, max(ys) - min(ys) + 1.2

    def path(points, style, closed=True):
        d = " L".join(f"{(x - left) * 100:.0f} {(y - top) * 100:.0f}" for x, y in points)
        return f'<path d="M{d}{" Z" if closed else ""}" {style}/>'

    def text(points, words, size=12, color="#333"):
        x, y = (sum(p[axis] for p in points) / len(points) for axis in (0, 1))
        return (f'<text x="{(x - left) * 100:.0f}" y="{(y - top) * 100:.0f}" font-size="{size}" fill="{color}" '
                f'text-anchor="middle" dominant-baseline="middle">{escape(words)}</text>')

    shapes = [path(room["outline"], 'fill="#faf8f3"')]
    for thing in room["objects"]:
        if thing.get("corners"):
            shapes += [path(thing["corners"], 'fill="#e4e0d6" stroke="#a49c8a"'), text(thing["corners"], thing["name"])]
    if rect:
        shapes += [path(rect, 'fill="#bfe5c6" stroke="#1f7a37" stroke-width="3"'), text(rect, label, 16, "#1f7a37")]
    for kind, style in (("walls", 'stroke="#222" stroke-width="8"'), ("windows", 'stroke="#4a90d9" stroke-width="8"'),
                        ("openings", 'stroke="#bbb" stroke-width="8"'),
                        ("gaps", 'stroke="#c33" stroke-width="2" stroke-dasharray="8 6"'),
                        ("doors", 'stroke="#e08a2e" stroke-width="8"')):
        shapes += [path(part["ends"], style, closed=False) for part in room[kind]]
    for number, wall in enumerate(walls, 1):
        (ax, ay), (bx, by) = wall["ends"]
        nx, ny = (by - ay) / wall["width"] * 0.25, (ax - bx) / wall["width"] * 0.25
        out = -1 if _inside(((ax + bx) / 2 + nx, (ay + by) / 2 + ny), room["outline"]) else 1
        shapes.append(text([(ax + nx * out, ay + ny * out), (bx + nx * out, by + ny * out)],
                           f"{number}: {wall['width'] * 100:.0f}", 13, "#000"))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {wide * 100:.0f} {high * 100:.0f}" '
            f'font-family="sans-serif">\n<rect width="100%" height="100%" fill="#fff"/>\n' + "\n".join(shapes) + "\n</svg>\n")
