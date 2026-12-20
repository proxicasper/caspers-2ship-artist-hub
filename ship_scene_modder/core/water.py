"""Where the water is, drawn in Blender, as the Artist Hub engine reads it.

No Blender here. Better Water draws its water on this shape instead of guessing it from the game's own water
triangles, and hides the game's water outside it. Positions are in game units with +Y up. The engine looks for the
resource next to the scene's own files, as ``<scene folder>/<scene>_water`` (a Blob), little-endian:

    char[4] "WATR", u32 version (1), u32 corner count (three per triangle), then for each corner:
      f32 position[3]
      u8 waves: how far up the sand the waves may run from here (0: a calm edge, such as a pool's rim; 255: all
        the way). Only the sea has waves.
      u8[3] unused (0)
"""

import struct

import numpy as np

MAGIC = b"WATR"
VERSION = 1
CORNER = np.dtype([("position", "<f4", 3), ("waves", "u1"), ("unused", "u1", 3)])

# As the engine finds the game's water (Interpreter::IsWater): level triangles of the scenery, just at a water
# area's height. See-through water can be drawn a little above it.
LEVEL = 1.0
BELOW = 2.5
ABOVE = 15.0
AROUND = 50.0
FLOOR_LEVEL = 0x7F00 / 0x7FFF  # a collision floor's normal at least this far up is level
FLOOR_NEAR = 5.0


def resource_path(scene: str, resource_folder: str = "scenes/nonmq") -> str:
    return f"{resource_folder}/{scene}/{scene}_water"


def water_areas(header):
    """The collision header's water boxes as (left, right, back, front, surface) in game units."""
    return [
        (box.x1, box.x1 + box.x2, box.z1, box.z1 + box.y2, box.y1)
        for box in header.water_boxes
    ]


def level_floors(header, areas):
    """Level collision floors near a water area's height, as (N, 3, 2) x and z corners. Water has no floor to
    stand on, so level ground found there is sand or stone, not water."""
    floors = []
    for poly in header.polygons:
        if poly.ny / 0x7FFF < FLOOR_LEVEL:
            continue
        corners = [header.vertices[i] for i in poly.vertex_indices()]
        if any(abs(corners[0].y - area[4]) < FLOOR_NEAR for area in areas):
            floors.append([(corner.x, corner.z) for corner in corners])
    return np.asarray(floors, dtype=np.float64).reshape(-1, 3, 2)


def _inside(points, triangles):
    """For each point (P, 2), whether it lies in any of the triangles (T, 3, 2)."""
    if not len(triangles) or not len(points):
        return np.zeros(len(points), dtype=bool)
    found = np.zeros(len(points), dtype=bool)
    for start in range(0, len(triangles), 512):
        part = triangles[start:start + 512]
        a, b, c = part[:, 0][None], part[:, 1][None], part[:, 2][None]
        p = points[:, None]

        def side(u, v):
            return (v[..., 0] - u[..., 0]) * (p[..., 1] - u[..., 1]) - (v[..., 1] - u[..., 1]) * (p[..., 0] - u[..., 0])

        s1, s2, s3 = side(a, b), side(b, c), side(c, a)
        found |= (((s1 >= 0) & (s2 >= 0) & (s3 >= 0)) | ((s1 <= 0) & (s2 <= 0) & (s3 <= 0))).any(axis=1)
    return found


def find_water(triangles, areas, floors=None):
    """Which of the scene's triangles (N, 3, 3, game units) are its water, as the engine finds it.

    Returns the indices of those triangles and, for each, the height of the water area it belongs to."""
    triangles = np.asarray(triangles, dtype=np.float64).reshape(-1, 3, 3)
    if not len(triangles) or not areas:
        return np.zeros(0, dtype=np.int64), np.zeros(0)
    heights = triangles[:, :, 1]
    level = (np.abs(heights[:, 1] - heights[:, 0]) <= LEVEL) & (np.abs(heights[:, 2] - heights[:, 0]) <= LEVEL)
    middle = triangles.mean(axis=1)
    surface = np.full(len(triangles), np.nan)
    for left, right, back, front, height in areas:
        rise = heights[:, 0] - height
        fits = (
            level & np.isnan(surface) & (rise > -BELOW) & (rise < ABOVE)
            & (middle[:, 0] > left - AROUND) & (middle[:, 0] < right + AROUND)
            & (middle[:, 2] > back - AROUND) & (middle[:, 2] < front + AROUND)
        )
        surface[fits] = height
    found = np.flatnonzero(~np.isnan(surface))
    if floors is not None and len(floors) and len(found):
        found = found[~_inside(middle[found][:, [0, 2]], floors)]
    return found, surface[found]


def water_materials(face_materials, found):
    """The materials that are only there for water: at least half of their triangles are.

    ``face_materials``: each scene triangle's material; ``found``: the triangles :func:`find_water` took."""
    total = np.bincount(np.asarray(face_materials, dtype=np.int64))
    wet = np.bincount(np.asarray(face_materials, dtype=np.int64)[found], minlength=len(total))
    return {int(index) for index in np.flatnonzero((wet > 0) & (wet * 2 >= total))}


def mostly_other(face_materials, found, share=0.25):
    """The materials with some triangles at the water's height but fewer than ``share``: sand, rock."""
    total = np.bincount(np.asarray(face_materials, dtype=np.int64))
    wet = np.bincount(np.asarray(face_materials, dtype=np.int64)[found], minlength=len(total))
    return {int(index) for index in np.flatnonzero((wet > 0) & (wet < total * share))}


def surface_at(points, areas, near=100.0):
    """The height of the water area each point (N, 3) is in (the nearest in height), or NaN."""
    points = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    surface = np.full(len(points), np.nan)
    best = np.full(len(points), near)
    for left, right, back, front, height in areas:
        away = np.abs(points[:, 1] - height)
        fits = (
            (away < best) & (points[:, 0] > left - AROUND) & (points[:, 0] < right + AROUND)
            & (points[:, 2] > back - AROUND) & (points[:, 2] < front + AROUND)
        )
        surface[fits] = height
        best[fits] = away[fits]
    return surface


def nearest_height(heights, areas, near=100.0):
    """Each height moved to the nearest water area's, if one is within ``near``: a drawn shape's corners drift."""
    heights = np.asarray(heights, dtype=np.float64)
    if not areas:
        return heights
    surfaces = np.unique([area[4] for area in areas]).astype(np.float64)
    nearest = surfaces[np.abs(heights[:, None] - surfaces[None]).argmin(axis=1)]
    return np.where(np.abs(nearest - heights) < near, nearest, heights)


def lies_on_water(triangles, surface, near=40.0, level=0.7):
    """Which triangles (N, 3, 3) lie about flat and near the water height given for each (NaN: none), for materials
    that are on a waterfall as well as on the pool below it."""
    triangles = np.asarray(triangles, dtype=np.float64).reshape(-1, 3, 3)
    normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    lengths = np.linalg.norm(normals, axis=1)
    flat = np.abs(normals[:, 1]) > level * np.maximum(lengths, 1e-9)
    with np.errstate(invalid="ignore"):
        return flat & (np.abs(triangles[:, :, 1].mean(axis=1) - surface) < near)


def pack_water(positions, waves) -> bytes:
    """``positions``: (N, 3) corners in game units, three a triangle; ``waves``: (N,) 0..1."""
    positions = np.asarray(positions, dtype=np.float32).reshape(-1, 3)
    if len(positions) % 3:
        raise ValueError("The water's shape must be made of triangles")
    corners = np.zeros(len(positions), dtype=CORNER)
    corners["position"] = positions
    corners["waves"] = np.clip(np.rint(np.asarray(waves, dtype=np.float64) * 255.0), 0, 255).astype(np.uint8)
    return MAGIC + struct.pack("<II", VERSION, len(corners)) + corners.tobytes()
