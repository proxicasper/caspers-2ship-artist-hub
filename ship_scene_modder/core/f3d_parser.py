"""Pure-Python Fast3D scene display-list parser with triangle provenance."""

import collections
import struct
from collections.abc import Mapping
from typing import Any, Dict, Iterable, Optional, Tuple

from .crc64 import crc64
from .segment_textures import SEGMENT_TEXTURES
from .uv_mapping import TEXGEN_LINEAR, TEXGEN_NONE, TEXGEN_SPHERE, make_mode, mode_key


BIG_COMMANDS = frozenset({0x20, 0x31, 0x32, 0x33, 0x35, 0x36, 0x42})
CALL_COMMANDS = frozenset({0x31, 0x35})
STANDARD_COMMANDS = frozenset({
    0x00, 0x03, 0x05, 0x06, 0x07, 0x2A, 0xB6, 0xB7, 0xD7, 0xD8, 0xD9, 0xDA, 0xDB, 0xDE,
    0xE2, 0xE3, 0xE6, 0xE7, 0xE8, 0xE9, 0xF0, 0xF2, 0xF3, 0xF4,
    0xF5, 0xF7, 0xF8, 0xF9, 0xFA, 0xFB, 0xFC, 0xFD,
    0x3D,  # G_DL_INDEX: calls a runtime segment list; nothing to parse
})
TEXTURE_TAG = b"XETO"
# Runtime texture segments: the game points these at one of several textures
# (expressions) each frame. Defaults are picked by name from the same object.
SEGMENT_TEXTURE_HINTS = {
    0x08: (("eye",), ("open",)),
    0x09: (("mouth",), ("closed",)),
}
DISPLAY_LIST_OFFSET = 0x48
VERTEX_DATA_OFFSET = 0x48
VERTEX_RECORD = struct.Struct("<hhhHhhBBBB")


def _archive_names(archive: Any) -> Iterable[str]:
    if isinstance(archive, Mapping):
        return archive.keys()
    return archive.names


def _read_entry(archive: Any, name: str) -> Optional[bytes]:
    if isinstance(archive, Mapping):
        return archive.get(name)
    return archive.read_entry(name)


def _is_texture_resource(name: str, data: Optional[bytes] = None) -> bool:
    basename = name.rsplit("/", 1)[-1].lower()
    if "tex_" in basename or "tlut" in basename:
        return True
    return data is not None and data[4:8] == TEXTURE_TAG


def segment_texture_candidates(
    names: Iterable[str], segment: int, read=None
) -> list:
    """Return the object's textures a runtime segment can show, default first.

    Segment 0x08 holds eye textures and 0x09 mouth textures (expressions);
    the default is the one named Open (eyes) or Closed (mouth). Textures whose names
    don't say it come from SEGMENT_TEXTURES.
    """
    names = list(names)
    folders = {}
    for name in names:
        folders.setdefault(name.rpartition("/")[0], set()).add(name)
    for folder, inside in folders.items():
        known = SEGMENT_TEXTURES.get(folder.rpartition("/")[2], {}).get(segment, ())
        found = [f"{folder}/{texture}" for texture in known if f"{folder}/{texture}" in inside]
        if found:
            return found
    hints = SEGMENT_TEXTURE_HINTS.get(segment)
    if hints is None:
        return []
    words, preferred = hints
    found = []
    for name in names:
        basename = name.rsplit("/", 1)[-1].lower()
        if "tlut" in basename or not any(word in basename for word in words):
            continue
        if read is not None:
            data = read(name)
            if data is None or data[4:8] != TEXTURE_TAG:
                continue
        elif not basename.endswith("tex") and "tex_" not in basename:
            continue
        found.append(name)
    found.sort(key=lambda name: (
        not any(word in name.rsplit("/", 1)[-1].lower() for word in preferred),
        "half" in name.rsplit("/", 1)[-1].lower(),
        name,
    ))
    return found


def _is_palette_resource(name: str) -> bool:
    return "tlut" in name.rsplit("/", 1)[-1].lower()


def parse_scene(
    archive: Any,
    scene: str,
    *,
    resource_folder: str = "scenes/nonmq",
    display_lists: Optional[Iterable[str]] = None,
    merge_identical_roots: bool = False,
    segment_vertices: Optional[Dict[int, Tuple[str, list]]] = None,
    follow_folders: Iterable[str] = (),
) -> Dict[str, Any]:
    """Parse a scene or object resource group and retain source command offsets.

    The archive may be an ``O2RArchive`` or a mapping of resource paths to bytes.
    ``resource_folder`` selects ``scenes/nonmq`` or ``objects``; ``display_lists``
    optionally limits parsing to selected root lists.

    With ``merge_identical_roots``, root lists that are byte-for-byte copies of an earlier
    root (alternate room setups, an object's day and night lists) are not walked again;
    ``twin_lists`` maps each walked root to its copies so a writer can keep them in step.

    ``segment_vertices`` maps a runtime segment to ``(name, records)``: vertex records the
    game builds while playing (a skin mesh's segment 8). G_VTX loads from that segment read
    them, and they are listed after the archive's vertex arrays under ``name``.

    ``follow_folders`` (such as ``("objects/gameplay_keep/",)``) lets the walk enter lists
    in those shared folders that this group's lists call (Link's Kokiri Sword); their
    vertex arrays are read when first loaded and listed after the others.
    """
    follow_prefixes = tuple(follow_folders)
    prefix = f"{resource_folder}/{scene}/"
    selected_display_lists = (
        None if display_lists is None else sorted(set(display_lists))
    )
    names = list(_archive_names(archive))
    scene_names = [name for name in names if name.startswith(prefix)]
    if not scene_names:
        raise ValueError(f"No resources found for scene {scene!r}")

    by_hash = {crc64(name): name for name in names}
    vertex_names = sorted(name for name in scene_names if "Vtx_" in name)
    vertex_arrays: Dict[str, list] = {}
    vertex_bases: Dict[str, int] = {}
    vertex_files = []
    vertex_count = 0

    def add_vertex_array(name: str) -> None:
        nonlocal vertex_count
        data = _read_entry(archive, name)
        if data is None or len(data) < VERTEX_DATA_OFFSET:
            raise ValueError(f"Truncated vertex resource: {name}")
        asset_type, count = struct.unpack_from("<II", data, 0x40)
        expected_size = VERTEX_DATA_OFFSET + VERTEX_RECORD.size * count
        if asset_type != 0x19 or len(data) != expected_size:
            raise ValueError(f"Unexpected vertex resource layout: {name}")
        records = [
            VERTEX_RECORD.unpack_from(data, VERTEX_DATA_OFFSET + VERTEX_RECORD.size * i)
            for i in range(count)
        ]
        vertex_arrays[name] = records
        vertex_bases[name] = vertex_count
        vertex_files.append([name, vertex_count, count])
        vertex_count += count

    for name in vertex_names:
        add_vertex_array(name)
    segment_arrays: Dict[int, str] = {}
    for segment, (name, records) in sorted((segment_vertices or {}).items()):
        vertex_arrays[name] = [tuple(record) for record in records]
        vertex_bases[name] = vertex_count
        vertex_files.append([name, vertex_count, len(records)])
        vertex_count += len(records)
        vertex_names.append(name)
        segment_arrays[segment] = name

    texture_info: Dict[str, Tuple[int, int, int]] = {}
    for name in scene_names:
        if not _is_texture_resource(name):
            continue
        data = _read_entry(archive, name)
        if data is None or len(data) < 0x50:
            raise ValueError(f"Truncated texture resource: {name}")
        texture_type, width, height, _ = struct.unpack_from("<IIII", data, 0x40)
        texture_info[name] = (texture_type, width, height)

    def resolve_texture_info(name: str) -> Optional[Tuple[int, int, int]]:
        if name in texture_info:
            return texture_info[name]
        data = _read_entry(archive, name)
        if data is None:
            return None
        if not _is_texture_resource(name, data):
            return None
        if len(data) < 0x50:
            raise ValueError(f"Truncated texture resource: {name}")
        texture_type, width, height, size = struct.unpack_from("<IIII", data, 0x40)
        if (
            texture_type not in range(1, 10)
            or width <= 0
            or height <= 0
            or size > len(data) - 0x50
        ):
            raise ValueError(f"Invalid texture resource: {name}")
        texture_info[name] = (texture_type, width, height)
        return texture_info[name]

    display_names = {
        name for name in scene_names
        if (
            "DL_" in name
            or (resource_folder == "objects" and name.rsplit("/", 1)[-1].endswith("DL"))
        )
        and not name.endswith("Mtx_000000")
    }
    if selected_display_lists is not None:
        display_names.update(
            name for name in selected_display_lists
            if name.startswith(prefix) or (follow_prefixes and name.startswith(follow_prefixes))
        )
    display_names = sorted(display_names)
    display_data = {}
    for name in display_names:
        data = _read_entry(archive, name)
        if data is None or len(data) < DISPLAY_LIST_OFFSET:
            raise ValueError(f"Truncated display-list resource: {name}")
        display_data[name] = data

    called_hashes = set()
    for data in display_data.values():
        pos = DISPLAY_LIST_OFFSET
        while pos + 8 <= len(data):
            opcode = struct.unpack_from("<I", data, pos)[0] >> 24
            if opcode == 0xDF:
                break
            if opcode in BIG_COMMANDS:
                if pos + 16 > len(data):
                    break
                if opcode in CALL_COMMANDS:
                    word2, word3 = struct.unpack_from("<II", data, pos + 8)
                    called_hashes.add((word2 << 32) | word3)
                pos += 16
            else:
                pos += 8
    roots = [name for name in display_names if crc64(name) not in called_hashes]
    if selected_display_lists is not None:
        selected = selected_display_lists
        unknown = [name for name in selected if name not in display_data]
        if unknown:
            raise ValueError(f"Display lists are outside {prefix!r}: {unknown[:3]}")
        roots = selected

    twin_lists: Dict[str, list] = {}
    if merge_identical_roots:
        first_root_by_payload: Dict[bytes, str] = {}
        kept_roots = []
        for root in roots:
            payload = display_data[root][0x40:]
            if payload in first_root_by_payload:
                twin_lists.setdefault(first_root_by_payload[payload], []).append(root)
            else:
                first_root_by_payload[payload] = root
                kept_roots.append(root)
        roots = kept_roots

    texture_state: Dict[str, Any] = {"texture": None, "palette": None, "segment": None}
    segment_defaults: Dict[int, Optional[str]] = {}
    segment_choices: Dict[int, list] = {}

    def segment_default(segment: int) -> Optional[str]:
        if segment not in segment_defaults:
            candidates = segment_texture_candidates(
                scene_names, segment, lambda name: _read_entry(archive, name)
            )
            usable = [name for name in candidates if resolve_texture_info(name) is not None]
            segment_defaults[segment] = usable[0] if usable else None
            segment_choices[segment] = usable
        return segment_defaults[segment]

    resource_state: Dict[str, Optional[str]] = {"pending_palette": None}
    tile_palette_indices = [0] * 8

    def default_tile():
        return {"cms": 0, "cmt": 0, "masks": 0, "maskt": 0, "shifts": 0, "shiftt": 0,
                "uls": 0, "ult": 0, "lrs": 0, "lrt": 0}

    tiles = [default_tile() for _ in range(8)]
    texture_scale = [0xFFFF, 0xFFFF]
    render_tile = [0]
    uv_mode_indices: Dict[tuple, int] = {}
    uv_modes = []
    face_uv_modes = []
    material_indices: Dict[tuple, int] = {}
    materials = []
    faces = []
    face_src = []
    face_vertex_matrix_refs = []
    vertex_buffer = {}
    expanded = set()
    problems = collections.Counter()
    unknown_ops = collections.Counter()
    unknown_examples = {}
    external = collections.Counter()
    repeated_calls = 0
    current_source = [None, 0, 0]
    root_final = {}
    root_final_palette_indices = {}
    geometry_mode = 0
    current_matrix_ref: Optional[int] = None

    def material_index(
        texture: Optional[str],
        palette: Optional[str],
        palette_index: int,
        uses_vertex_colors: bool,
        segment: Optional[int] = None,
    ) -> int:
        key = (texture, palette, palette_index, uses_vertex_colors, segment)
        if key not in material_indices:
            material_indices[key] = len(materials)
            if texture is None:
                materials.append({
                    "texture": None, "palette": None, "texture_path": None,
                    "palette_path": None, "type": None,
                    "w": 0, "h": 0, "png": None, "palette_index": 0,
                    "uses_vertex_colors": uses_vertex_colors,
                    "segment": segment,
                })
            else:
                texture_type, width, height = texture_info[texture]
                texture_base = texture.rsplit("/", 1)[-1]
                palette_base = palette.rsplit("/", 1)[-1] if palette else None
                png_name = None
                if texture_type in (3, 4):
                    if palette_base is not None:
                        palette_suffix = palette_base.rsplit("_", 1)[-1]
                        png_name = f"{texture_base}__pal{palette_suffix}.png"
                else:
                    png_name = texture_base + ".png"
                materials.append({
                    "texture": texture_base,
                    "palette": palette_base,
                    "texture_path": texture,
                    "palette_path": palette,
                    "type": texture_type,
                    "w": width,
                    "h": height,
                    "png": png_name,
                    "palette_index": palette_index,
                    "uses_vertex_colors": uses_vertex_colors,
                    "segment": segment,
                })
        return material_indices[key]

    def add_triangle(a: int, b: int, c: int) -> None:
        indices = []
        for slot in (a // 2, b // 2, c // 2):
            loaded = vertex_buffer.get(slot)
            if loaded is None:
                problems["triangle uses an unloaded buffer slot"] += 1
                return
            indices.append(vertex_bases[loaded[0]] + loaded[1])
        matrix_refs = [
            vertex_buffer[slot // 2][2] for slot in (a, b, c)
        ]

        texture = texture_state["texture"]
        palette = texture_state["palette"]
        texture_type = texture_info[texture][0] if texture is not None else None
        if texture_type not in (3, 4):
            palette = None
        if texture_type in (3, 4) and palette is None:
            problems["palette texture drawn with no palette loaded"] += 1
        palette_index = tile_palette_indices[0] if texture_type == 3 else 0
        uses_vertex_colors = not (geometry_mode & 0x00020000)
        texgen = TEXGEN_NONE
        if geometry_mode & 0x00020000 and geometry_mode & 0x00040000:
            texgen = TEXGEN_LINEAR if geometry_mode & 0x00080000 else TEXGEN_SPHERE
        mode = make_mode(texture_scale, tiles[render_tile[0]], texgen)
        key = mode_key(mode)
        if key not in uv_mode_indices:
            uv_mode_indices[key] = len(uv_modes)
            uv_modes.append(mode)
        face_uv_modes.append(uv_mode_indices[key])
        faces.append([
            indices[0], indices[1], indices[2],
            material_index(
                texture, palette, palette_index, uses_vertex_colors,
                texture_state["segment"],
            ),
        ])
        face_src.append(list(current_source))
        face_vertex_matrix_refs.append(matrix_refs)

    def walk(name: str, depth: int) -> None:
        nonlocal current_matrix_ref, geometry_mode, repeated_calls
        if depth > 16:
            problems["call depth over 16"] += 1
            return
        data = display_data[name]
        pos = DISPLAY_LIST_OFFSET
        while pos + 8 <= len(data):
            word0, word1 = struct.unpack_from("<II", data, pos)
            opcode = word0 >> 24
            if opcode == 0xDF:
                return
            if opcode == 0x01:
                # G_VTX from a runtime segment (skin meshes); other sources are unknown.
                count = (word0 >> 12) & 0xFF
                first_slot = ((word0 >> 1) & 0x7F) - count
                array = segment_arrays.get((word1 >> 24) & 0x0F)
                offset = word1 & 0x00FFFFFE
                if array is None:
                    unknown_ops[opcode] += 1
                    unknown_examples.setdefault(opcode, f"{name.rsplit('/', 1)[-1]} @0x{pos:X}")
                    return
                if first_slot < 0 or offset % 16 or offset // 16 + count > len(vertex_arrays[array]):
                    problems["vertex load out of range"] += 1
                else:
                    for k in range(count):
                        vertex_buffer[first_slot + k] = (array, offset // 16 + k, current_matrix_ref)
                pos += 8
                continue
            if opcode in BIG_COMMANDS:
                if pos + 16 > len(data):
                    problems["truncated 16-byte command"] += 1
                    return
                word2, word3 = struct.unpack_from("<II", data, pos + 8)
                target_hash = (word2 << 32) | word3
                if opcode == 0x32:
                    count = (word0 >> 12) & 0xFF
                    first_slot = ((word0 >> 1) & 0x7F) - count
                    vertex_name = by_hash.get(target_hash)
                    if (
                        vertex_name is not None
                        and vertex_name not in vertex_arrays
                        and vertex_name.startswith(follow_prefixes or ("\0",))
                    ):
                        add_vertex_array(vertex_name)
                        vertex_names.append(vertex_name)
                    if vertex_name is None or vertex_name not in vertex_arrays:
                        problems["vertex hash not among this scene's vertex arrays"] += 1
                    elif first_slot < 0 or word1 % 16 or word1 // 16 + count > len(vertex_arrays[vertex_name]):
                        problems["vertex load out of range"] += 1
                    else:
                        for k in range(count):
                            vertex_buffer[first_slot + k] = (
                                vertex_name,
                                word1 // 16 + k,
                                current_matrix_ref,
                            )
                elif opcode in CALL_COMMANDS:
                    target = by_hash.get(target_hash)
                    if (
                        target is not None
                        and target not in display_data
                        and target.startswith(follow_prefixes or ("\0",))
                    ):
                        followed = _read_entry(archive, target)
                        if followed is not None and len(followed) >= DISPLAY_LIST_OFFSET:
                            display_data[target] = followed
                    if target is None:
                        problems["call hash not found in archive"] += 1
                    elif target in display_data:
                        if target in expanded:
                            repeated_calls += 1
                        else:
                            expanded.add(target)
                            walk(target, depth + 1)
                    else:
                        external[target.rsplit("/", 1)[0]] += 1
                elif opcode == 0x20:
                    target = by_hash.get(target_hash)
                    if target is None:
                        problems["texture hash not found in archive"] += 1
                    elif resolve_texture_info(target) is not None:
                        if _is_palette_resource(target):
                            resource_state["pending_palette"] = target
                        else:
                            texture_state["texture"] = target
                            texture_state["segment"] = None
                    else:
                        problems["texture or palette outside this scene"] += 1
                        external[target.rsplit("/", 1)[0]] += 1
                pos += 16
                continue
            if opcode in STANDARD_COMMANDS:
                if opcode == 0xD9:
                    geometry_mode = (
                        geometry_mode & (word0 & 0x00FFFFFF)
                    ) | word1
                elif opcode == 0xB6:
                    geometry_mode &= ~word1
                elif opcode == 0xB7:
                    geometry_mode |= word1
                elif opcode == 0xF5:
                    tile = (word1 >> 24) & 0x7
                    tile_palette_indices[tile] = (word1 >> 20) & 0xF
                    tiles[tile].update(
                        cmt=(word1 >> 18) & 0x3, maskt=(word1 >> 14) & 0xF,
                        shiftt=(word1 >> 10) & 0xF, cms=(word1 >> 8) & 0x3,
                        masks=(word1 >> 4) & 0xF, shifts=word1 & 0xF,
                    )
                elif opcode == 0xF2:
                    tile = (word1 >> 24) & 0x7
                    tiles[tile].update(
                        uls=(word0 >> 12) & 0xFFF, ult=word0 & 0xFFF,
                        lrs=(word1 >> 12) & 0xFFF, lrt=word1 & 0xFFF,
                    )
                elif opcode == 0xD7:
                    texture_scale[:] = [word1 >> 16, word1 & 0xFFFF]
                    render_tile[0] = (word0 >> 8) & 0x7
                elif opcode == 0xF0:
                    pending_palette = resource_state["pending_palette"]
                    if pending_palette is not None:
                        texture_state["palette"] = pending_palette
                        resource_state["pending_palette"] = None
                elif opcode == 0xFD:
                    # G_SETTIMG with a segment address: a runtime-swapped texture.
                    segment = (word1 >> 24) & 0x0F
                    texture_state["texture"] = segment_default(segment)
                    texture_state["segment"] = segment
                elif opcode == 0xDA:
                    current_matrix_ref = word1
                elif opcode == 0x05:
                    current_source[:] = [name, pos, 0]
                    add_triangle((word0 >> 16) & 0xFF, (word0 >> 8) & 0xFF, word0 & 0xFF)
                elif opcode in (0x06, 0x07):
                    current_source[:] = [name, pos, 0]
                    add_triangle((word0 >> 16) & 0xFF, (word0 >> 8) & 0xFF, word0 & 0xFF)
                    current_source[:] = [name, pos, 1]
                    add_triangle((word1 >> 16) & 0xFF, (word1 >> 8) & 0xFF, word1 & 0xFF)
                # 0xDA (G_MTX) is a standard 8-byte command, not a 16-byte resource reference.
                # Continue after object-local 0x2A/0xDE commands; their targets are not OTR path hashes.
                pos += 8
                continue
            unknown_ops[opcode] += 1
            unknown_examples.setdefault(opcode, f"{name.rsplit('/', 1)[-1]} @0x{pos:X}")
            return

    for root in roots:
        expanded.add(root)
        vertex_buffer.clear()
        texture_state["texture"] = texture_state["palette"] = None
        texture_state["segment"] = None
        resource_state["pending_palette"] = None
        tile_palette_indices[:] = [0] * 8
        tiles[:] = [default_tile() for _ in range(8)]
        texture_scale[:] = [0xFFFF, 0xFFFF]
        render_tile[0] = 0
        geometry_mode = 0
        current_matrix_ref = None
        walk(root, 0)
        root_final[root] = [texture_state["texture"], texture_state["palette"]]
        root_final_palette_indices[root] = tile_palette_indices[0]

    flat_vertices = []
    for name in vertex_names:
        for vertex in vertex_arrays[name]:
            flat_vertices.append([
                vertex[0], vertex[1], vertex[2], vertex[4], vertex[5],
                vertex[6], vertex[7], vertex[8], vertex[9],
            ])

    used_textures = {item["texture"] for item in materials if item["texture"]}
    unused_textures = sorted(
        name.rsplit("/", 1)[-1][-6:]
        for name in texture_info
        if "Tex_" in name and name.rsplit("/", 1)[-1] not in used_textures
    )
    return {
        "scene": scene,
        "resource_folder": resource_folder,
        # True when only some root lists were parsed (a room or a single mesh).
        "partial": selected_display_lists is not None,
        # Walked root -> byte-identical copies that were not walked (merge_identical_roots).
        "twin_lists": twin_lists,
        "vertex_files": vertex_files,
        "vertices": flat_vertices,
        "faces": faces,
        "materials": materials,
        "face_src": face_src,
        "uv_modes": uv_modes,
        "face_uv_modes": face_uv_modes,
        "face_vertex_matrix_refs": face_vertex_matrix_refs,
        # Runtime segment -> textures it can show (expressions), default first.
        "segment_textures": segment_choices,
        "root_final": root_final,
        "root_final_palette_indices": root_final_palette_indices,
        "diagnostics": {
            "problems": dict(problems),
            "unknown_ops": dict(unknown_ops),
            "unknown_examples": unknown_examples,
            "external_references": dict(external),
            "repeat_calls": repeated_calls,
            "unused_textures": unused_textures,
        },
    }


__all__ = [
    "BIG_COMMANDS",
    "CALL_COMMANDS",
    "STANDARD_COMMANDS",
    "parse_scene",
    "segment_texture_candidates",
]
