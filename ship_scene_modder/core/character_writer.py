"""Rebuild a character display list from edited triangles.

Every non-geometry command of the original list (render modes, texture loads,
runtime eye/mouth segment loads, markers, calls, matrix push/pop) is copied in
order. Each run of geometry commands (vertex loads, limb-matrix loads and
triangles) is a *section* that draws one material; it is regenerated from the
edited triangles assigned to it. Vertices go into a new vertex resource, so
other lists that share the original vertex array keep working.

Matrix handling follows the game's flexible skeletons: before a limb's list
runs, the limb's own matrix is loaded. A corner whose ``matrix`` is ``None``
uses that implicit matrix; any other value is a segment-0x0D limb matrix
address (``0x0D000000 + slot * 0x40 + 1``) loaded with ``G_MTX`` first.
"""

import math
import struct
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from .crc64 import crc64
from .f3d_parser import BIG_COMMANDS, DISPLAY_LIST_OFFSET, VERTEX_DATA_OFFSET, VERTEX_RECORD
from .uv_mapping import mode_key

VERTEX_BUFFER_SLOTS = 32
DYNAMIC_MATRIX_SEGMENT = 0x0D
MATRIX_SIZE = 0x40
G_MTX_LOAD_MODELVIEW = 0xDA380003
# 0x01: G_VTX from a runtime segment (skin meshes); 0x32: G_VTX from a vertex resource.
_GEOMETRY_OPCODES = frozenset({0x01, 0x32, 0x05, 0x06, 0x07})
_MATRIX_STACK_OPCODES = frozenset({0x36, 0xD8})

# New materials load an RGBA16 texture of this many texels at most (2 KB of
# texture memory). The real image is a full-colour replacement scaled onto it.
NEW_TEXTURE_TEXELS = 1024
NEW_MATERIAL_MARK = ("ship_new",)
# Colour = TEXEL0 * SHADE, alpha = TEXEL0 in the first cycle; the second cycle
# passes the result through.
NEW_MATERIAL_COMBINER = (
    (0xFC << 24) | (1 << 20) | (4 << 15) | (7 << 12) | (7 << 9) | (15 << 5) | 31,
    (15 << 28) | (15 << 24) | (7 << 21) | (7 << 18) | (7 << 15) | (7 << 12) | (1 << 9) | (7 << 3),
)


@dataclass(frozen=True)
class MaterialLook:
    """How a new material is drawn, besides its texture."""

    cutout: bool = False  # texels under half alpha are left out: hair cards, leaves, lace
    two_sided: bool = False  # back faces are drawn too, so a single card shows from behind
    soft_edges: bool = False  # with cutout: a second, blended pass fades the edges softly


PLAIN_LOOK = MaterialLook()

# Character parts are drawn with the game's opaque setup (SETUPDL_25: G_RM_FOG_SHADE_A,
# G_RM_AA_ZB_OPA_SURF2, back faces hidden). Each look changes a few of those bits for its
# triangles and sets them back afterwards.
CVG_X_ALPHA_BIT = 12  # coverage follows the texture's alpha: the engine's alpha test (cut-out)
Z_UPD_BIT = 5  # the triangles write their depth
BLEND_B2_SHIFT = 16  # second-cycle blender B input (2 bits)
G_BL_A_MEM = 1  # opaque: B = the memory alpha
G_BL_1MA = 0  # blended: B = 1 - the pixel's alpha
G_CULL_BACK = 0x400  # geometry-mode bit that hides back faces (F3DEX2)


def _set_other_mode_l(shift: int, length: int, value: int) -> bytes:
    """G_SETOTHERMODE_L: set ``length`` render-mode bits from ``shift`` to ``value``."""
    word0 = (0xE2 << 24) | ((32 - shift - length) << 8) | (length - 1)
    return struct.pack("<II", word0, value << shift)


def _geometry_mode(clear: int, set_bits: int) -> bytes:
    """G_GEOMETRYMODE: clear, then set, geometry-mode bits."""
    return struct.pack("<II", (0xD9 << 24) | (~clear & 0xFFFFFF), set_bits)


CUTOUT_ON = _set_other_mode_l(CVG_X_ALPHA_BIT, 1, 1)
CUTOUT_OFF = _set_other_mode_l(CVG_X_ALPHA_BIT, 1, 0)
# Blended over what is already drawn, without writing depth, so the fade never hides anything.
BLEND_ON = _set_other_mode_l(BLEND_B2_SHIFT, 2, G_BL_1MA) + _set_other_mode_l(Z_UPD_BIT, 1, 0)
BLEND_OFF = _set_other_mode_l(BLEND_B2_SHIFT, 2, G_BL_A_MEM) + _set_other_mode_l(Z_UPD_BIT, 1, 1)
BOTH_SIDES_ON = _geometry_mode(G_CULL_BACK, 0)
BOTH_SIDES_OFF = _geometry_mode(0, G_CULL_BACK)


def look_passes(look: MaterialLook) -> List[Tuple[bytes, bytes]]:
    """Each time a new material's triangles are drawn: (commands before, commands after).

    Soft edges take two passes, the way games draw hair: a cut-out pass draws
    the solid middle with its depth, then a blended pass over it adds the fade
    around the edges (on the middle it lands on the same colour, so it doesn't show).
    """
    sides_on, sides_off = (BOTH_SIDES_ON, BOTH_SIDES_OFF) if look.two_sided else (b"", b"")
    if not look.cutout:
        return [(sides_on, sides_off)]
    passes = [(CUTOUT_ON + sides_on, CUTOUT_OFF + sides_off)]
    if look.soft_edges:
        passes.append((BLEND_ON + sides_on, BLEND_OFF + sides_off))
    return passes


def limb_matrix_ref(slot: int) -> int:
    """Segment-0x0D address of a flexible skeleton's limb matrix slot."""
    return (DYNAMIC_MATRIX_SEGMENT << 24) + slot * MATRIX_SIZE + 1


def is_limb_matrix_ref(ref: Optional[int]) -> bool:
    return ref is not None and ref >> 24 == DYNAMIC_MATRIX_SEGMENT and bool(ref & 1)


@dataclass(frozen=True)
class Corner:
    position: Tuple[int, int, int]
    st: Tuple[int, int]
    rgba: Tuple[int, int, int, int]
    matrix: Optional[int] = None
    # Second bone (Artist Hub engine): (matrix slot, weight 1..255 out of 255, position in
    # that bone's rest space). The vertex is drawn at the mix of both bones' placements.
    blend: Optional[Tuple[int, int, Tuple[int, int, int]]] = None
    # Skin meshes: the Blender vertex this corner belongs to, so corners of different
    # vertices never share a record (their positions come from bone weights instead).
    tag: Optional[int] = None


@dataclass(frozen=True)
class Triangle:
    corners: Tuple[Corner, Corner, Corner]
    material: tuple
    # Byte offset of the original triangle command, used to keep a face in
    # the section it came from when several sections share its material.
    source_offset: Optional[int] = None


@dataclass
class Section:
    start: int
    end: int
    material: Optional[tuple] = None
    triangle_offsets: List[int] = field(default_factory=list)


@dataclass
class RebuildResult:
    display_list: bytes
    vertices: bytes
    vertex_count: int
    sections_used: int
    # True when new materials had to keep the part's own colour mixing (the
    # list never sets one, so it could not be put back afterwards).
    kept_combiner: bool = False
    # Blended vertices: (vertex record index, slot, weight, position) for blend_resource.
    blends: List[Tuple[int, int, int, Tuple[int, int, int]]] = field(default_factory=list)
    # The corner each vertex record was written for, in record order.
    record_corners: List["Corner"] = field(default_factory=list)


def material_key(material: dict, uv_mode) -> tuple:
    """Key that identifies the render state a parsed face was drawn with."""
    return (
        # The texture on a runtime segment is only a preview; the game picks it.
        material.get("texture_path") if material.get("segment") is None else None,
        material.get("palette_path"),
        material.get("palette_index", 0),
        bool(material.get("uses_vertex_colors", True)),
        material.get("segment"),
        mode_key(uv_mode) if uv_mode is not None else None,
    )


def virtual_texture_size(width: int, height: int) -> Tuple[int, int]:
    """Power-of-two size (at most NEW_TEXTURE_TEXELS texels) with the image's shape."""
    if width <= 0 or height <= 0:
        raise ValueError("Image has no pixels")
    ratio = max(-10, min(10, round(math.log2(width / height))))
    budget = int(math.log2(NEW_TEXTURE_TEXELS))
    width_bits = (budget + ratio) // 2
    height_bits = width_bits - ratio
    return 1 << max(width_bits, 0), 1 << max(height_bits, 0)


def new_material_mode(width: int, height: int) -> dict:
    """UV mode of a new material's virtual texture: repeat on both axes."""
    return {
        "scale": (0xFFFF, 0xFFFF),
        "shift": (0, 0),
        "origin": (0, 0),
        "tile_size": (width, height),
        "wrap": (0, 0),
        "mask": (int(math.log2(width)), int(math.log2(height))),
        "texgen": 0,
    }


def new_material_key(texture_path: str, uses_vertex_colors: bool) -> tuple:
    return (texture_path, None, 0, bool(uses_vertex_colors), None, NEW_MATERIAL_MARK)


def is_new_material(key) -> bool:
    return key is not None and len(key) == 6 and key[5] == NEW_MATERIAL_MARK


def _texture_load_commands(texture_path: str, width: int, height: int) -> bytes:
    """Load an RGBA16 texture into tile 0 (wrapping on both axes)."""
    texture_hash = crc64(texture_path)
    line = (width * 2 + 7) // 8
    dxt = (2048 + line - 1) // line
    mask_s, mask_t = int(math.log2(width)), int(math.log2(height))
    tile = (mask_t << 14) | (mask_s << 4)
    rgba16 = (0 << 21) | (2 << 19)
    return b"".join((
        struct.pack("<II", 0xE7 << 24, 0),
        struct.pack("<IIII", (0x20 << 24) | rgba16, 0, texture_hash >> 32, texture_hash & 0xFFFFFFFF),
        struct.pack("<II", (0xF5 << 24) | rgba16, (7 << 24) | tile),
        struct.pack("<II", 0xE6 << 24, 0),
        struct.pack("<II", 0xF3 << 24, (7 << 24) | ((width * height - 1) << 12) | dxt),
        struct.pack("<II", 0xE7 << 24, 0),
        struct.pack("<II", (0xF5 << 24) | rgba16 | (line << 9), tile),
        struct.pack("<II", 0xF2 << 24, (((width - 1) << 2) << 12) | ((height - 1) << 2)),
    ))


def _state_restore(data: bytes) -> Tuple[Optional[bytes], Optional[bytes], Optional[bytes]]:
    """The list's last texture load, combiner and G_TEXTURE commands (None if never set)."""
    texture = combiner = enable = None
    group = None
    for position, size, opcode, _word0, word1 in _commands(data):
        command = data[position:position + size]
        if opcode in (0x20, 0xFD):
            group = [command]
        elif _is_geometry(opcode, word1):
            group = None
        elif group is not None:
            group.append(command)
            if opcode == 0xF2:
                if any(part[3] in (0xF3, 0xF4) for part in group):
                    texture = b"".join(group)
                group = None
        if opcode == 0xFC:
            combiner = command
        elif opcode == 0xD7:
            enable = command
    return texture, combiner, enable


def _commands(data: bytes):
    position = DISPLAY_LIST_OFFSET
    while position + 8 <= len(data):
        word0, word1 = struct.unpack_from("<II", data, position)
        opcode = word0 >> 24
        size = 16 if opcode in BIG_COMMANDS else 8
        if position + size > len(data):
            raise ValueError(f"Truncated display-list command at 0x{position:X}")
        yield position, size, opcode, word0, word1
        if opcode == 0xDF:
            return
        position += size
    raise ValueError("Display list has no end command (0xDF)")


def _is_geometry(opcode: int, word1: int) -> bool:
    if opcode in _GEOMETRY_OPCODES:
        return True
    return opcode == 0xDA and is_limb_matrix_ref(word1)


def display_list_sections(data: bytes) -> List[Section]:
    """Split a list's own commands into geometry runs (called lists not followed)."""
    sections = []
    current = None
    for position, size, opcode, _word0, word1 in _commands(data):
        if _is_geometry(opcode, word1):
            if current is None:
                current = Section(position, position + size)
                sections.append(current)
            current.end = position + size
            if opcode in (0x05, 0x06, 0x07):
                current.triangle_offsets.append(position)
        else:
            current = None
    return sections


def original_triangles(
    scene_data: dict, display_list: str, own_matrix: Optional[int]
) -> List[Triangle]:
    """Triangles a parsed list draws itself, in the writer's terms.

    ``own_matrix`` (the list's implicit limb matrix address) is folded to
    ``None`` so an explicit reload of the implicit matrix compares equal.
    """
    vertices = scene_data["vertices"]
    materials = scene_data["materials"]
    uv_modes = scene_data.get("uv_modes") or []
    face_uv_modes = scene_data.get("face_uv_modes") or [None] * len(scene_data["faces"])
    refs = scene_data.get("face_vertex_matrix_refs") or [
        [None] * 3 for _ in scene_data["faces"]
    ]
    result = []
    for face, source, mode_index, face_refs in zip(
        scene_data["faces"], scene_data["face_src"], face_uv_modes, refs
    ):
        if source[0] != display_list:
            continue
        corners = []
        for vertex_index, ref in zip(face[:3], face_refs):
            vertex = vertices[vertex_index]
            matrix = ref if is_limb_matrix_ref(ref) and ref != own_matrix else None
            corners.append(Corner(
                (vertex[0], vertex[1], vertex[2]),
                (vertex[3], vertex[4]),
                (vertex[5], vertex[6], vertex[7], vertex[8]),
                matrix,
            ))
        mode = uv_modes[mode_index] if mode_index is not None else None
        result.append(Triangle(
            tuple(corners), material_key(materials[face[3]], mode), source[1]
        ))
    return result


def _section_materials(sections, triangles_by_offset):
    for section in sections:
        keys = {
            triangles_by_offset[offset]
            for offset in section.triangle_offsets
            if offset in triangles_by_offset
        }
        if len(keys) > 1:
            raise ValueError(
                f"Geometry run at 0x{section.start:X} draws more than one material"
            )
        section.material = next(iter(keys), None)


def _canonical(triangle: Triangle):
    corners = triangle.corners
    rotations = [corners[i:] + corners[:i] for i in range(3)]
    return (min(rotations, key=repr), triangle.material)


def triangles_equal(first: Sequence[Triangle], second: Sequence[Triangle]) -> bool:
    """True when both lists draw the same triangles (order and winding start ignored)."""
    if len(first) != len(second):
        return False
    return sorted(map(repr, map(_canonical, first))) == sorted(
        map(repr, map(_canonical, second))
    )


def _vertex_header(header: bytes) -> bytes:
    if len(header) < 0x40:
        raise ValueError("Vertex resource header must be 0x40 bytes")
    header = bytearray(header[:0x40])
    header[1] = 1  # IsCustom
    return bytes(header)


def rebuild_display_list(
    display_list: str,
    data: bytes,
    scene_data: dict,
    triangles: Sequence[Triangle],
    vertex_path: str,
    vertex_header: bytes,
    own_matrix: Optional[int],
    new_textures: Optional[Dict[str, Tuple[int, int]]] = None,
    vertex_segment: Optional[int] = None,
    new_texture_looks: Optional[Dict[str, MaterialLook]] = None,
) -> RebuildResult:
    """Return the rebuilt list and its new vertex resource.

    With ``vertex_segment`` the list loads its vertices from that runtime segment (a skin
    mesh's buffer, which the game fills) instead of from ``vertex_path``.

    ``scene_data`` is the parse that contains this list (it supplies each
    original section's material). Raises ``ValueError`` when a triangle's
    material has no section in this list, or when a corner needs a matrix the
    list cannot load.


    Triangles with a new material (``new_material_key``) are drawn at the end
    of the list with their texture from ``new_textures`` (path -> virtual
    width, height); the list's last texture, combiner and G_TEXTURE state are
    loaded again afterwards so whatever is drawn next is unaffected. A new
    material's ``new_texture_looks`` entry (default plain) can make it cut-out,
    two-sided or soft-edged (``look_passes``).
    """
    sections = display_list_sections(data)
    by_offset = {}
    for triangle in original_triangles(scene_data, display_list, own_matrix):
        by_offset[triangle.source_offset] = triangle.material
    _section_materials(sections, by_offset)

    assigned: Dict[int, List[Triangle]] = {index: [] for index in range(len(sections))}
    first_section_for = {}
    section_for_offset = {}
    for index, section in enumerate(sections):
        if section.material is not None:
            first_section_for.setdefault(section.material, index)
        for offset in section.triangle_offsets:
            section_for_offset[offset] = index
    missing = set()
    new_sections: Dict[str, List[Triangle]] = {}
    for triangle in triangles:
        if is_new_material(triangle.material):
            if triangle.material[0] not in (new_textures or {}):
                raise ValueError(f"No texture given for new material {triangle.material[0]}")
            new_sections.setdefault(triangle.material[0], []).append(triangle)
            continue
        index = section_for_offset.get(triangle.source_offset)
        if index is None or sections[index].material != triangle.material:
            index = first_section_for.get(triangle.material)
        if index is None:
            missing.add(triangle.material)
            continue
        assigned[index].append(triangle)
    if missing:
        names = sorted(
            str((key[0] or "untextured").rsplit("/", 1)[-1]) for key in missing
        )
        raise ValueError(
            f"{display_list.rsplit('/', 1)[-1]}: material(s) {', '.join(names)} "
            "are not drawn by this part; use a material the part already has"
        )

    vertex_records = []
    record_corners = []
    blends = []
    vertex_hash = crc64(vertex_path)
    output = bytearray(data[:DISPLAY_LIST_OFFSET])
    output[1] = 1  # IsCustom
    current_matrix: Optional[int] = None
    matrix_stack_seen = False
    sections_used = 0

    def emit_matrix(target: Optional[int]) -> None:
        nonlocal current_matrix
        if target == current_matrix:
            return
        if target is None:
            if own_matrix is None or matrix_stack_seen:
                raise ValueError(
                    f"{display_list.rsplit('/', 1)[-1]}: vertices weighted to other "
                    "bones cannot be mixed with this part's own vertices"
                )
            ref = own_matrix
        else:
            ref = target
        output.extend(struct.pack("<II", G_MTX_LOAD_MODELVIEW, ref))
        current_matrix = target

    def emit_section(section_triangles: Sequence[Triangle]) -> None:
        position = 0
        while position < len(section_triangles):
            slots: Dict[Corner, int] = {}
            batch = []
            while position < len(section_triangles):
                triangle = section_triangles[position]
                new = [corner for corner in dict.fromkeys(triangle.corners) if corner not in slots]
                if len(slots) + len(new) > VERTEX_BUFFER_SLOTS:
                    break
                for corner in new:
                    slots[corner] = -1
                batch.append(triangle)
                position += 1
            # Group by matrix, keeping first-use order inside each group.
            groups: Dict[Optional[int], List[Corner]] = {}
            for corner in slots:
                groups.setdefault(corner.matrix, []).append(corner)
            order = sorted(groups, key=lambda matrix: (matrix != current_matrix,))
            next_slot = 0
            for matrix in order:
                corners = groups[matrix]
                emit_matrix(matrix)
                first_record = len(vertex_records)
                for corner in corners:
                    slots[corner] = next_slot
                    next_slot += 1
                    if not all(-0x8000 <= value <= 0x7FFF for value in corner.position + corner.st):
                        raise ValueError(
                            f"{display_list.rsplit('/', 1)[-1]}: a vertex position or UV is "
                            "outside the game's 16-bit range"
                        )
                    if corner.blend is not None:
                        blend_slot, blend_weight, blend_position = corner.blend
                        if not all(-0x8000 <= value <= 0x7FFF for value in blend_position):
                            raise ValueError(
                                f"{display_list.rsplit('/', 1)[-1]}: a blended vertex is too "
                                "far from its second bone"
                            )
                        blends.append(
                            (len(vertex_records), blend_slot, blend_weight, blend_position)
                        )
                    vertex_records.append(VERTEX_RECORD.pack(
                        *corner.position, 0, *corner.st, *corner.rgba
                    ))
                    record_corners.append(corner)
                count = len(corners)
                first_slot = slots[corners[0]]
                load = (count << 12) | ((first_slot + count) << 1)
                if vertex_segment is not None:
                    output.extend(struct.pack(
                        "<II", (0x01 << 24) | load,
                        (vertex_segment << 24) | (first_record * VERTEX_RECORD.size) | 1,
                    ))
                    continue
                output.extend(struct.pack(
                    "<IIII",
                    (0x32 << 24) | load,
                    first_record * VERTEX_RECORD.size,
                    vertex_hash >> 32,
                    vertex_hash & 0xFFFFFFFF,
                ))
            tri_words = [
                (slots[a] * 2 << 16) | (slots[b] * 2 << 8) | (slots[c] * 2)
                for a, b, c in (triangle.corners for triangle in batch)
            ]
            for pair in range(0, len(tri_words) - 1, 2):
                output.extend(struct.pack(
                    "<II", (0x06 << 24) | tri_words[pair], tri_words[pair + 1]
                ))
            if len(tri_words) % 2:
                output.extend(struct.pack("<II", (0x05 << 24) | tri_words[-1], 0))

    kept_combiner = False

    def emit_new_materials() -> None:
        nonlocal kept_combiner
        texture, combiner, enable = _state_restore(data)
        name = display_list.rsplit("/", 1)[-1]
        if texture is None:
            raise ValueError(
                f"{name} doesn't load its own textures, so a new material there would change "
                "how the next parts are drawn. Put the new material on a part that has its "
                "own textures (for example the torso)"
            )
        if combiner is not None:
            output.extend(struct.pack("<II", *NEW_MATERIAL_COMBINER))
        else:
            kept_combiner = True
        if enable is not None:
            output.extend(struct.pack("<II", 0xD7000002, 0xFFFFFFFF))
        for texture_path, section_triangles in new_sections.items():
            width, height = new_textures[texture_path]
            output.extend(_texture_load_commands(texture_path, width, height))
            look = (new_texture_looks or {}).get(texture_path, PLAIN_LOOK)
            for before, after in look_passes(look):
                output.extend(before)
                emit_section(section_triangles)
                output.extend(after)
        output.extend(texture)
        if combiner is not None:
            output.extend(combiner)
        if enable is not None:
            output.extend(enable)

    section_index = 0
    for position, size, opcode, _word0, word1 in _commands(data):
        if opcode == 0xDF and new_sections:
            emit_new_materials()
            sections_used += len(new_sections)
        if section_index < len(sections) and position == sections[section_index].start:
            if assigned[section_index]:
                emit_section(assigned[section_index])
                sections_used += 1
            section_index += 1
        if _is_geometry(opcode, word1):
            continue
        if opcode in _MATRIX_STACK_OPCODES:
            # A pushed or popped matrix becomes the implicit matrix from here on.
            matrix_stack_seen = True
            current_matrix = None
        output.extend(data[position:position + size])

    if len(vertex_records) > 0xFFFF:
        raise ValueError(f"{display_list.rsplit('/', 1)[-1]}: too many vertices")
    vertices = (
        _vertex_header(vertex_header)
        + struct.pack("<II", 0x19, len(vertex_records))
        + b"".join(vertex_records)
    )
    assert len(vertices) == VERTEX_DATA_OFFSET + VERTEX_RECORD.size * len(vertex_records)
    return RebuildResult(
        bytes(output), vertices, len(vertex_records), sections_used, kept_combiner, blends,
        record_corners,
    )


BLEND_MAGIC = b"XBL1"
BLEND_RECORD = struct.Struct("<HHBx3h")


def blend_data(blends_by_vertex_path: Dict[str, Sequence[tuple]]) -> bytes:
    """Payload of ``<skeleton>_blend``: the blended vertices of each rewritten vertex resource.

    "XBL1", u32 resource count; per resource: u32-prefixed vertex resource path, u32 entry
    count, then per entry u16 vertex index, u16 matrix slot of the second bone, u8 weight of
    the second bone (out of 255), pad, s16 position[3] in that bone's rest space."""
    data = bytearray(BLEND_MAGIC + struct.pack("<I", len(blends_by_vertex_path)))
    for path, entries in sorted(blends_by_vertex_path.items()):
        encoded = path.encode("utf-8")
        data += struct.pack("<I", len(encoded)) + encoded + struct.pack("<I", len(entries))
        for index, slot, weight, position in entries:
            data += BLEND_RECORD.pack(index, slot, weight, *position)
    return bytes(data)


def vertex_resource_path(display_list: str) -> str:
    """Path of the new vertex resource written for a rebuilt list.

    Named ``shipVtx_<hash>`` so parsers that find vertex arrays by ``Vtx_``
    see it, and nothing mistakes it for a display list.
    """
    folder, _name = display_list.rsplit("/", 1)
    return f"{folder}/shipVtx_{crc64(display_list):016X}"


def mark_custom(resource: bytes) -> bytes:
    """Return a resource with the OTR header's IsCustom byte set."""
    data = bytearray(resource)
    if len(data) < 0x40:
        raise ValueError("Resource is shorter than its 0x40-byte header")
    data[1] = 1
    return bytes(data)


__all__ = [
    "Corner",
    "RebuildResult",
    "Section",
    "Triangle",
    "display_list_sections",
    "is_new_material",
    "new_material_key",
    "new_material_mode",
    "virtual_texture_size",
    "is_limb_matrix_ref",
    "limb_matrix_ref",
    "mark_custom",
    "material_key",
    "original_triangles",
    "rebuild_display_list",
    "triangles_equal",
    "vertex_resource_path",
]
