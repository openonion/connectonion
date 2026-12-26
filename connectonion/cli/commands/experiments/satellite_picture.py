"""The part of a satellite picture around one place, read from a Cloud Optimized GeoTIFF without fetching all of it.

A scene is hundreds of megabytes. The format (an OGC standard) puts an index at the front and the picture in tiles, with
smaller copies of the whole behind it, so a place needs the index and a few tiles.
"""

import io
import math
import struct

from PIL import Image, UnidentifiedImageError

from .api import ExperimentError

KINDS = {1: "B", 2: "s", 3: "H", 4: "I", 12: "d"}  # TIFF field types: byte, text, 16 bit, 32 bit, double
WIDTH, HEIGHT, BITS, PACKING, SAMPLES, PREDICTOR = 256, 257, 258, 259, 277, 317
TILE_W, TILE_H, OFFSETS, SIZES, PIXEL_METRES, CORNER = 322, 323, 324, 325, 33550, 33922
MOST_PIXELS, MOST_BYTES = 1500, 60_000_000
ODD = "This picture is stored in a way that is not supported yet. Next: another picture from co satellite search"


def utm(lat: float, lon: float, zone: int, south: bool) -> tuple:
    """Metres east and north in a UTM zone, on the WGS 84 ellipsoid (Snyder, Map Projections, USGS 1395, 8-9 to 8-13)."""
    axis, e2 = 6378137.0, 0.00669437999014
    phi, away = math.radians(lat), math.radians(lon - (zone * 6 - 183))
    ep2 = e2 / (1 - e2)
    n = axis / math.sqrt(1 - e2 * math.sin(phi) ** 2)
    t, c, a = math.tan(phi) ** 2, ep2 * math.cos(phi) ** 2, math.cos(phi) * away
    m = axis * ((1 - e2 / 4 - 3 * e2**2 / 64 - 5 * e2**3 / 256) * phi - (3 * e2 / 8 + 3 * e2**2 / 32 + 45 * e2**3 / 1024)
                * math.sin(2 * phi) + (15 * e2**2 / 256 + 45 * e2**3 / 1024) * math.sin(4 * phi) - 35 * e2**3 / 3072 * math.sin(6 * phi))
    east = 0.9996 * n * (a + (1 - t + c) * a**3 / 6 + (5 - 18 * t + t**2 + 72 * c - 58 * ep2) * a**5 / 120)
    north = 0.9996 * (m + n * math.tan(phi) * (a**2 / 2 + (5 - t + 9 * c + 4 * c**2) * a**4 / 24
                                               + (61 - 58 * t + t**2 + 600 * c - 330 * ep2) * a**6 / 720))
    return east + 500_000, north + (10_000_000 if south else 0)


def _levels(read) -> list[dict]:
    """The index: one dict of tags for the full picture, then one for each smaller copy."""
    head = read(0, 262_144)

    def part(start: int, size: int) -> bytes:
        return head[start:start + size] if start + size <= len(head) else read(start, size)

    if head[:4] != b"II*\0":
        raise ExperimentError(ODD)
    levels, at = [], struct.unpack("<I", head[4:8])[0]
    while at:
        count = struct.unpack("<H", part(at, 2))[0]
        body, tags = part(at + 2, count * 12 + 4), {}
        for tag, kind, many, value in struct.iter_unpack("<HHI4s", body[:-4]):
            if kind in KINDS:
                size = struct.calcsize(KINDS[kind]) * many
                raw = value[:size] if size <= 4 else part(struct.unpack("<I", value)[0], size)
                tags[tag] = struct.unpack(f"<{many}{KINDS[kind]}", raw)
        levels, at = [*levels, tags], struct.unpack("<I", body[-4:])[0]
    return levels


def _tile(level: dict, data: bytes) -> Image.Image:
    """One tile, unpacked by Pillow: the same bytes behind the header of a small picture that is one strip."""
    many, bits = level[SAMPLES][0], level[BITS][0]
    fields = [(256, 3, level[TILE_W][0]), (257, 3, level[TILE_H][0]), (259, 3, level[PACKING][0]),
              (262, 3, 2 if many == 3 else 1), (273, 4, 0), (277, 3, many), (278, 3, level[TILE_H][0]),
              (279, 4, len(data)), (317, 3, level.get(PREDICTOR, (1,))[0])]
    after = 8 + 2 + 12 * (len(fields) + 1) + 4
    entries = [(258, 3, many, struct.pack("<I", after) if many == 3 else struct.pack("<HH", bits, 0))]
    entries += [(tag, kind, 1, struct.pack("<I", after + 6 if tag == 273 else value)) for tag, kind, value in fields]
    index = b"".join(struct.pack("<HHI4s", *entry) for entry in sorted(entries))
    return Image.open(io.BytesIO(b"II*\0" + struct.pack("<IH", 8, len(entries)) + index + bytes(4) + struct.pack("<3H", *[bits] * 3) + data))


def cut(read, east: float, north: float, metres: float) -> tuple:
    """The square of that many metres around a point: (picture, metres for each pixel, whether an edge was cut off).

    read(start, size) returns bytes of the file.
    """
    try:
        levels = _levels(read)
        full = levels[0]
        if full[PACKING][0] not in (1, 5, 8, 32946):  # none, LZW, and the two numbers of Deflate
            raise ExperimentError(ODD)
        fine = full[PIXEL_METRES][0]
        copies = [one for one in levels if one[SAMPLES] == full[SAMPLES] and one[BITS] == full[BITS] and TILE_W in one]
        level = next((one for one in copies if metres / (fine * full[WIDTH][0] / one[WIDTH][0]) <= MOST_PIXELS), copies[-1])
        scale = fine * full[WIDTH][0] / level[WIDTH][0]
        across, down = (east - full[CORNER][3]) / scale, (full[CORNER][4] - north) / scale
        half = max(1, round(metres / scale / 2))
        return _paste(read, level, round(across) - half, round(down) - half, half * 2), scale
    except (struct.error, KeyError, IndexError, UnidentifiedImageError, OSError):
        raise ExperimentError(ODD)


def _paste(read, level: dict, left: int, top: int, side: int) -> Image.Image:
    wide, high, columns = level[TILE_W][0], level[TILE_H][0], math.ceil(level[WIDTH][0] / level[TILE_W][0])
    canvas = Image.new("RGB" if level[SAMPLES][0] == 3 else "I;16", (side, side))
    for row in range(max(0, top // high), min((level[HEIGHT][0] - 1) // high, (top + side - 1) // high) + 1):
        inside = range(max(0, left // wide), min(columns - 1, (left + side - 1) // wide) + 1)
        places = {column: (level[OFFSETS][row * columns + column], level[SIZES][row * columns + column]) for column in inside}
        places = {column: place for column, place in places.items() if place[1]}  # an empty tile has no bytes
        if not places:
            continue
        start = min(offset for offset, _ in places.values())  # tiles of one row lie next to each other: one request
        size = max(offset + size for offset, size in places.values()) - start
        if size > MOST_BYTES:
            raise ExperimentError(ODD)
        data = read(start, size)
        for column, (offset, length) in places.items():
            canvas.paste(_tile(level, data[offset - start:offset - start + length]), (column * wide - left, row * high - top))
    return canvas
