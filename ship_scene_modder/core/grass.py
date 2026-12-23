"""Painted grass: the painted ground and one plant of each kind, as the Artist Hub engine reads them.

No Blender here. The engine grows the plants itself, around the camera, so a scene can have any number of them;
``scatter`` places the same plants in the same spots for Blender's preview. Positions are in game units with +Y up.
The engine looks for the resource next to the scene's own files, as ``<scene folder>/<scene>_grass`` (a Blob),
little-endian:

    char[4] "GRAS", u32 version (7), u32 plant count, then for each plant:
      f32 sway (0..1), f32 root blend: how far up the plant the ground's colour fades out (0: not at all, 1: at the top)
      f32 density (plants per 100 x 100 units where the paint is full), f32 smallest, f32 largest, f32 variation
      f32 height variation (0: as the height is painted, 1: anything from the smallest to the largest)
      u32 seed
      u32 width, u32 height of its picture (0, 0: none), then its pixels: u8 RGBA, top row first
      u32 vertex count (three per triangle); each: f32 position[3], u8 colour[4] (RGB, sway weight), f32 uv[2]
      u32 far plant: the simpler shape drawn far away (0: none, 1: it has its own picture or none, 2: it shows the
        same picture). If there is one: f32 how far away that starts, f32 how many plants are left there (0..1),
        for 1 its picture as above, then its vertices as above
      u32 triangle count of the painted ground; each: u32 id (its random numbers come from it), then three corners:
        f32 position[3]
        u8 tint[3] (what the plant's colour is multiplied with: 64 = 1, 255 is about 4)
        u8 height (0: the smallest size, 255: the largest)
        u8 ground[3] (its RGB), u8 light (255: the ground is lit by the game, 0: its light is painted on)
        i8 normal[3] (the ground's, 127 = 1), u8 where (how thickly the plants grow)

Version 9 holds no ground of the game's, so it can be shared (``pack_shared_grass``): it says where on the player's own
copy of the ground each point is. After the plant count: u32 number of vertex files, then for each u32 length and its
path. In each plant, instead of the painted ground:
      u8 ground[3] (one colour for all of it), u8 unused
      u32 point count; each: u16 vertex file, u16 vertex[3] (the game's triangle it is on), f32 share[2] (how much of
        the second and the third corner), u32 light (1: the ground is lit by the game)
      u32 triangle count; each: u32 id, then three corners: u32 point, u8 tint[3], u8 height, u8 where, u8 unused[3]

A plant with a picture shows the picture times the tint, where the picture's alpha is at least half.
"""

import math
import random
import struct

import numpy as np

MAGIC = b"GRAS"
VERSION = 8
SHARED_VERSION = 9
TINT_ONE = 64
SOUNDS_MAGIC = b"GSND"
SOUNDS_VERSION = 2
SOUND_RATE = 32000  # the game's
LONGEST_SOUND = 60  # seconds
MAX_TRIANGLES = 400000  # of painted ground in one scene; the engine reads no more

CORNER = np.dtype([
    ("position", "<f4", 3), ("tint", "u1", 3), ("height", "u1"), ("ground", "u1", 3), ("light", "u1"),
    ("normal", "i1", 3), ("where", "u1"),
])
TRIANGLE = np.dtype([("id", "<u4"), ("corners", CORNER, 3)])
# The same in a shared grass file, on the game's ground instead of with its own.
POINT = np.dtype([("file", "<u2"), ("vertices", "<u2", 3), ("share", "<f4", 2), ("light", "<u4")])
SHARED_CORNER = np.dtype([("point", "<u4"), ("tint", "u1", 3), ("height", "u1"), ("where", "u1"), ("unused", "u1", 3)])
SHARED_TRIANGLE = np.dtype([("id", "<u4"), ("corners", SHARED_CORNER, 3)])
OFF_GROUND = 0.05  # game units a painted point may be from the game's ground and still count as on it


def resource_path(scene: str, resource_folder: str = "scenes/nonmq") -> str:
    return f"{resource_folder}/{scene}/{scene}_grass"


def _bytes(values):
    return np.clip(np.rint(values), 0, 255).astype(np.uint8)


def paint_field(corners, where, tint=1.0, height=0.5, ground=0.0, lit=True, normal=(0.0, 1.0, 0.0), steepest=45.0):
    """The painted ground as ``TRIANGLE`` records, without the triangles nothing grows on.

    Arrays with one row per triangle and one column per corner: ``corners`` positions, ``where`` and ``height``
    0..1 (height 0: the smallest size, 1: the largest), ``tint`` factors, ``ground`` RGB 0..1, ``lit`` and ``normal``."""
    corners = np.asarray(corners, dtype=np.float32)
    field = np.zeros(len(corners), dtype=TRIANGLE)
    field["id"] = np.arange(len(corners))
    put = field["corners"]
    put["position"] = corners
    put["where"] = _bytes(np.asarray(where) * 255.0)
    put["tint"] = _bytes(np.asarray(tint) * TINT_ONE)
    put["height"] = _bytes(np.asarray(height) * 255.0)
    put["ground"] = _bytes(np.asarray(ground) * 255.0)
    put["light"] = np.where(lit, 255, 0)
    put["normal"] = np.clip(np.rint(np.asarray(normal) * 127.0), -127, 127)
    across = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    doubled = np.linalg.norm(across, axis=1)
    flat = across[:, 1] >= math.cos(math.radians(steepest)) * doubled
    return field[(put["where"].max(axis=1) > 0) & (doubled > 1e-3) & flat]


def game_normals(points, triangles, normals, otherwise, reach=10.0):
    """The way the game's ground faces at each of ``points``: what it is lit by, which isn't always its shape.

    ``triangles`` (corners) and their corner ``normals`` are the game's. Where none of them is within ``reach``
    above or below a point, it keeps ``otherwise``."""
    points, triangles = np.asarray(points, dtype=np.float64), np.asarray(triangles, dtype=np.float64)
    result, nearest = np.array(otherwise, dtype=np.float64), np.full(len(points), float(reach))
    order = np.argsort(points[:, 0])
    across = points[order, 0]
    for corners, facing in zip(triangles, np.asarray(normals, dtype=np.float64)):
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = corners
        area = (bx - ax) * (cz - az) - (bz - az) * (cx - ax)
        if abs(area) < 1e-6:
            continue  # a wall
        first, last = np.searchsorted(across, (min(ax, bx, cx) - 0.1, max(ax, bx, cx) + 0.1))
        here = order[first:last]
        x, z = points[here, 0] - ax, points[here, 2] - az
        second = (x * (cz - az) - z * (cx - ax)) / area
        third = ((bx - ax) * z - (bz - az) * x) / area
        away = np.abs(ay + (by - ay) * second + (cy - ay) * third - points[here, 1])
        found = (second >= -1e-3) & (third >= -1e-3) & (second + third <= 1.001) & (away < nearest[here])
        here, second, third = here[found], second[found, None], third[found, None]
        blended = facing[0] * (1.0 - second - third) + facing[1] * second + facing[2] * third
        length = np.linalg.norm(blended, axis=1)
        good = length > 0.1
        result[here[good]] = blended[good] / length[good, None]
        nearest[here[good]] = away[found][good]
    return result


def _mix(value):
    value = value ^ (value >> np.uint32(16))
    value = value * np.uint32(0x7FEB352D)
    value = value ^ (value >> np.uint32(15))
    value = value * np.uint32(0x846CA68B)
    return value ^ (value >> np.uint32(16))


def _chances(seed, ids, index, count):
    """``count`` random numbers 0..1 for each plant; the engine's Grass.cpp makes the same ones."""
    step = np.uint32(0x9E3779B9)
    plant = _mix(_mix(np.uint32(seed * 0x9E3779B1 & 0xFFFFFFFF) + ids + np.uint32(1)) + index * step)
    return [_mix(plant + np.uint32((k + 1) * 0x9E3779B9 & 0xFFFFFFFF)) / 4294967296.0 for k in range(count)]


def scatter(field, density, size=(0.8, 1.2), seed=0, variation=0.15, height_variation=0.15):
    """Where the engine grows its plants on a ``paint_field``: a dict of arrays with a row for each plant.

    ``position``, ``turn`` (radians about +Y), ``size``, ``tint`` (factors), ``ground`` (RGB 0..1) and ``rank`` (0..1
    at random). The same input always gives the same plants, and painting one triangle doesn't move the plants
    on the others."""
    with np.errstate(over="ignore"):
        position = field["corners"]["position"].astype(np.float64)
        a, u, v = position[:, 0], position[:, 1] - position[:, 0], position[:, 2] - position[:, 0]
        expected = np.linalg.norm(np.cross(u, v), axis=1) * 0.5 / 10000.0 * density
        extra, = _chances(seed, field["id"], np.zeros(len(field), dtype=np.uint32), 1)
        counts = np.floor(expected).astype(np.int64)
        counts += extra < expected - counts
        row = np.repeat(np.arange(len(field)), counts)
        index = np.arange(len(row)) - np.repeat(np.cumsum(counts) - counts, counts)
        s, t, keep, turn, grow, light, warm, rank = _chances(
            seed, field["id"][row], index.astype(np.uint32) + np.uint32(1), 8
        )
    over = s + t > 1.0
    s, t = np.where(over, 1.0 - s, s), np.where(over, 1.0 - t, t)

    def here(name):
        values = field["corners"][name][row].astype(np.float64)
        parts = (1.0 - s - t, s, t)
        if values.ndim == 3:
            parts = [part[:, None] for part in parts]
        return sum(part * values[:, k] for k, part in enumerate(parts))

    weight = here("where") / 255.0
    level = 1.0 + (light * 2.0 - 1.0) * variation
    shift = (warm * 2.0 - 1.0) * variation * 0.5
    # From the smallest where the height is painted 0 to the largest at 1, with a bit of chance, and never outside them.
    # Thinly painted edges grow smaller plants, so a patch doesn't end in a wall.
    tall = here("height") / 255.0
    grown = (tall + (grow - tall) * height_variation) * (0.6 + 0.4 * weight)
    result = {
        "position": a[row] + u[row] * s[:, None] + v[row] * t[:, None],
        "turn": turn * math.tau,
        "size": size[0] + (size[1] - size[0]) * grown,
        "tint": here("tint") / TINT_ONE * np.stack([level * (1.0 + shift), level, level * (1.0 - shift)], axis=1),
        "ground": here("ground") / 255.0,
        "rank": rank,
    }
    return {name: values[keep < weight] for name, values in result.items()}


def _pack_picture(texture):
    width, height, pixels = texture or (0, 0, b"")
    if len(pixels) != width * height * 4:
        raise ValueError("The plant's picture is incomplete")
    return struct.pack("<2I", width, height) + pixels


def _pack_vertices(vertices):
    if not vertices or len(vertices) % 3:
        raise ValueError("A plant needs at least one triangle")
    return struct.pack("<I", len(vertices)) + b"".join(
        struct.pack("<3f4B2f", *position, *color, *uv) for position, color, uv in vertices
    )


def pack_grass(plants) -> bytes:
    """``plants``: dicts with ``vertices`` [(position, rgba bytes, uv)], ``field`` (``paint_field``), ``density``,
    ``size``, ``seed``, ``variation``, ``height_variation``, ``sway``, ``root_blend``, ``texture``
    (width, height, RGBA bytes) or None, and ``far``: None, or a dict with ``vertices``, ``texture`` ("same": the
    plant's own) and ``distance``."""
    data = bytearray(MAGIC + struct.pack("<II", VERSION, len(plants)))
    for plant in plants:
        data += _pack_plant(plant) + struct.pack("<I", len(plant["field"])) + plant["field"].tobytes()
    return bytes(data)


def _pack_plant(plant) -> bytes:
    """Everything about a plant except the ground it grows on."""
    far = plant.get("far")
    data = struct.pack(
        "<7fI", plant.get("sway", 1.0), plant.get("root_blend", 0.0), plant["density"], *plant["size"],
        plant.get("variation", 0.0), plant.get("height_variation", 0.15), plant.get("seed", 0),
    )
    data += _pack_picture(plant.get("texture")) + _pack_vertices(plant["vertices"])
    if far is None:
        return data + struct.pack("<I", 0)
    same = far["texture"] == "same"
    data += struct.pack("<Iff", 2 if same else 1, far["distance"], far.get("density", 1.0))
    return data + (b"" if same else _pack_picture(far["texture"])) + _pack_vertices(far["vertices"])


def ground_points(positions, scene):
    """``POINT`` records: where each of ``positions`` is on the ground of the game's ``scene`` (``parse_scene``)."""
    positions = np.asarray(positions, dtype=np.float64)
    points, nearest = np.zeros(len(positions), dtype=POINT), np.full(len(positions), OFF_GROUND)
    found = np.zeros(len(positions), dtype=bool)
    starts = np.array([start for _path, start, _count in scene["vertex_files"]])
    places = np.array([vertex[:3] for vertex in scene["vertices"]], dtype=np.float64)
    order = np.argsort(positions[:, 0])
    across = positions[order, 0]
    for *corners, material in (face[:4] for face in scene["faces"]):
        files = np.searchsorted(starts, corners, side="right") - 1
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = places[corners]
        area = (bx - ax) * (cz - az) - (bz - az) * (cx - ax)
        if len(set(files)) > 1 or abs(area) < 1e-6:
            continue  # its corners come from different files, or it's a wall
        first, last = np.searchsorted(across, (min(ax, bx, cx) - 0.1, max(ax, bx, cx) + 0.1))
        here = order[first:last]
        x, z = positions[here, 0] - ax, positions[here, 2] - az
        second = (x * (cz - az) - z * (cx - ax)) / area
        third = ((bx - ax) * z - (bz - az) * x) / area
        away = np.abs(ay + (by - ay) * second + (cy - ay) * third - positions[here, 1])
        good = (second >= -1e-3) & (third >= -1e-3) & (second + third <= 1.001) & (away < nearest[here])
        here = here[good]
        points["file"][here] = files[0]
        points["vertices"][here] = np.array(corners) - starts[files[0]]
        points["share"][here] = np.stack((second[good], third[good]), axis=1)
        points["light"][here] = not scene["materials"][material]["uses_vertex_colors"]
        nearest[here], found[here] = away[good], True
    if not found.all():
        raise ValueError(
            f"{np.count_nonzero(~found):,} painted points aren't on the game's own ground, so this grass can't be shared "
            "without it. Paint on ground you haven't moved or added."
        )
    return points


def pack_shared_grass(plants, scene) -> bytes:
    """``pack_grass`` without any of the game's ground: the game lays the paint on the player's own copy of it."""
    paths = [path.encode("utf-8") for path, _start, _count in scene["vertex_files"]]
    data = bytearray(MAGIC + struct.pack("<III", SHARED_VERSION, len(plants), len(paths)))
    for path in paths:
        data += struct.pack("<I", len(path)) + path
    for plant in plants:
        corners = plant["field"]["corners"]
        positions, which = np.unique(corners["position"].reshape(-1, 3), axis=0, return_inverse=True)
        points = ground_points(positions, scene)
        shared = np.zeros(len(corners), dtype=SHARED_TRIANGLE)
        shared["id"] = plant["field"]["id"]
        shared["corners"]["point"] = which.reshape(-1, 3)
        for name in ("tint", "height", "where"):
            shared["corners"][name] = corners[name]
        ground = _bytes(corners["ground"].reshape(-1, 3).mean(axis=0)) if len(corners) else np.zeros(3, np.uint8)
        data += _pack_plant(plant) + ground.tobytes() + bytes(1)
        data += struct.pack("<I", len(points)) + points.tobytes()
        data += struct.pack("<I", len(shared)) + shared.tobytes()
    return bytes(data)


def sounds_path(scene: str, resource_folder: str = "scenes/nonmq") -> str:
    return resource_path(scene, resource_folder) + "_sounds"


def ready_sound(samples):
    """A sound as the game plays it: 16 bit at ``SOUND_RATE``, without the silence before it starts."""
    samples = np.clip(np.asarray(samples, dtype=np.float64), -1.0, 1.0)
    heard = np.flatnonzero(np.abs(samples) > 0.01)
    if not len(heard):
        raise ValueError("is silent")
    samples = samples[max(int(heard[0]) - SOUND_RATE // 500, 0):]
    if len(samples) > LONGEST_SOUND * SOUND_RATE:
        raise ValueError(f"is longer than {LONGEST_SOUND} seconds")
    return np.round(samples * 32767.0).astype("<i2")


def pack_sounds(plants) -> bytes:
    """``plants``: for each plant of ``pack_grass``, in the same order, its two lists of sounds (``ready_sound``):
    brushing against Link, and rustling in the wind.

    "GSND", version, number of plants; for each list its number of sounds; for each its length and its samples."""
    data = bytearray(SOUNDS_MAGIC + struct.pack("<II", SOUNDS_VERSION, len(plants)))
    for lists in plants:
        brushes, rustles = lists
        for sounds in (brushes, rustles):
            data += struct.pack("<I", len(sounds))
            for samples in sounds:
                data += struct.pack("<I", len(samples)) + samples.astype("<i2").tobytes()
    return bytes(data)


def default_tuft(blades=7, height=24.0, seed=3):
    """A simple tuft of pointed blades: ``[(position, rgba 0..1)]``, three per triangle, +Y up."""
    chance = random.Random(seed)
    root, middle, tip = (0.10, 0.22, 0.05), (0.24, 0.44, 0.10), (0.55, 0.70, 0.24)
    vertices = []
    for index in range(blades):
        around = (index + chance.random() * 0.6) / blades * math.tau
        out = (math.cos(around), math.sin(around))
        side = (-out[1], out[0])
        tall = height * (0.65 + 0.35 * chance.random())
        start, lean, width = 2.5 * chance.random(), tall * (0.2 + 0.3 * chance.random()), 1.5

        def point(forward, up, across):
            return (out[0] * forward + side[0] * across, up, out[1] * forward + side[1] * across)

        low = point(start, 0.0, -width), point(start, 0.0, width)
        half = start + lean * 0.35
        mid = point(half, tall * 0.55, -width * 0.75), point(half, tall * 0.55, width * 0.75)
        end = point(start + lean, tall, 0.0)
        for corner, color, sway in (
            (low[0], root, 0.0), (low[1], root, 0.0), (mid[1], middle, 0.45),
            (low[0], root, 0.0), (mid[1], middle, 0.45), (mid[0], middle, 0.45),
            (mid[0], middle, 0.45), (mid[1], middle, 0.45), (end, tip, 1.0),
        ):
            vertices.append((corner, color + (sway,)))
    return vertices


__all__ = ["MAX_TRIANGLES", "default_tuft", "pack_grass", "pack_shared_grass", "paint_field", "resource_path", "scatter"]
