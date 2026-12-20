"""Pure-Python patch/rebuild writer for Fast3D scene geometry."""

import bisect
import math
import re
import struct
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import numpy as np

from .character_writer import (
    NEW_MATERIAL_COMBINER,
    _commands as _display_list_commands,
    _texture_load_commands,
    new_material_mode,
)
from .crc64 import crc64
from .o2r import O2RArchive
from .uv_mapping import axis_addressing, texel_to_raw, uv_to_raw


GAME_SCALE = 0.01
POSITION_TOLERANCE = 0.5
UV_TOLERANCE = 1.0
MAX_DELETE_FRACTION = 0.5
BIG_COMMANDS = frozenset({0x20, 0x31, 0x32, 0x33, 0x35, 0x36, 0x42})
CALL_COMMANDS = frozenset({0x31, 0x35})
VERTEX_RECORD = struct.Struct("<hhhHhhBBBB")


@dataclass(frozen=True)
class MeshVertex:
    """A Blender-space mesh vertex and its imported provenance."""

    position: Tuple[float, float, float]
    orig_index: Optional[int]
    normal: Tuple[float, float, float] = (0.0, 0.0, 1.0)


@dataclass(frozen=True)
class MeshPolygon:
    """A polygon with material slot and per-loop standard UV coordinates."""

    vertices: Tuple[int, ...]
    material_index: int
    loop_uvs: Tuple[Tuple[float, float], ...]
    normal: Tuple[float, float, float] = (0.0, 0.0, 1.0)
    use_smooth: bool = False


@dataclass(frozen=True)
class MeshInput:
    """Blender-independent mesh input; matrix_world is an optional 4x4 sequence."""

    name: str
    vertices: Sequence[MeshVertex]
    polygons: Sequence[MeshPolygon]
    materials: Sequence[str]
    matrix_world: Optional[Sequence[Sequence[float]]] = None


@dataclass
class WriteBackResult:
    """Changes and diagnostics produced by :func:`write_back_scene`."""

    modifications: Dict[str, bytes] = field(default_factory=dict)
    lines: list[str] = field(default_factory=list)
    stats: Dict[str, int] = field(default_factory=dict)
    blocked: bool = False
    written: bool = False
    # Resource paths of brand-new textures the written geometry uses.
    new_textures_used: set = field(default_factory=set)


def _archive_names(archive: Any) -> Sequence[str]:
    if isinstance(archive, Mapping):
        return tuple(archive.keys())
    return archive.names


def _read_entry(archive: Any, name: str) -> Optional[bytes]:
    if isinstance(archive, Mapping):
        return archive.get(name)
    return archive.read_entry(name)


def _transform_point(matrix, point):
    if matrix is None:
        return tuple(point)
    return tuple(
        sum(matrix[row][col] * point[col] for col in range(3)) + matrix[row][3]
        for row in range(3)
    )


def _transform_direction(matrix, direction):
    if matrix is None:
        return tuple(direction)
    return tuple(
        sum(matrix[row][col] * direction[col] for col in range(3))
        for row in range(3)
    )


def _canonical_triangle(a: int, b: int, c: int) -> Tuple[int, int, int]:
    if a <= b and a <= c:
        return a, b, c
    if b <= a and b <= c:
        return b, c, a
    return c, a, b


def _classify_vertices(indices: Sequence[Optional[int]], vertex_count: int, name: str):
    seen = set()
    duplicate = []
    for index in indices:
        is_duplicate = index is None or index < 0 or index >= vertex_count or index in seen
        duplicate.append(is_duplicate)
        if not is_duplicate:
            seen.add(index)

    last = -1
    ascending = []
    for index in indices:
        if index is None:
            ascending.append(True)
            continue
        is_new = index < 0 or index >= vertex_count or index <= last
        ascending.append(is_new)
        if not is_new:
            last = index

    if sum(ascending) - sum(duplicate) <= max(8, len(indices) // 4):
        return ascending, None
    return duplicate, f"{name[-30:]}: its vertices were merged or reordered; everything changed is written as new"


def _material_index(mesh: MeshInput, polygon: MeshPolygon, materials) -> int:
    if not 0 <= polygon.material_index < len(mesh.materials):
        return -1
    match = re.search(r"_mat(\d+)_", mesh.materials[polygon.material_index])
    index = int(match.group(1)) if match else -1
    return index if 0 <= index < len(materials) else -1


def _uv_mode(mesh: MeshInput, polygon: MeshPolygon, uv_modes):
    """UV mode recorded in an imported material name (``..._matNN_uvM_...``); None means the plain
    ``s / (32 * width)`` mapping used by imports that predate UV modes."""
    if not 0 <= polygon.material_index < len(mesh.materials):
        return None
    match = re.search(r"_uv(\d+)_", mesh.materials[polygon.material_index])
    if not match:
        return None
    index = int(match.group(1))
    return uv_modes[index] if 0 <= index < len(uv_modes) else None


def _texture_restore(data: bytes):
    """Commands that put a scene list's end-of-list drawing state back after a new material:
    its last texture load for each render tile (in their original order), its last
    combiner and its last G_TEXTURE command. The texture part is None when the list
    loads no textures of its own."""
    groups = {}
    order = []
    combiner = enable = None
    group = None
    for position, size, opcode, _word0, word1 in _display_list_commands(data):
        command = data[position:position + size]
        if opcode in (0x20, 0xFD):
            group = [command]
        elif opcode in (0x01, 0x05, 0x06, 0x07, 0x32, 0x31, 0x35, 0xDE):
            group = None
        elif group is not None:
            group.append(command)
            if opcode == 0xF2:
                if any(part[3] in (0xF3, 0xF4) for part in group):
                    tile = (word1 >> 24) & 0x7
                    if tile in groups:
                        order.remove(tile)
                    groups[tile] = b"".join(group)
                    order.append(tile)
                group = None
        if opcode == 0xFC:
            combiner = command
        elif opcode == 0xD7:
            enable = command
    texture = b"".join(groups[tile] for tile in order) if order else None
    return texture, combiner, enable


def _normal_color(matrix, normal):
    transformed = _transform_direction(matrix, normal)
    game_normal = (transformed[0], transformed[2], -transformed[1])
    length = sum(value * value for value in game_normal) ** 0.5 or 1.0
    rgb = tuple(
        int(max(-128, min(127, round(value / length * 120)))) & 0xFF
        for value in game_normal
    )
    return rgb + (255,)


ADDED_TRIANGLE = 56  # bytes: three one-vertex loads and the triangle


def _repeating_uvs_in_range(raw_uvs, width, height, mode=None):
    """A triangle's UVs, moved by whole repeats of the texture if they don't fit the game's
    16-bit numbers. None when the triangle alone spans too many repeats."""
    axes = []
    for axis, size in enumerate((width, height)):
        values = [uv[axis] for uv in raw_uvs]
        if max(map(abs, values)) > 32767:
            clamp_to, texels, mirror = axis_addressing(mode, axis, size)
            if clamp_to is not None:
                return None  # it doesn't repeat, so it can't be moved
            # One repeat, in the numbers the game stores (its texture can be stretched by a scale or shift).
            none, one = texel_to_raw(mode, 0, 0)[axis], texel_to_raw(mode, texels, texels)[axis]
            period = (one - none) * (2 if mirror else 1)
            move = round((min(values) + max(values)) / 2 / period) * period
            values = [value - move for value in values]
            if max(map(abs, values)) > 32767:
                return None
        axes.append(values)
    return list(zip(*axes))


def _match_in_place(
    new_polygons, remaining, kept, objects, vertices0, original_faces, materials, uv_modes,
    position_tolerance, uv_tolerance, new_material,
):
    """Finds original triangles whose vertices were merged or renumbered but which are still where they were.

    ``remaining`` (original triangles not found by their vertex numbers) loses those found here; returns the
    polygons that are still new. Those found need no change in the game's files, so a triangle is only taken if
    none of its vertices is moved, or given other UVs, for the sake of another."""
    touched = set()
    for obj in objects:
        for at, index in enumerate(obj["orig_indices"]):
            if not obj["new"][at] and max(
                abs(obj["positions"][at][axis] - vertices0[index][axis]) for axis in range(3)
            ) > position_tolerance:
                touched.add(index)
    for obj, polygon in kept:
        mat_index = _material_index(obj["mesh"], polygon, materials)
        if mat_index < 0 or len(polygon.loop_uvs) != 3:
            continue
        mat = materials[mat_index]
        if not mat["w"] or not mat["h"]:
            continue
        mode = _uv_mode(obj["mesh"], polygon, uv_modes)
        for at, uv in zip(polygon.vertices, polygon.loop_uvs):
            index = obj["orig_indices"][at]
            raw = uv_to_raw(mode, mat["w"], mat["h"], uv[0], uv[1])
            if max(abs(raw[axis] - vertices0[index][3 + axis]) for axis in range(2)) > uv_tolerance:
                touched.add(index)

    def cell(points):
        middle = [sum(point[axis] for point in points) / 3.0 for axis in range(3)]
        return tuple(math.floor(value / 4.0) for value in middle)

    places = defaultdict(list)
    for key, indices in remaining.items():
        for face_index in indices:
            corners = original_faces[face_index][:3]
            if not touched.intersection(corners):
                places[cell([vertices0[i][:3] for i in corners])].append((key, face_index))

    still_new = []
    for obj, polygon in new_polygons:
        found = None
        mat_index = _material_index(obj["mesh"], polygon, materials)
        if mat_index >= 0 and len(polygon.loop_uvs) == 3 and new_material(obj["mesh"], polygon) is None:
            mat = materials[mat_index]
            mode = _uv_mode(obj["mesh"], polygon, uv_modes)
            points = [obj["positions"][at] for at in polygon.vertices]
            raw = [
                uv_to_raw(mode, mat["w"], mat["h"], uv[0], uv[1]) if mat["w"] and mat["h"] else None
                for uv in polygon.loop_uvs
            ]
            x, y, z = cell(points)
            near = (
                item for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)
                for item in places.get((x + dx, y + dy, z + dz), ())
            )
            for key, face_index in near:
                face = original_faces[face_index]
                if face[3] != mat_index or face_index not in remaining[key]:
                    continue
                for turn in range(3):
                    if all(
                        max(abs(points[k][axis] - vertices0[face[(k + turn) % 3]][axis]) for axis in range(3))
                        <= position_tolerance
                        and (raw[k] is None or max(
                            abs(raw[k][axis] - vertices0[face[(k + turn) % 3]][3 + axis]) for axis in range(2)
                        ) <= uv_tolerance)
                        for k in range(3)
                    ):
                        found = (key, face_index)
                        break
                if found:
                    break
        if found:
            remaining[found[0]].remove(found[1])
        else:
            still_new.append((obj, polygon))
    return still_new


ON_SURFACE = 25.0  # game units from an original surface within which a new triangle counts as part of it


def _triangle_distances(point, triangles):
    """The distance from a point to each triangle (N, 3, 3)."""
    a, b, c = triangles[:, 0], triangles[:, 1], triangles[:, 2]
    best = np.full(len(triangles), np.inf)
    for start, end in ((a, b), (b, c), (c, a)):
        along = end - start
        share = np.clip(
            ((point - start) * along).sum(axis=1) / np.maximum((along * along).sum(axis=1), 1e-9), 0.0, 1.0
        )
        best = np.minimum(best, np.linalg.norm(start + along * share[:, None] - point, axis=1))
    normals = np.cross(b - a, c - a)
    lengths = np.linalg.norm(normals, axis=1)
    normals /= np.maximum(lengths, 1e-9)[:, None]
    inside = lengths > 1e-9
    for start, end in ((a, b), (b, c), (c, a)):
        inside &= (np.cross(end - start, point - start) * normals).sum(axis=1) >= -1e-6
    over = np.abs(((point - a) * normals).sum(axis=1))
    return np.where(inside, np.minimum(best, over), best)


def write_back_scene(
    archive: Any,
    scene_data: Mapping[str, Any],
    meshes: Sequence[MeshInput],
    *,
    scene: Optional[str] = None,
    rebuild: bool = False,
    dry_run: bool = True,
    force: bool = False,
    face_normals: bool = True,
    new_color: str = "normal",
    max_delete_fraction: float = MAX_DELETE_FRACTION,
    position_tolerance: float = POSITION_TOLERANCE,
    uv_tolerance: float = UV_TOLERANCE,
    output_path: Optional[str | Path] = None,
    new_materials: Optional[Mapping[str, Tuple[str, int, int]]] = None,
    resource_folder: Optional[str] = None,
    keep_materials: Sequence[int] = (),
) -> WriteBackResult:
    """Patch original geometry or rebuild it from mesh data without importing ``bpy``.

    ``new_materials`` maps the name of a brand-new (non-game) material to
    ``(texture resource path, width, height)`` of the power-of-two texture it loads.
    Faces using one are drawn at the end of the nearest display list that loads its own
    textures, after which that list's texture, combiner and G_TEXTURE state are restored.

    ``resource_folder`` is ``scenes/nonmq`` or ``objects`` (default: the parse result's).
    Triangles with one of ``keep_materials`` (material indices) stay as the game has them,
    whatever was done to them in the meshes.
    When the parse covered only some root lists (a room or a single mesh), new triangles
    are only placed in lists that draw parsed faces, never in another room's lists.
    """
    new_materials = dict(new_materials or {})
    for key in ("vertices", "faces", "materials", "vertex_files", "face_src", "root_final"):
        if key not in scene_data:
            raise ValueError(f"Scene parse result is missing {key!r}")
    if not 0.0 <= max_delete_fraction <= 1.0:
        raise ValueError("max_delete_fraction must be between 0 and 1")
    if new_color not in ("normal", "nearest"):
        raise ValueError("new_color must be 'normal' or 'nearest'")

    scene = scene or scene_data.get("scene")
    if not scene:
        raise ValueError("scene name is required")
    resource_folder = resource_folder or scene_data.get("resource_folder") or "scenes/nonmq"
    partial = bool(scene_data.get("partial"))
    prefix = f"{resource_folder}/{scene}/"
    names = list(_archive_names(archive))
    by_hash = {crc64(name): name for name in names}
    vertices0 = scene_data["vertices"]
    original_faces = scene_data["faces"]
    materials = scene_data["materials"]
    uv_modes = scene_data.get("uv_modes") or []
    face_src = scene_data["face_src"]
    root_final = scene_data["root_final"]
    root_final_palette_indices = scene_data.get("root_final_palette_indices", {})
    vertex_files = sorted(scene_data["vertex_files"], key=lambda item: item[1])
    bases = [item[1] for item in vertex_files]
    if len(face_src) != len(original_faces):
        raise ValueError("face_src must have one provenance record per face")
    if not vertex_files or not vertices0:
        raise ValueError("Scene parse result contains no vertices")

    direct = {}
    direct_palette_indices = {}
    plain_end = {}
    for name in names:
        basename = name.rsplit("/", 1)[-1]
        if (
            not name.startswith(prefix)
            or name.endswith("Mtx_000000")
            or not (
                "DL_" in basename
                or (resource_folder == "objects" and basename.endswith("DL"))
            )
        ):
            continue
        data = _read_entry(archive, name)
        if data is None or len(data) < 0x48:
            raise ValueError(f"Truncated display-list resource: {name}")
        texture = palette = None
        palette_index = 0
        pos = 0x48
        while pos + 8 <= len(data):
            word0, word1 = struct.unpack_from("<II", data, pos)
            opcode = word0 >> 24
            if opcode in BIG_COMMANDS:
                if pos + 16 > len(data):
                    break
                word2, word3 = struct.unpack_from("<II", data, pos + 8)
                target = by_hash.get((word2 << 32) | word3)
                if opcode == 0x20 and target:
                    # Scene names use Tex_/TLUT_; object names mostly end in Tex/TLUT.
                    target_base = target.rsplit("/", 1)[-1]
                    if "tlut" in target_base.lower():
                        palette = target_base
                    else:
                        texture = target_base
                pos += 16
            else:
                if opcode == 0xDF:
                    break
                if opcode == 0xF5 and ((word1 >> 24) & 0x7) == 0:
                    palette_index = (word1 >> 20) & 0xF
                pos += 8
        direct[name] = [texture, palette]
        direct_palette_indices[name] = palette_index
        plain_end[name] = (
            len(data) >= 8
            and struct.unpack_from("<II", data, len(data) - 8) == (0xDF000000, 0)
        )

    def file_of(index):
        file_index = bisect.bisect_right(bases, index) - 1
        if file_index < 0:
            raise ValueError(f"Vertex index is outside vertex_files: {index}")
        file_name, base, count = vertex_files[file_index]
        if index >= base + count:
            raise ValueError(f"Vertex index is outside vertex_files: {index}")
        return file_name, index - base

    # Corners of the triangles that stay as the game has them must stay put too.
    held = {index for face in original_faces if face[3] in keep_materials for index in face[:3]}
    warnings = []
    skipped = Counter()
    objects = []
    for mesh in meshes:
        if any(vertex.orig_index is None for vertex in mesh.vertices):
            skipped["mesh without orig_index values"] += 1
            continue
        orig_indices = [vertex.orig_index for vertex in mesh.vertices]
        is_new, warning = _classify_vertices(orig_indices, len(vertices0), mesh.name)
        if rebuild:
            is_new = [True] * len(orig_indices)
        if warning:
            warnings.append(warning)
        world_positions = []
        for vertex in mesh.vertices:
            point = _transform_point(mesh.matrix_world, vertex.position)
            world_positions.append((point[0] / GAME_SCALE, point[2] / GAME_SCALE, -point[1] / GAME_SCALE))
        if warning and not rebuild:
            # Out of order (after Merge by Distance, for one), so the numbers can't be trusted to say what moved:
            # only a vertex still in its place is the original, and everything else is written anew.
            originals = {}
            for at, index in enumerate(orig_indices):
                if 0 <= index < len(vertices0) and index not in originals and max(
                    abs(world_positions[at][axis] - vertices0[index][axis]) for axis in range(3)
                ) <= position_tolerance:
                    originals[index] = at
            originals = set(originals.values())
            is_new = [at not in originals for at in range(len(orig_indices))]
        elif held and not rebuild:
            is_new = [
                new or (index in held and max(
                    abs(world_positions[at][axis] - vertices0[index][axis]) for axis in range(3)
                ) > position_tolerance)
                for at, (new, index) in enumerate(zip(is_new, orig_indices))
            ]
        objects.append({
            "mesh": mesh,
            "loose": bool(warning) and not rebuild,
            "orig_indices": orig_indices,
            "new": is_new,
            "positions": world_positions,
        })

    wanted = defaultdict(list)
    for face_index, face in enumerate(original_faces):
        a, b, c = face[:3]
        if a != b and b != c and a != c and face[3] not in keep_materials:
            wanted[_canonical_triangle(a, b, c)].append(face_index)

    def _new_material(mesh, polygon):
        if not new_materials or not 0 <= polygon.material_index < len(mesh.materials):
            return None
        return new_materials.get(mesh.materials[polygon.material_index])

    used = Counter()
    kept = []
    new_polygons = []
    nontri = 0
    for obj in objects:
        mesh = obj["mesh"]
        for polygon in mesh.polygons:
            if len(polygon.vertices) != 3:
                nontri += 1
                skipped["polygon is not a triangle"] += 1
                continue
            if keep_materials and _material_index(mesh, polygon, materials) in keep_materials:
                continue
            if any(obj["new"][index] for index in polygon.vertices):
                new_polygons.append((obj, polygon))
                continue
            key = _canonical_triangle(*(obj["orig_indices"][index] for index in polygon.vertices))
            if _new_material(mesh, polygon) is not None:
                # An original triangle given a brand-new material is redrawn with it.
                new_polygons.append((obj, polygon))
                continue
            mat_index = _material_index(mesh, polygon, materials)
            if mat_index >= 0 and wanted.get(key) and mat_index not in {
                original_faces[face_index][3] for face_index in wanted[key]
            }:
                # An original triangle moved to another of the scene's materials.
                new_polygons.append((obj, polygon))
                continue
            if obj["loose"] and mat_index >= 0 and len(polygon.loop_uvs) == 3:
                mat, mode = materials[mat_index], _uv_mode(mesh, polygon, uv_modes)
                if mat["w"] and mat["h"] and any(
                    abs(value - vertices0[obj["orig_indices"][at]][3 + axis]) > uv_tolerance
                    for at, uv in zip(polygon.vertices, polygon.loop_uvs)
                    for axis, value in enumerate(uv_to_raw(mode, mat["w"], mat["h"], uv[0], uv[1]))
                ):
                    new_polygons.append((obj, polygon))
                    continue
            if used[key] < len(wanted.get(key, ())):
                used[key] += 1
                kept.append((obj, polygon))
            else:
                new_polygons.append((obj, polygon))

    remaining = {key: list(indices[used[key]:]) for key, indices in wanted.items()}
    if new_polygons and not rebuild:
        new_polygons = _match_in_place(
            new_polygons, remaining, kept, objects, vertices0, original_faces, materials, uv_modes,
            position_tolerance, uv_tolerance, _new_material,
        )
    # Triangles with a corner twice draw nothing: the import leaves them out, and they stay as they are.
    deleted = [
        index for indices in remaining.values() for index in indices
        if len(set(scene_data["faces"][index][:3])) == 3
    ]

    # Byte-identical lists that several versions of a room each draw for themselves. Their triangles lie on top of
    # each other, and merging vertices leaves only one of each: what is still there in one is kept in all.
    same_bytes = defaultdict(list)
    for name in sorted({source[0] for source in face_src}):
        data = _read_entry(archive, name)
        if data is not None:
            same_bytes[bytes(data[0x40:])].append(name)
    copies = {name: group for group in same_bytes.values() if len(group) > 1 for name in group}
    if copies and deleted and not rebuild:
        gone = set(deleted)
        present = {
            (copies[source[0]][0], source[1], source[2])
            for index, source in enumerate(face_src) if index not in gone and source[0] in copies
        }
        deleted = [
            index for index in deleted
            if face_src[index][0] not in copies
            or (copies[face_src[index][0]][0], face_src[index][1], face_src[index][2]) not in present
        ]
    total_triangles = sum(len(items) for items in wanted.values())
    if (
        total_triangles
        and len(deleted) > max_delete_fraction * total_triangles
        and not force
        and not rebuild
    ):
        raise RuntimeError(
            f"{len(deleted)} of the game's {total_triangles} original triangles are missing or changed, more than "
            "half would be deleted. Undo the last big change, or import the scene again"
        )

    positions = defaultdict(list)
    raw_uvs = defaultdict(list)
    for obj in objects:
        mesh = obj["mesh"]
        for vertex_index, vertex in enumerate(mesh.vertices):
            if not obj["new"][vertex_index]:
                positions[obj["orig_indices"][vertex_index]].append(obj["positions"][vertex_index])
    for obj, polygon in kept:
        mat_index = _material_index(obj["mesh"], polygon, materials)
        if mat_index < 0:
            continue
        if len(polygon.loop_uvs) != 3:
            raise ValueError(f"Triangle in {obj['mesh'].name} must have three loop UVs")
        uv_mode = _uv_mode(obj["mesh"], polygon, uv_modes)
        for vertex_index, uv in zip(polygon.vertices, polygon.loop_uvs):
            mat = materials[mat_index]
            if not mat["w"] or not mat["h"]:
                continue
            raw_uvs[obj["orig_indices"][vertex_index]].append(
                uv_to_raw(uv_mode, mat["w"], mat["h"], uv[0], uv[1])
            )

    patches = {}
    conflicts = out_of_range = 0
    for index, values in positions.items():
        mean = tuple(sum(value[axis] for value in values) / len(values) for axis in range(3))
        spread = max(
            max(value[axis] for value in values) - min(value[axis] for value in values)
            for axis in range(3)
        )
        if spread > position_tolerance:
            conflicts += 1
            continue
        if max(abs(mean[axis] - vertices0[index][axis]) for axis in range(3)) > position_tolerance:
            rounded = tuple(int(round(value)) for value in mean)
            if max(abs(value) for value in rounded) > 32767:
                out_of_range += 1
                continue
            patches.setdefault(index, {})["pos"] = rounded
    for index, values in raw_uvs.items():
        if index in held:
            continue
        mean = tuple(sum(value[axis] for value in values) / len(values) for axis in range(2))
        spread = max(
            max(value[axis] for value in values) - min(value[axis] for value in values)
            for axis in range(2)
        )
        if spread > uv_tolerance:
            conflicts += 1
            continue
        if max(abs(mean[axis] - vertices0[index][3 + axis]) for axis in range(2)) > uv_tolerance:
            rounded = tuple(int(round(value)) for value in mean)
            if max(abs(value) for value in rounded) > 32767:
                out_of_range += 1
                continue
            patches.setdefault(index, {})["uv"] = rounded

    def current_position(index):
        return patches.get(index, {}).get("pos", tuple(vertices0[index][:3]))

    def current_uv(index):
        return patches.get(index, {}).get("uv", tuple(vertices0[index][3:5]))

    new_vertex_data = defaultdict(list)
    vertex_cache = {}

    def add_vertex(file_name, position, uv, rgba, key):
        if key in vertex_cache:
            return vertex_cache[key]
        file_index = next(i for i, item in enumerate(vertex_files) if item[0] == file_name)
        count = vertex_files[file_index][2]
        new_index = count + len(new_vertex_data[file_name])
        record = VERTEX_RECORD.pack(*position, 0, *uv, *rgba)
        new_vertex_data[file_name].append(record)
        vertex_cache[key] = (file_name, new_index)
        return file_name, new_index

    def end_state(display_list):
        texture, palette = root_final.get(display_list, direct[display_list])
        return (
            texture.rsplit("/", 1)[-1] if texture else None,
            palette.rsplit("/", 1)[-1] if palette else None,
            root_final_palette_indices.get(
                display_list, direct_palette_indices[display_list]
            ),
        )

    display_points = defaultdict(list)
    seen_points = defaultdict(set)
    for face_index, face in enumerate(original_faces):
        display_list = face_src[face_index][0]
        for index in face[:3]:
            if index not in seen_points[display_list]:
                seen_points[display_list].add(index)
                display_points[display_list].append(index)

    material_display_lists = defaultdict(set)
    first_position = {}
    for face_index, face in enumerate(original_faces):
        display_list, byte_offset = face_src[face_index][:2]
        mat_index = face[3]
        material_display_lists[mat_index].add(display_list)
        key = (display_list, mat_index)
        first_position[key] = min(first_position.get(key, byte_offset), byte_offset)

    end_states = {
        display_list: end_state(display_list)
        for display_list in direct
        if plain_end[display_list]
    }
    candidate_cache = {}

    def candidates(mat_index):
        if mat_index not in candidate_cache:
            texture = materials[mat_index]["texture"]
            palette = materials[mat_index]["palette"]
            palette_index = (
                materials[mat_index].get("palette_index", 0)
                if materials[mat_index].get("type") == 3 else 0
            )
            candidate_cache[mat_index] = [
                display_list
                for display_list, (end_texture, end_palette, end_palette_index)
                in end_states.items()
                if texture
                and end_texture == texture
                and (not palette or end_palette == palette)
                and end_palette_index == palette_index
            ]
        return candidate_cache[mat_index]

    def closest_display_list(display_lists, center, source_indices=()):
        """The nearest of ``display_lists`` to ``center``. A list that already draws the
        triangle's original vertices (``source_indices``) wins over a merely nearer one:
        objects such as West Clock Town keep separate day and night vertex copies at the
        same positions, and each copy's faces must stay in its own list."""
        best, best_key = None, None
        for display_list in display_lists:
            points = display_points.get(display_list)
            if not points and partial:
                continue
            if points:
                drawn = seen_points[display_list]
                key = (
                    0,
                    -sum(index in drawn for index in source_indices),
                    min(
                        sum((vertices0[index][axis] - center[axis]) ** 2 for axis in range(3))
                        for index in points
                    ),
                )
            else:
                key = (1, 0, 0)
            if best_key is None or key < best_key:
                best, best_key = display_list, key
        return best

    material_faces = {}

    def surface_display_list(mat_index, center, source_indices):
        """The list that draws this material's original surface where ``center`` lies, or None. A pool and the
        waterfall over it can share a texture but be drawn in different ways, and a corner of the one can be nearer
        than any of the other's."""
        if mat_index not in material_faces:
            indices = [index for index, face in enumerate(original_faces) if face[3] == mat_index]
            material_faces[mat_index] = (
                [face_src[index][0] for index in indices],
                np.array([[vertices0[v][:3] for v in original_faces[index][:3]] for index in indices], dtype=np.float64)
                .reshape(-1, 3, 3),
            )
        owners, triangles = material_faces[mat_index]
        if not owners or any(
            index in seen_points[display_list] for display_list in candidates(mat_index) for index in source_indices
        ):
            return None
        distances = _triangle_distances(np.asarray(center, dtype=np.float64), triangles)
        for index in np.argsort(distances, kind="stable"):
            if distances[index] > ON_SURFACE:
                return None
            display_list = owners[index]
            if display_list in candidates(mat_index) or (
                plain_end.get(display_list) and texture_switch_block(display_list, mat_index) is not None
            ):
                return display_list
        return None

    block_cache = {}

    def texture_switch_block(display_list, mat_index):
        cache_key = (display_list, mat_index)
        if cache_key in block_cache:
            return block_cache[cache_key]
        block_cache[cache_key] = None
        mat = materials[mat_index]
        if mat["palette"] or not mat["texture"]:
            return None
        data = _read_entry(archive, display_list)
        if data is None:
            return None
        commands = []
        pos = 0x48
        while pos + 8 <= len(data):
            word0 = struct.unpack_from("<I", data, pos)[0]
            opcode = word0 >> 24
            size = 16 if opcode in BIG_COMMANDS and pos + 16 <= len(data) else 8
            target = None
            if size == 16:
                word2, word3 = struct.unpack_from("<II", data, pos + 8)
                target = by_hash.get((word2 << 32) | word3)
            commands.append((pos, opcode, size, target))
            pos += size
            if opcode == 0xDF:
                break
        first = first_position.get(cache_key)
        texture_index = None
        for index, command in enumerate(commands):
            if first is not None and command[0] >= first:
                break
            if command[1] == 0x20 and command[3] and command[3].rsplit("/", 1)[-1] == mat["texture"]:
                texture_index = index
        if texture_index is None:
            return None
        start = texture_index
        while start > 0 and commands[start - 1][1] in (0xE7, 0xE2, 0xE3):
            start -= 1
        end = texture_index + 1
        while end < len(commands) and commands[end][1] != 0xF2 and end - texture_index < 12:
            end += 1
        if end >= len(commands) or commands[end][1] != 0xF2:
            return None
        end += 1
        while (
            end < len(commands)
            and end - texture_index < 20
            and commands[end][1] not in (0x32, 0x05, 0x06, 0x07, 0x31, 0x35, 0xDF, 0x20)
        ):
            end += 1
        end_offset = commands[end][0] if end < len(commands) else len(data)
        block_cache[cache_key] = data[commands[start][0]:end_offset]
        return block_cache[cache_key]

    def switch_display_list(mat_index, center, source_indices=()):
        options = [
            display_list for display_list in material_display_lists.get(mat_index, ())
            if plain_end.get(display_list) and texture_switch_block(display_list, mat_index) is not None
        ]
        return closest_display_list(options, center, source_indices)

    def nearest_color(display_list, game_position):
        indices = display_points.get(display_list)
        if not indices:
            return (255, 255, 255, 255)
        nearest = min(
            indices,
            key=lambda index: sum(
                (vertices0[index][axis] - game_position[axis]) ** 2 for axis in range(3)
            ),
        )
        return tuple(vertices0[nearest][5:9])

    # Lighting at the end of each list (from its last triangle): True when its vertex
    # bytes are colours (pre-lit), False when they are normals.
    last_face = {}
    for face_index, face in enumerate(original_faces):
        display_list, byte_offset = face_src[face_index][:2]
        if byte_offset >= last_face.get(display_list, (-1, 0))[0]:
            last_face[display_list] = (byte_offset, face[3])
    list_prelit = {
        display_list: bool(materials[mat_index].get("uses_vertex_colors", True))
        for display_list, (_offset, mat_index) in last_face.items()
    }
    restore_cache = {}

    def restore_state(display_list):
        if display_list not in restore_cache:
            data = _read_entry(archive, display_list)
            restore_cache[display_list] = (
                _texture_restore(data) if data is not None else (None, None, None)
            )
        return restore_cache[display_list]

    new_material_lists_cache = []

    def new_material_lists():
        """Lists a new material can be appended to: they end plainly and load their own
        textures (so the state can be restored); lists that also set their own combiner
        come first."""
        if not new_material_lists_cache:
            own = [
                display_list for display_list in sorted(plain_end)
                if plain_end[display_list] and display_points.get(display_list)
                and restore_state(display_list)[0] is not None
            ]
            with_combiner = [item for item in own if restore_state(item)[1] is not None]
            new_material_lists_cache.append(with_combiner or own)
        return new_material_lists_cache[0]

    def pieces(obj, polygon, depth=0):
        """The triangle, or halves of it where its texture repeats more often than the game's numbers can hold."""
        mesh = obj["mesh"]
        new_material = _new_material(mesh, polygon)
        mat_index = _material_index(mesh, polygon, materials)
        if len(polygon.loop_uvs) != 3 or depth >= 8 or (new_material is None and mat_index < 0):
            return [(obj, polygon)]
        if new_material is not None:
            _, width, height = new_material
            mode = new_material_mode(width, height)
        else:
            width, height = materials[mat_index]["w"], materials[mat_index]["h"]
            mode = _uv_mode(mesh, polygon, uv_modes)
        raw = [uv_to_raw(mode, width, height, uv[0], uv[1]) for uv in polygon.loop_uvs]
        if _repeating_uvs_in_range(raw, width, height, None if new_material is not None else mode) is not None:
            return [(obj, polygon)]
        # Halved at its longest side, so a neighbour that needs it too is halved at the same place.
        a, b, c = max(
            ((0, 1, 2), (1, 2, 0), (2, 0, 1)),
            key=lambda side: math.dist(
                obj["positions"][polygon.vertices[side[0]]], obj["positions"][polygon.vertices[side[1]]]
            ),
        )
        corners, uvs = polygon.vertices, polygon.loop_uvs

        def half(first, second):
            return tuple((x + y) / 2.0 for x, y in zip(first, second))

        one, two = mesh.vertices[corners[a]], mesh.vertices[corners[b]]
        middle = len(mesh.vertices)
        obj["mesh"] = replace(mesh, vertices=[
            *mesh.vertices, MeshVertex(half(one.position, two.position), -1, half(one.normal, two.normal))
        ])
        obj["orig_indices"] = [*obj["orig_indices"], -1]
        obj["new"] = [*obj["new"], True]
        obj["positions"].append(half(obj["positions"][corners[a]], obj["positions"][corners[b]]))
        uv = half(uvs[a], uvs[b])
        return [
            piece
            for vertices, loop_uvs in (
                ((corners[a], middle, corners[c]), (uvs[a], uv, uvs[c])),
                ((middle, corners[b], corners[c]), (uv, uvs[b], uvs[c])),
            )
            for piece in pieces(obj, replace(polygon, vertices=vertices, loop_uvs=loop_uvs), depth + 1)
        ]

    new_polygons = [piece for obj, polygon in new_polygons for piece in pieces(obj, polygon)]

    appends = defaultdict(bytearray)
    switched_appends = defaultdict(lambda: defaultdict(bytearray))
    new_material_appends = defaultdict(lambda: defaultdict(bytearray))
    new_texture_sizes = {}
    switched_count = added_count = reused_count = placement_lost = new_material_count = 0
    for obj, polygon in new_polygons:
        mesh = obj["mesh"]
        new_material = _new_material(mesh, polygon)
        mat_index = -1
        if new_material is None:
            mat_index = _material_index(mesh, polygon, materials)
            if mat_index < 0:
                skipped["material is not an imported _matNN_ material"] += 1
                placement_lost += 1
                continue
        if len(polygon.loop_uvs) != 3:
            raise ValueError(f"Triangle in {mesh.name} must have three loop UVs")
        game_positions = [
            tuple(int(round(value)) for value in obj["positions"][index])
            for index in polygon.vertices
        ]
        if any(max(abs(value) for value in position) > 32767 for position in game_positions):
            skipped["vertex outside 16-bit range"] += 1
            placement_lost += 1
            continue
        center = tuple(sum(position[axis] for position in game_positions) / 3.0 for axis in range(3))
        source_indices = {
            obj["orig_indices"][index] for index in polygon.vertices if not obj["new"][index]
        }
        switched = False
        if new_material is not None:
            texture_path, texture_width, texture_height = new_material
            uv_mode = new_material_mode(texture_width, texture_height)
            display_list = closest_display_list(new_material_lists(), center, source_indices)
            if display_list is None:
                skipped["no display list loads its own textures for a new material"] += 1
                placement_lost += 1
                continue
        else:
            mat = materials[mat_index]
            texture_width, texture_height = mat["w"], mat["h"]
            uv_mode = _uv_mode(mesh, polygon, uv_modes)
            display_list = surface_display_list(mat_index, center, source_indices)
            switched = display_list is not None and display_list not in candidates(mat_index)
            if display_list is None:
                display_list = closest_display_list(candidates(mat_index), center, source_indices)
            if display_list is None:
                display_list = switch_display_list(mat_index, center, source_indices)
                switched = display_list is not None
            if display_list is None:
                skipped[f"no display list ends with this texture: {mat['texture']}"] += 1
                placement_lost += 1
                continue

        list_points = display_points.get(display_list)
        new_vertex_file = file_of(list_points[0])[0] if list_points else vertex_files[0][0]
        flat = face_normals or not polygon.use_smooth
        references = []
        all_original_unchanged = True
        raw_uvs = [
            uv_to_raw(uv_mode, texture_width, texture_height, uv[0], uv[1]) for uv in polygon.loop_uvs
        ]
        raw_uvs = _repeating_uvs_in_range(
            raw_uvs, texture_width, texture_height, None if new_material is not None else uv_mode
        )
        if raw_uvs is None:
            raise ValueError(
                f"The material {mesh.materials[polygon.material_index]!r} repeats too many times across "
                "one face for the game. Scale that face's UVs down, or cut the face into smaller ones"
            )
        for vertex_index, game_position, raw_uv in zip(polygon.vertices, game_positions, raw_uvs):
            if not obj["new"][vertex_index]:
                original_index = obj["orig_indices"][vertex_index]
                old_uv = current_uv(original_index)
                old_position = current_position(original_index)
                if (
                    abs(old_uv[0] - raw_uv[0]) <= uv_tolerance
                    and abs(old_uv[1] - raw_uv[1]) <= uv_tolerance
                    and max(abs(old_position[axis] - game_position[axis]) for axis in range(3))
                    <= position_tolerance
                ):
                    references.append(("old", original_index))
                    continue
                all_original_unchanged = False
                color = tuple(vertices0[original_index][5:9])
                file_name, new_index = add_vertex(
                    file_of(original_index)[0], game_position, raw_uv, color,
                    ("copy", original_index, game_position, raw_uv),
                )
                references.append(("new", file_name, new_index))
            else:
                all_original_unchanged = False
                if new_color == "nearest" or (
                    new_material is not None and list_prelit.get(display_list, True)
                ):
                    # Pre-lit scenery stores lighting in vertex colours: borrow the nearest.
                    color = nearest_color(display_list, game_position)
                else:
                    normal = polygon.normal if flat else mesh.vertices[vertex_index].normal
                    color = _normal_color(mesh.matrix_world, normal)
                file_name, new_index = add_vertex(
                    new_vertex_file, game_position, raw_uv, color,
                    ("new", game_position, raw_uv, color),
                )
                references.append(("new", file_name, new_index))
        if all_original_unchanged:
            reused_count += 1

        commands = bytearray()
        for slot, reference in enumerate(references):
            if reference[0] == "old":
                file_name, vertex_index = file_of(reference[1])
            else:
                file_name, vertex_index = reference[1], reference[2]
            vertex_hash = crc64(file_name)
            word0 = (0x32 << 24) | (1 << 12) | ((slot + 1) << 1)
            commands += struct.pack(
                "<IIII", word0, vertex_index * 16,
                vertex_hash >> 32, vertex_hash & 0xFFFFFFFF,
            )
        commands += struct.pack("<II", 0x05000000 | (2 << 8) | 4, 0)
        if new_material is not None:
            new_material_appends[display_list][texture_path] += commands
            new_texture_sizes[texture_path] = (texture_width, texture_height)
            new_material_count += 1
        elif switched:
            switched_appends[display_list][mat_index] += commands
            switched_count += 1
        else:
            appends[display_list] += commands
        added_count += 1

    def share(groups, where, get, put):
        """What was added to one of several identical lists is added once to each of them."""
        for group in groups:
            parts = {}
            for name in group:
                added = bytes(get(where, name))
                parts.update(dict.fromkeys(added[at:at + ADDED_TRIANGLE] for at in range(0, len(added), ADDED_TRIANGLE)))
            if parts:
                for name in group:
                    put(where, name, bytearray(b"".join(parts)))

    groups = [group for name, group in copies.items() if group[0] == name]
    share(groups, appends, lambda where, name: where.get(name, b""), lambda where, name, data: where.update({name: data}))
    for lists in (switched_appends, new_material_appends):
        for group in groups:
            for key in sorted({key for name in group for key in lists.get(name, ())}, key=str):
                share(
                    [group], lists, lambda where, name: where.get(name, {}).get(key, b""),
                    lambda where, name, data: where[name].update({key: data}),
                )

    for display_list, materials_to_switch in switched_appends.items():
        for mat_index, commands in materials_to_switch.items():
            block = texture_switch_block(display_list, mat_index)
            if block is None:
                raise RuntimeError(f"Texture switch block disappeared for {display_list}")
            appends[display_list] += block + commands
    kept_combiner_lists = 0
    for display_list, by_texture in sorted(new_material_appends.items()):
        texture, combiner, enable = restore_state(display_list)
        section = bytearray()
        if combiner is not None:
            section += struct.pack("<II", *NEW_MATERIAL_COMBINER)
        else:
            kept_combiner_lists += 1
        if enable is not None:
            section += struct.pack("<II", 0xD7000002, 0xFFFFFFFF)
        for texture_path, commands in sorted(by_texture.items()):
            section += _texture_load_commands(texture_path, *new_texture_sizes[texture_path])
            section += commands
        section += texture
        if combiner is not None:
            section += combiner
        if enable is not None:
            section += enable
        appends[display_list] += section
    placement_lost += nontri

    modifications = {}
    touched = defaultdict(list)
    for index in patches:
        file_name, local_index = file_of(index)
        touched[file_name].append((local_index, index))
    for file_name in set(touched) | set(new_vertex_data):
        data = _read_entry(archive, file_name)
        if data is None:
            raise ValueError(f"Missing vertex file: {file_name}")
        if len(data) < 0x48:
            raise ValueError(f"Missing or truncated vertex file: {file_name}")
        asset_type, count = struct.unpack_from("<II", data, 0x40)
        if asset_type != 0x19 or len(data) != 0x48 + VERTEX_RECORD.size * count:
            raise ValueError(f"Unexpected vertex resource layout: {file_name}")
        output = bytearray(data)
        for local_index, index in touched.get(file_name, ()):
            offset = 0x48 + local_index * VERTEX_RECORD.size
            x, y, z, flag, s, t, red, green, blue, alpha = VERTEX_RECORD.unpack_from(output, offset)
            patch = patches[index]
            if "pos" in patch:
                x, y, z = patch["pos"]
            if "uv" in patch:
                s, t = patch["uv"]
            VERTEX_RECORD.pack_into(output, offset, x, y, z, flag, s, t, red, green, blue, alpha)
        extra = new_vertex_data.get(file_name, ())
        for record in extra:
            output += record
        struct.pack_into("<I", output, 0x44, count + len(extra))
        modifications[file_name] = bytes(output)

    neutralize = defaultdict(list)
    for face_index in deleted:
        display_list, offset, half = face_src[face_index]
        neutralize[display_list].append((offset, half))
    neutralized = 0
    for display_list in set(neutralize) | set(appends):
        data = _read_entry(archive, display_list)
        if data is None:
            raise ValueError(f"Missing display list: {display_list}")
        output = bytearray(data)
        for offset, half in neutralize.get(display_list, ()):
            if offset < 0 or offset + 8 > len(output):
                raise ValueError(f"Invalid triangle provenance: {display_list}+0x{offset:X}")
            word0, word1 = struct.unpack_from("<II", output, offset)
            opcode = word0 >> 24
            if opcode not in (0x05, 0x06, 0x07):
                raise RuntimeError(f"Expected a triangle command at {display_list}+0x{offset:X}")
            if half == 0:
                a = (word0 >> 16) & 0xFF
                word0 = (word0 & 0xFF000000) | (a << 16) | (a << 8) | a
            else:
                a = (word1 >> 16) & 0xFF
                word1 = (a << 16) | (a << 8) | a
            struct.pack_into("<II", output, offset, word0, word1)
            neutralized += 1
        if display_list in appends:
            if (
                len(output) < 8
                or struct.unpack_from("<II", output, len(output) - 8) != (0xDF000000, 0)
            ):
                raise RuntimeError(f"{display_list} does not end with a plain END")
            output = output[:-8] + appends[display_list] + output[-8:]
        modifications[display_list] = bytes(output)

    # Byte-identical copies of an edited root list (alternate room setups, day/night
    # object lists) get the same edit, so every version of the room shows it.
    twin_count = 0
    for display_list, twins in (scene_data.get("twin_lists") or {}).items():
        if display_list not in modifications:
            continue
        for twin in twins:
            original_twin = _read_entry(archive, twin)
            if original_twin is None:
                raise ValueError(f"Missing display list copy: {twin}")
            modifications[twin] = original_twin[:0x40] + modifications[display_list][0x40:]
            twin_count += 1

    holes = placement_lost > 0.05 * max(1, len(deleted)) and bool(deleted)
    stats = {
        "vertices_moved": sum("pos" in patch for patch in patches.values()),
        "uv_changed": sum("uv" in patch for patch in patches.values()),
        "triangles_deleted": len(deleted),
        "triangles_total": total_triangles,
        "triangles_added": added_count,
        "triangles_reused": reused_count,
        "vertices_added": sum(len(records) for records in new_vertex_data.values()),
        "triangles_neutralized": neutralized,
        "texture_switches_copied": switched_count,
        "new_material_triangles": new_material_count,
        "new_material_lists_without_combiner": kept_combiner_lists,
        "placement_lost": placement_lost,
        "nontriangles": nontri,
        "conflicts": conflicts,
        "out_of_range": out_of_range,
        "holes": int(holes),
        "identical_copies_updated": twin_count,
    }
    result_lines = [
        f"write-back on {scene}",
        f"original vertices moved: {stats['vertices_moved']} | UV changed: {stats['uv_changed']}",
        f"original triangles deleted: {len(deleted)} (of {total_triangles})",
        f"triangles added: {added_count} ({reused_count} reuse only existing vertices) | "
        f"new vertices: {stats['vertices_added']}",
    ]
    if twin_count:
        result_lines.append(f"  also applied to {twin_count} identical copies of edited lists")
    if switched_count:
        result_lines.append(f"  of those, {switched_count} placed with a copied texture switch")
    if new_material_count:
        result_lines.append(
            f"  of those, {new_material_count} use new images ({len(new_texture_sizes)} textures)"
        )
    if kept_combiner_lists:
        result_lines.append(
            f"WARNING {kept_combiner_lists} display lists with new images don't set their own "
            "colour mixing; the new images may pick up the surrounding surface's tint"
        )
    if holes:
        result_lines.append(
            f"WOULD LEAVE HOLES: {placement_lost} triangles could not be placed "
            f"while {len(deleted)} originals are deleted"
        )
    if conflicts or out_of_range:
        result_lines.append(f"skipped edits: {conflicts} conflicting, {out_of_range} out of int16 range")
    result_lines.extend(f"skipped {count}: {reason}" for reason, count in sorted(skipped.items()))
    result_lines.extend(f"WARNING {warning}" for warning in warnings[:3])
    blocked = holes and not force
    if not modifications:
        result_lines.append("nothing to write")
    elif dry_run:
        result_lines.append("DRY RUN: nothing written")
    elif blocked:
        result_lines.append("NOT WRITTEN: would leave holes")
    elif output_path is None:
        result_lines.append("ready to write")
    else:
        output_archive = O2RArchive(output_path, "w")
        try:
            for name, data in modifications.items():
                output_archive.write_entry(name, data)
            output_archive.save()
        finally:
            output_archive.close()
        result_lines.append(f"wrote {output_path}")

    return WriteBackResult(
        modifications=modifications,
        lines=result_lines,
        stats=stats,
        blocked=blocked,
        written=bool(modifications) and not dry_run and not blocked and output_path is not None,
        new_textures_used=set(new_texture_sizes),
    )


__all__ = [
    "MeshVertex",
    "MeshPolygon",
    "MeshInput",
    "WriteBackResult",
    "write_back_scene",
]
