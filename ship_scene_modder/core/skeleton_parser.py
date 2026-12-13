"""Parser for binary 2Ship Skeleton and SkeletonLimb resources."""

import struct
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Optional

from .tpose_retarget import Limb, upright_score


OTR_HEADER_SIZE = 0x40
SKELETON_MAGIC = b"LKSO"
SKELETON_LIMB_MAGIC = b"BLSO"
ANIMATION_MAGIC = b"MNAO"
PLAYER_ANIMATION_DATA_MAGIC = b"MAPO"
NO_LIMB_INDEX = 0xFF
LIMB_STANDARD = 1
LIMB_LOD = 2
LIMB_SKIN = 3
# Skin limb segment types: an animated (weighted) mesh, or a plain display list.
SKIN_ANIMATED = 4
SKIN_DISPLAY_LIST = 11
ANIMATION_LINK = 1


@dataclass(frozen=True)
class SkinModification:
    """One position of a skin mesh, shared by several vertex records.

    The game places it at the sum of ``weight / 100 * (limb matrix @ offset)`` over
    ``transforms`` = ((limb, (x, y, z), weight), ...); normals turn with the limb of
    ``transforms[main]``. ``vertices`` = ((index, s, t, nx, ny, nz, alpha), ...) into the
    limb's vertex buffer."""
    main: int
    vertices: tuple[tuple[int, int, int, int, int, int, int], ...]
    transforms: tuple[tuple[int, tuple[int, int, int], int], ...]


@dataclass(frozen=True)
class SkinData:
    """An animated skin limb: a vertex buffer the game fills each frame (segment 8)."""
    vertex_count: int
    modifications: tuple[SkinModification, ...]
    display_list: str


@dataclass(frozen=True)
class SkeletonLimb:
    resource_path: str
    limb_type: int
    translation: tuple[int, int, int]
    child_index: int
    sibling_index: int
    display_lists: tuple[str, ...]
    # Byte offset of the <hhh> joint translation in the limb resource (header included).
    translation_offset: int = -1
    # Skin limbs (Epona): their weighted mesh, if this limb has one.
    skin: Optional[SkinData] = None


@dataclass(frozen=True)
class Skeleton:
    resource_path: str
    skeleton_type: int
    limb_type: int
    limbs: tuple[SkeletonLimb, ...]
    parents: tuple[Optional[int], ...]
    display_list_count: int = 0
    draw_order: tuple[int, ...] = ()
    # Rest pose from animation frame 0: (root_translation, limb_rotations...)
    # Each rotation is (x, y, z) in radians, matching game's jointTable order
    rest_pose: tuple[tuple[float, float, float], ...] = ()


@dataclass(frozen=True)
class SkeletonAnimationFrame:
    resource_path: str
    data_path: str
    frame_index: int
    frame_count: int
    root_translation: tuple[int, int, int]
    rotations: tuple[tuple[int, int, int], ...]


class _Reader:
    def __init__(self, data: bytes, resource_path: str):
        self.data = data
        self.resource_path = resource_path
        self.offset = 0

    @property
    def remaining(self) -> int:
        return len(self.data) - self.offset

    def unpack(self, format_string: str):
        record = struct.Struct(format_string)
        if record.size > self.remaining:
            raise ValueError(
                f"Truncated skeleton resource {self.resource_path} at "
                f"0x{self.offset:X} (need {record.size} bytes)"
            )
        values = record.unpack_from(self.data, self.offset)
        self.offset += record.size
        return values

    def read_string(self) -> str:
        (length,) = self.unpack("<i")
        if length < 0 or length > self.remaining:
            raise ValueError(
                f"Invalid string length {length} in skeleton resource {self.resource_path}"
            )
        raw = self.data[self.offset:self.offset + length]
        self.offset += length
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError(
                f"Non-UTF-8 resource path in skeleton resource {self.resource_path}"
            ) from exc

    def skip(self, length: int) -> None:
        if length < 0 or length > self.remaining:
            raise ValueError(
                f"Truncated skeleton resource {self.resource_path} at "
                f"0x{self.offset:X} (need {length} bytes)"
            )
        self.offset += length


def _names(archive: Any):
    return archive.keys() if isinstance(archive, Mapping) else archive.names


def _read_entry(archive: Any, resource_path: str):
    if isinstance(archive, Mapping):
        return archive.get(resource_path)
    return archive.read_entry(resource_path)


def _resource_payload(data: bytes, expected_magic: bytes, resource_path: str) -> bytes:
    if len(data) < OTR_HEADER_SIZE or data[4:8] != expected_magic:
        raise ValueError(f"Invalid {expected_magic.decode('ascii')} resource: {resource_path}")
    return data[OTR_HEADER_SIZE:]


def _resolve_resource_path(path: str, object_prefix: str) -> str:
    path = path.removeprefix("__OTR__")
    if not path or path.rsplit("/", 1)[-1] == "gEmptyDL":
        return ""
    if "/" not in path:
        return object_prefix + path
    return path


def _parse_limb(archive: Any, path: str, object_prefix: str) -> SkeletonLimb:
    data = _read_entry(archive, path)
    if data is None:
        raise ValueError(f"Missing skeleton limb resource: {path}")
    reader = _Reader(_resource_payload(data, SKELETON_LIMB_MAGIC, path), path)
    limb_type, skin_segment_type = reader.unpack("<BB")
    if limb_type not in (LIMB_STANDARD, LIMB_LOD, LIMB_SKIN):
        raise ValueError(
            f"Unsupported limb type {limb_type} in {path}; only Standard, LOD and skin "
            "limbs are supported"
        )

    skin_display_list = _resolve_resource_path(reader.read_string(), object_prefix)
    (skin_vertex_count,) = reader.unpack("<H")
    (modification_count,) = reader.unpack("<I")
    modifications = []
    for _ in range(modification_count):
        (main,) = reader.unpack("<H")
        (vertex_count,) = reader.unpack("<i")
        if vertex_count < 0:
            raise ValueError(f"Invalid skin vertex count in skeleton limb {path}")
        vertices = tuple(reader.unpack("<hhhbbbB") for _ in range(vertex_count))
        (transformation_count,) = reader.unpack("<i")
        if transformation_count < 0:
            raise ValueError(f"Invalid skin transformation count in skeleton limb {path}")
        transforms = []
        for _ in range(transformation_count):
            limb, x, y, z, weight = reader.unpack("<BhhhB")
            transforms.append((limb, (x, y, z), weight))
        if transforms and not 0 <= main < len(transforms):
            raise ValueError(f"Invalid skin main transformation in skeleton limb {path}")
        modifications.append(SkinModification(main, vertices, tuple(transforms)))

    animated_display_list = _resolve_resource_path(reader.read_string(), object_prefix)
    skin = None
    if limb_type == LIMB_SKIN and skin_segment_type == SKIN_ANIMATED and animated_display_list:
        for modification in modifications:
            if any(not 0 <= vertex[0] < skin_vertex_count for vertex in modification.vertices):
                raise ValueError(f"Skin vertex index out of range in skeleton limb {path}")
        skin = SkinData(skin_vertex_count, tuple(modifications), animated_display_list)
    reader.skip(12 + 6)
    reader.read_string()
    reader.read_string()
    display_list_1 = _resolve_resource_path(reader.read_string(), object_prefix)
    display_list_2 = _resolve_resource_path(reader.read_string(), object_prefix)
    translation_offset = OTR_HEADER_SIZE + reader.offset
    translation = reader.unpack("<hhh")
    child_index, sibling_index = reader.unpack("<BB")
    if reader.remaining and any(reader.data[reader.offset:]):
        raise ValueError(f"Unexpected data at end of skeleton limb resource: {path}")

    if limb_type == LIMB_SKIN:
        # Skin limbs draw either a plain list (with the limb's matrix) or their skin mesh.
        candidates = (skin_display_list,) if skin_segment_type == SKIN_DISPLAY_LIST else ()
    else:
        candidates = (display_list_1, display_list_2)
    display_lists = tuple(dict.fromkeys(name for name in candidates if name))
    return SkeletonLimb(
        resource_path=path,
        limb_type=limb_type,
        translation=translation,
        child_index=child_index,
        sibling_index=sibling_index,
        display_lists=display_lists,
        translation_offset=translation_offset,
        skin=skin,
    )


def _limb_hierarchy(
    limbs: tuple[SkeletonLimb, ...],
) -> tuple[tuple[Optional[int], ...], tuple[int, ...]]:
    parents: list[Optional[int]] = [None] * len(limbs)
    draw_order = []
    visited = set()

    def visit(index: int, parent: Optional[int]) -> None:
        if not 0 <= index < len(limbs):
            raise ValueError(f"Skeleton limb index {index} is out of range")
        if index in visited:
            raise ValueError(f"Cycle or duplicate reference to skeleton limb {index}")
        visited.add(index)
        parents[index] = parent
        draw_order.append(index)
        child = limbs[index].child_index
        if child != NO_LIMB_INDEX:
            walk_siblings(child, index)

    def walk_siblings(index: int, parent: Optional[int]) -> None:
        while index != NO_LIMB_INDEX:
            visit(index, parent)
            index = limbs[index].sibling_index

    if limbs:
        visit(0, None)
    for index in range(len(limbs)):
        if index not in visited:
            walk_siblings(index, None)
    return tuple(parents), tuple(draw_order)


def parse_object_skeleton(
    archive: Any, object_name: str, skeleton_path: Optional[str] = None
) -> Optional[Skeleton]:
    """Parse a Standard/LOD skeleton resource for an object, if one is present.

    ``skeleton_path`` picks one skeleton in objects that hold several.
    """
    object_prefix = f"objects/{object_name}/"
    skeleton_entries = []
    for path in _names(archive):
        if not path.startswith(object_prefix):
            continue
        if skeleton_path and path != skeleton_path:
            continue
        data = _read_entry(archive, path)
        if (
            data is not None
            and len(data) >= OTR_HEADER_SIZE + 1
            and data[4:8] == SKELETON_MAGIC
        ):
            skeleton_entries.append((path, data))
    if not skeleton_entries:
        return None
    if len(skeleton_entries) > 1:
        raise ValueError(
            f"Multiple skeleton resources found for {object_name}; select a single-skeleton object"
        )

    resource_path, data = skeleton_entries[0]
    reader = _Reader(_resource_payload(data, SKELETON_MAGIC, resource_path), resource_path)
    skeleton_type, limb_type, limb_count, display_list_count, table_type, table_count = (
        reader.unpack("<BBIIBI")
    )
    skin = skeleton_type == 0 and limb_type == LIMB_SKIN and table_type == LIMB_SKIN
    if skeleton_type not in (0, 1):
        raise ValueError(
            f"{object_name} uses a skeleton type the extension can't import yet "
            f"(type {skeleton_type}, skin/curve limbs, like Epona)"
        )
    if not skin and (limb_type not in (LIMB_STANDARD, LIMB_LOD) or table_type not in (
        LIMB_STANDARD, LIMB_LOD
    )):
        raise ValueError(
            f"{object_name} uses limbs the extension can't import yet "
            f"(limb type {limb_type}/{table_type}, skin/curve limbs, like Epona)"
        )
    if limb_count > 255 or table_count != limb_count:
        raise ValueError(
            f"Invalid limb/table counts ({limb_count}/{table_count}) in {resource_path}"
        )

    limb_paths = [
        _resolve_resource_path(reader.read_string(), object_prefix)
        for _ in range(table_count)
    ]
    if reader.remaining and any(reader.data[reader.offset:]):
        raise ValueError(f"Unexpected data at end of skeleton resource: {resource_path}")

    limbs = tuple(_parse_limb(archive, path, object_prefix) for path in limb_paths)
    parents, draw_order = _limb_hierarchy(limbs)
    for index, limb in enumerate(limbs):
        if limb.child_index != NO_LIMB_INDEX and limb.child_index >= limb_count:
            raise ValueError(f"Child limb index out of range in {limb.resource_path}")
        if limb.sibling_index != NO_LIMB_INDEX and limb.sibling_index >= limb_count:
            raise ValueError(f"Sibling limb index out of range in {limb.resource_path}")
        if limb.limb_type != (LIMB_SKIN if skin else limb.limb_type) or limb.limb_type not in (
            LIMB_STANDARD, LIMB_LOD, LIMB_SKIN
        ):
            raise ValueError(f"Unsupported limb type at index {index} in {resource_path}")

    # Parse rest pose from animation data
    rest_pose = parse_skeleton_rest_pose(archive, Skeleton(
        resource_path=resource_path,
        skeleton_type=skeleton_type,
        limb_type=limb_type,
        limbs=limbs,
        parents=parents,
        display_list_count=display_list_count,
        draw_order=draw_order,
    ), object_prefix)

    return Skeleton(
        resource_path=resource_path,
        skeleton_type=skeleton_type,
        limb_type=limb_type,
        limbs=limbs,
        parents=parents,
        display_list_count=display_list_count,
        draw_order=draw_order,
        rest_pose=rest_pose,
    )


def parse_player_animation_frame(
    archive: Any,
    resource_path: str,
    limb_count: int,
    frame_index: int = 0,
) -> SkeletonAnimationFrame:
    """Read one linked PlayerAnimation frame for a skeleton's limb count."""
    if limb_count < 1:
        raise ValueError(f"Invalid skeleton limb count {limb_count}")
    data = _read_entry(archive, resource_path)
    if data is None:
        raise ValueError(f"Missing animation resource: {resource_path}")
    reader = _Reader(_resource_payload(data, ANIMATION_MAGIC, resource_path), resource_path)
    (animation_type,) = reader.unpack("<I")
    if animation_type != ANIMATION_LINK:
        raise ValueError(
            f"Unsupported animation type {animation_type} in {resource_path}; "
            "expected a linked player animation"
        )
    (frame_count,) = reader.unpack("<h")
    data_path = reader.read_string().removeprefix("__OTR__")
    if reader.remaining and any(reader.data[reader.offset:]):
        raise ValueError(f"Unexpected data at end of animation resource: {resource_path}")
    if frame_count <= 0 or not 0 <= frame_index < frame_count:
        raise ValueError(
            f"Animation frame {frame_index} is outside 0..{frame_count - 1} "
            f"for {resource_path}"
        )

    data_resource = _read_entry(archive, data_path)
    if data_resource is None:
        raise ValueError(f"Missing player animation data resource: {data_path}")
    animation_reader = _Reader(
        _resource_payload(data_resource, PLAYER_ANIMATION_DATA_MAGIC, data_path),
        data_path,
    )
    (value_count,) = animation_reader.unpack("<I")
    values_per_frame = (limb_count + 1) * 3 + 1
    expected_value_count = frame_count * values_per_frame
    if value_count != expected_value_count:
        raise ValueError(
            f"Player animation data has {value_count} values; expected "
            f"{frame_count} frames of {values_per_frame} values for "
            f"{limb_count} limbs ({resource_path})"
        )
    if value_count > animation_reader.remaining // 2:
        raise ValueError(f"Truncated player animation data resource: {data_path}")
    values = animation_reader.unpack(f"<{value_count}h")
    if animation_reader.remaining and any(
        animation_reader.data[animation_reader.offset:]
    ):
        raise ValueError(f"Unexpected data at end of player animation data: {data_path}")

    start = frame_index * values_per_frame
    frame_values = values[start:start + values_per_frame]
    vectors = tuple(
        tuple(frame_values[index:index + 3])
        for index in range(0, values_per_frame - 1, 3)
    )
    return SkeletonAnimationFrame(
        resource_path=resource_path,
        data_path=data_path,
        frame_index=frame_index,
        frame_count=frame_count,
        root_translation=vectors[0],
        rotations=vectors[1:],
    )


ANIMATION_NORMAL = 0


@dataclass(frozen=True)
class Animation:
    """Every frame of an animation: root translation and per-limb rotations (raw int16)."""
    resource_path: str
    frames: tuple[tuple[tuple[int, int, int], tuple[tuple[int, int, int], ...]], ...]


def animation_type(data: Optional[bytes]) -> Optional[int]:
    """The animation type of a resource (0 normal, 1 player), or None if it isn't one."""
    if data is None or len(data) < OTR_HEADER_SIZE + 4 or data[4:8] != ANIMATION_MAGIC:
        return None
    return struct.unpack_from("<I", data, OTR_HEADER_SIZE)[0]


def parse_animation(archive: Any, resource_path: str, limb_count: int) -> Animation:
    """Decode all frames of a normal or player animation for ``limb_count`` limbs."""
    data = _read_entry(archive, resource_path)
    kind = animation_type(data)
    if kind == ANIMATION_LINK:
        first = parse_player_animation_frame(archive, resource_path, limb_count, 0)
        frames = [first] + [
            parse_player_animation_frame(archive, resource_path, limb_count, index)
            for index in range(1, first.frame_count)
        ]
        return Animation(
            resource_path,
            tuple((frame.root_translation, frame.rotations) for frame in frames),
        )
    if kind != ANIMATION_NORMAL:
        raise ValueError(f"{resource_path} is not a supported animation")
    reader = _Reader(_resource_payload(data, ANIMATION_MAGIC, resource_path), resource_path)
    reader.unpack("<I")
    (frame_count,) = reader.unpack("<h")
    (value_count,) = reader.unpack("<I")
    values = reader.unpack(f"<{value_count}h") if value_count else ()
    (index_count,) = reader.unpack("<I")
    indices = [reader.unpack("<HHH") for _ in range(index_count)]
    (static_limit,) = reader.unpack("<H")
    if index_count != limb_count + 1:
        raise ValueError(
            f"{resource_path} animates {index_count - 1} limbs; the skeleton has {limb_count}"
        )
    if frame_count <= 0:
        raise ValueError(f"{resource_path} has no frames")

    def value(index, frame):
        position = index if index < static_limit else index + frame
        if position >= len(values):
            raise ValueError(f"{resource_path}: value index {position} is out of range")
        return values[position]

    frames = []
    for frame in range(frame_count):
        vectors = [tuple(value(index, frame) for index in triple) for triple in indices]
        frames.append((vectors[0], tuple(vectors[1:])))
    return Animation(resource_path, tuple(frames))


def list_animations(archive: Any, object_prefix: str, limb_count: int) -> list[str]:
    """Animations that fit a skeleton: the object's own, plus the shared player ones for Link."""
    found = []
    player = object_prefix.startswith("objects/object_link_")
    for path in _names(archive):
        own = path.startswith(object_prefix)
        shared = player and path.startswith("objects/gameplay_keep/gPlayerAnim_")
        if not (own or shared):
            continue
        data = _read_entry(archive, path)
        kind = animation_type(data)
        if kind == ANIMATION_LINK and player:
            found.append(path)
        elif kind == ANIMATION_NORMAL and own:
            try:
                count = struct.unpack_from("<I", data, OTR_HEADER_SIZE + 6)[0]
                count = struct.unpack_from(
                    "<I", data, OTR_HEADER_SIZE + 10 + count * 2
                )[0]
            except struct.error:
                continue
            if count == limb_count + 1:
                found.append(path)
    return sorted(found)


# Idle animations for characters that have none in their own object: the game plays shared
# ones on them. (limb count, animation)
_PLAYER_IDLE = (21, "objects/gameplay_keep/gPlayerAnim_Link_m_wait")
_TOWNSFOLK_IDLE = (15, "objects/object_os_anime/object_os_anime_Anim_001EE0")
SHARED_IDLES = {
    "object_link_child": _PLAYER_IDLE,
    "object_link_nuts": _PLAYER_IDLE,
    "object_link_boy": _PLAYER_IDLE,
    "object_link_goron": _PLAYER_IDLE,
    "object_link_zora": _PLAYER_IDLE,
    "object_test3": _PLAYER_IDLE,  # Kafei
    "object_ahg": _TOWNSFOLK_IDLE,
    "object_bob": _TOWNSFOLK_IDLE,
    "object_cne": _TOWNSFOLK_IDLE,
    "object_sth": _TOWNSFOLK_IDLE,
}


def _first_frame(archive: Any, path: str, limb_count: int):
    """Root translation and limb rotations of a player or normal animation's first frame."""
    if animation_type(_read_entry(archive, path)) == ANIMATION_LINK:
        frame = parse_player_animation_frame(archive, path, limb_count, frame_index=0)
        return frame.root_translation, frame.rotations
    return parse_animation(archive, path, limb_count).frames[0]


def _uprightness(skeleton: Skeleton, rotations) -> float:
    """How upright a pose stands, 1 at best; 0 when the bones' names don't tell."""
    if len(rotations) != len(skeleton.limbs):
        return -1.0
    scale = 3.141592653589793 / 32768.0
    limbs = [
        Limb(
            limb.resource_path.rsplit("/", 1)[-1],
            -1 if parent is None else parent,
            (0, 0, 0) if parent is None else limb.translation,
            euler=tuple(value * scale for value in rotation),
        )
        for limb, parent, rotation in zip(skeleton.limbs, skeleton.parents, rotations)
    ]
    return round(upright_score(limbs, "XYZ"), 3)


def parse_skeleton_rest_pose(
    archive: Any,
    skeleton: Skeleton,
    object_prefix: str,
) -> tuple[tuple[float, float, float], ...]:
    """Parse rest pose from the first idle animation frame.

    Returns a tuple of (root_translation, limb0_rot, limb1_rot, ...) in radians.
    The root translation is in game units; limb rotations are Euler XYZ in radians.
    """
    # Find animation resources for this object.
    animation_entries = []
    for path in _names(archive):
        if not path.startswith(object_prefix):
            continue
        data = _read_entry(archive, path)
        if (
            data is not None
            and len(data) >= OTR_HEADER_SIZE + 1
            and data[4:8] == ANIMATION_MAGIC
        ):
            animation_entries.append((path, data))

    # Candidates, best first: the object's idle animations, the shared idle for objects that
    # have none, then the object's other animations; the one starting most upright first.
    def upright_first(paths):
        scored = []
        for path in sorted(paths):
            try:
                root, rotations = _first_frame(archive, path, len(skeleton.limbs))
            except (ValueError, struct.error):
                continue
            # A root below the ground hangs from something (a tied-up monkey).
            scored.append((-_uprightness(skeleton, rotations), root[1] <= 0, path))
        return [path for *_score, path in sorted(scored)]

    own = [path for path, _data in animation_entries]
    candidates = upright_first(path for path in own if "IdleAnim" in path)
    shared_idle = None
    shared_limbs, shared_path = SHARED_IDLES.get(object_prefix.split("/")[1], (0, ""))
    if len(skeleton.limbs) == shared_limbs and not candidates:
        shared_idle = shared_path
        if _read_entry(archive, shared_idle) is None:
            raise ValueError(f"Missing shared idle animation resource: {shared_idle}")
        candidates.append(shared_idle)
    else:
        candidates += upright_first(path for path in own if path not in candidates)

    anim_frame = None
    for anim_path in candidates:
        try:
            # The first that fits the skeleton wins.
            root_translation, rotations = _first_frame(archive, anim_path, len(skeleton.limbs))
        except (ValueError, struct.error) as exc:
            if anim_path == shared_idle:
                raise ValueError(
                    f"Could not parse shared idle animation {anim_path}: {exc}"
                ) from exc
            continue
        anim_frame = True
        break
    if anim_frame is None:
        return ()

    # Animation values are in units of π/32768 radians
    SCALE = 3.141592653589793 / 32768.0

    root_trans = tuple(v * 1.0 for v in root_translation)  # game units
    limb_rots = tuple(
        tuple(v * SCALE for v in rot) for rot in rotations
    )

    # Ensure we have exactly limb_count + 1 entries (root + each limb)
    if len(limb_rots) != len(skeleton.limbs):
        return ()

    return (root_trans,) + limb_rots


__all__ = [
    "Skeleton",
    "SkeletonAnimationFrame",
    "SkeletonLimb",
    "SkinData",
    "SkinModification",
    "limb_with_translation",
    "parse_object_skeleton",
    "parse_player_animation_frame",
    "parse_skeleton_rest_pose",
]


def limb_with_translation(data: bytes, limb: SkeletonLimb, translation) -> bytes:
    """Return a limb resource with its joint translation (game units, parent space) replaced."""
    if limb.translation_offset < OTR_HEADER_SIZE or limb.translation_offset + 6 > len(data):
        raise ValueError(f"Joint translation offset is unknown for {limb.resource_path}")
    values = tuple(int(round(value)) for value in translation)
    if any(not -32768 <= value <= 32767 for value in values):
        raise ValueError(
            f"Joint of {limb.resource_path.rsplit('/', 1)[-1]} is too far from its parent "
            f"({values}); the game stores joints as 16-bit numbers"
        )
    patched = bytearray(data)
    struct.pack_into("<hhh", patched, limb.translation_offset, *values)
    return bytes(patched)
