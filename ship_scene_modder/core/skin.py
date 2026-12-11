"""Skin meshes (Epona): the vertex buffer the game fills each frame, and its bone weights."""

import struct
from typing import Dict, List, Sequence, Tuple

from .f3d_parser import parse_scene
from .skeleton_parser import OTR_HEADER_SIZE, SKELETON_LIMB_MAGIC, SkinData, SkinModification

# The runtime segment a skin mesh's display list loads its vertices from.
SKIN_VERTEX_SEGMENT = 8


def skin_vertex_records(skin: SkinData) -> List[tuple]:
    """Vertex records ``(x, y, z, flag, s, t, r, g, b, a)`` for the skin's buffer.

    Positions are left at zero (the game computes them from the bones every frame); the
    colour bytes hold the record's normal, as for any lit vertex."""
    records = [(0, 0, 0, 0, 0, 0, 0, 0, 0, 255)] * skin.vertex_count
    for modification in skin.modifications:
        for index, s, t, nx, ny, nz, alpha in modification.vertices:
            records[index] = (0, 0, 0, 0, s, t, nx & 0xFF, ny & 0xFF, nz & 0xFF, alpha)
    return records


def skin_vertex_weights(
    skin: SkinData,
) -> Dict[int, Tuple[Tuple[int, Tuple[int, int, int], float], ...]]:
    """Buffer index -> ((limb, offset in that limb's space, weight 0..1), ...).

    A single transform always has full weight, as in the game."""
    weights = {}
    for modification in skin.modifications:
        transforms = modification.transforms
        if len(transforms) == 1:
            entry = ((transforms[0][0], transforms[0][1], 1.0),)
        else:
            entry = tuple((limb, offset, weight / 100.0) for limb, offset, weight in transforms)
        for vertex in modification.vertices:
            weights[vertex[0]] = entry
    return weights


def parse_skin_limb(archive, scene: str, limb) -> dict:
    """Parse a skin limb's mesh like any object list, reading segment 8 from its buffer.

    Adds ``skin_weights``: parsed vertex index -> bone weights (``skin_vertex_weights``)."""
    name = f"{limb.skin.display_list}#skin"
    scene_data = parse_scene(
        archive,
        scene,
        resource_folder="objects",
        display_lists=(limb.skin.display_list,),
        segment_vertices={SKIN_VERTEX_SEGMENT: (name, skin_vertex_records(limb.skin))},
    )
    base = next(base for path, base, _count in scene_data["vertex_files"] if path == name)
    scene_data["skin_weights"] = {
        base + index: weights for index, weights in skin_vertex_weights(limb.skin).items()
    }
    scene_data["skin_base"] = base
    return scene_data


def percent_weights(weights: Sequence[Tuple[int, float]], minimum: float = 0.01) -> List[Tuple[int, int]]:
    """``(bone, share)`` -> ``(bone, whole percent)`` summing to 100, strongest first.

    Shares under ``minimum`` of the total are dropped; rounding leftovers go to the largest
    remainders, so the percentages always add up to exactly 100."""
    total = sum(weight for _bone, weight in weights if weight > 0.0)
    if total <= 0.0:
        return []
    kept = [(bone, weight / total) for bone, weight in weights if weight / total >= minimum]
    total = sum(weight for _bone, weight in kept)
    exact = [(bone, weight / total * 100.0) for bone, weight in kept]
    result = {bone: int(value) for bone, value in exact}
    leftover = 100 - sum(result.values())
    for bone, value in sorted(exact, key=lambda item: -(item[1] - int(item[1])))[:leftover]:
        result[bone] += 1
    return sorted(((bone, value) for bone, value in result.items() if value > 0),
                  key=lambda item: (-item[1], item[0]))


def _limb_skin_span(data: bytes, path: str) -> Tuple[int, int, int]:
    """Offsets of the skin vertex count, the end of the modifications and the end of the
    animated list path in a skin limb resource."""
    if len(data) < OTR_HEADER_SIZE + 2 or data[4:8] != SKELETON_LIMB_MAGIC:
        raise ValueError(f"Invalid skeleton limb resource: {path}")
    offset = OTR_HEADER_SIZE + 2
    (length,) = struct.unpack_from("<i", data, offset)
    offset += 4 + length
    count_offset = offset
    offset += 2
    (modifications,) = struct.unpack_from("<I", data, offset)
    offset += 4
    for _ in range(modifications):
        (vertices,) = struct.unpack_from("<i", data, offset + 2)
        offset += 6 + 10 * vertices
        (transforms,) = struct.unpack_from("<i", data, offset)
        offset += 4 + 8 * transforms
    modifications_end = offset
    (length,) = struct.unpack_from("<i", data, offset)
    return count_offset, modifications_end, offset + 4 + length


def skin_limb_resource(
    data: bytes, path: str, vertex_count: int, modifications: Sequence[SkinModification]
) -> bytes:
    """The limb resource with its skin buffer size and modifications replaced."""
    if vertex_count > 0x7FFF:
        raise ValueError(f"{path.rsplit('/', 1)[-1]}: too many skin vertices ({vertex_count})")
    count_offset, modifications_end, _end = _limb_skin_span(data, path)
    body = bytearray(struct.pack("<HI", vertex_count, len(modifications)))
    for modification in modifications:
        body += struct.pack("<Hi", modification.main, len(modification.vertices))
        for vertex in modification.vertices:
            body += struct.pack("<hhhbbbB", *vertex)
        body += struct.pack("<i", len(modification.transforms))
        for limb, (x, y, z), weight in modification.transforms:
            for value in (x, y, z):
                if not -0x8000 <= value <= 0x7FFF:
                    raise ValueError(
                        f"{path.rsplit('/', 1)[-1]}: a vertex is too far from bone {limb}"
                    )
            body += struct.pack("<BhhhB", limb, x, y, z, weight)
    header = bytearray(data[:count_offset])
    header[1] = 1  # IsCustom
    return bytes(header) + bytes(body) + data[modifications_end:]


__all__ = [
    "SKIN_VERTEX_SEGMENT",
    "parse_skin_limb",
    "percent_weights",
    "skin_limb_resource",
    "skin_vertex_records",
    "skin_vertex_weights",
]
