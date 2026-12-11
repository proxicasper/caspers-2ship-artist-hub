"""Write edited animations back into the game's two animation formats.

A frame is ``(root translation, limb rotations)`` in raw game units, the same
shape :func:`skeleton_parser.parse_animation` returns: the root translation in
game units and one ``(x, y, z)`` Euler triple per limb in binary angle units
(65536 per turn).

Player animations (Link) keep a small ``MNAO`` header that names a ``MAPO``
data resource holding every value of every frame, plus one face value per
frame (eyes and mouth). Other characters use the compact normal format: values
that never change are stored once, the rest as one run per channel.
"""

import math
import struct
from typing import Optional, Sequence, Tuple

from .o2r import OTR_HEADER_SIZE
from .tpose_retarget import euler_matrix

ANGLE_UNIT = math.pi / 32768.0
TURN = 65536

Frame = Tuple[Tuple[int, int, int], Tuple[Tuple[int, int, int], ...]]


def _wrap(angle: float) -> float:
    """An angle in (-pi, pi]."""
    return math.atan2(math.sin(angle), math.cos(angle))


def _candidates(matrix, order: str):
    """Both Euler triples (rx, ry, rz) that build ``matrix`` with ``euler_matrix(order)``."""
    m = matrix
    if order == "XYZ":  # M = Rz @ Ry @ Rx
        sine = max(-1.0, min(1.0, -m[2][0]))
        cosine = math.hypot(m[2][1], m[2][2])
        if cosine < 1e-7:
            # Gimbal lock: only rx - rz (or rx + rz) is defined; put it all in rx.
            ry = math.copysign(math.pi / 2, sine)
            rx = math.atan2(sine * m[0][1], m[1][1])
            return [(rx, ry, 0.0)]
        ry = math.atan2(sine, cosine)
        first = (math.atan2(m[2][1], m[2][2]), ry, math.atan2(m[1][0], m[0][0]))
    elif order == "ZYX":  # M = Rx @ Ry @ Rz
        sine = max(-1.0, min(1.0, m[0][2]))
        cosine = math.hypot(m[1][2], m[2][2])
        if cosine < 1e-7:
            ry = math.copysign(math.pi / 2, sine)
            rx = math.atan2(m[2][1], m[1][1])
            return [(rx, ry, 0.0)]
        ry = math.atan2(sine, cosine)
        first = (math.atan2(-m[1][2], m[2][2]), ry, math.atan2(-m[0][1], m[0][0]))
    else:
        raise ValueError(f"Unsupported Euler order: {order}")
    rx, ry, rz = first
    second = (_wrap(rx + math.pi), _wrap(math.pi - ry), _wrap(rz + math.pi))
    return [first, second]


def matrix_euler(matrix, order: str, previous: Optional[Sequence[float]] = None):
    """Euler angles (radians) for a rotation matrix, nearest to ``previous`` if given.

    Every rotation has two Euler solutions; picking the one closest to the last
    frame keeps the game's in-between frames from spinning the long way round.
    """
    options = _candidates(matrix, order)
    if previous is None:
        return options[0]
    if len(options) == 1:
        # Gimbal lock: X and Z turn about the same axis, so only their sum or
        # difference is fixed. Keep the previous Z and give X the rest.
        rx, ry, _rz = options[0]
        rz = previous[2]
        choices = [(_wrap(rx + sign * rz), ry, rz) for sign in (1.0, -1.0)]

        def error(option):
            built = euler_matrix(*option, order)
            return sum(abs(built[r][c] - matrix[r][c]) for r in range(3) for c in range(3))

        return min(choices, key=error)

    def distance(option):
        return sum(abs(_wrap(a - b)) for a, b in zip(option, previous))

    return min(options, key=distance)


def to_binary_angle(radians: float) -> int:
    """Radians to a signed 16-bit game angle (wraps)."""
    value = int(round(radians / ANGLE_UNIT)) % TURN
    return value - TURN if value >= TURN // 2 else value


def _int16(value: float, what: str) -> int:
    value = int(round(value))
    if not -32768 <= value <= 32767:
        raise ValueError(f"{what} {value} is outside the game's range (-32768..32767)")
    return value


def frames_from_poses(world_rotations, root_positions, parents, order: str, hints=None):
    """Game frames from per-frame world rotations (3x3, game space) and root positions.

    ``world_rotations[f][i]`` is limb ``i``'s rotation on frame ``f``;
    ``root_positions[f]`` the root joint's position in game units. ``hints``
    (optional) are the original animation's frames: each rotation is written
    with the Euler solution nearest the original frame at the same point, so an
    untouched limb comes back with exactly its original values.
    """
    frames = []
    previous = [None] * len(parents)
    for frame_index, (rotations, root) in enumerate(zip(world_rotations, root_positions)):
        if hints:
            source = hints[resample_index(frame_index, len(world_rotations), len(hints))][1]
            previous = [
                tuple(value * ANGLE_UNIT for value in rotation) for rotation in source
            ]
        limb_angles = []
        for index, parent in enumerate(parents):
            rotation = rotations[index]
            if parent is not None:
                parent_rotation = rotations[parent]
                # local = parent^T @ world (rotation matrices are orthonormal)
                rotation = [
                    [
                        sum(parent_rotation[k][r] * rotation[k][c] for k in range(3))
                        for c in range(3)
                    ]
                    for r in range(3)
                ]
            angles = matrix_euler(rotation, order, previous[index])
            previous[index] = angles
            limb_angles.append(tuple(to_binary_angle(angle) for angle in angles))
        translation = tuple(_int16(value, "Root position") for value in root)
        frames.append((translation, tuple(limb_angles)))
    return frames


def frames_match(first: Sequence[Frame], second: Sequence[Frame], tolerance: int = 2) -> bool:
    """True if two animations are the same up to rounding noise."""
    if len(first) != len(second):
        return False

    def close(a, b):
        return abs((a - b + TURN // 2) % TURN - TURN // 2) <= tolerance

    for (root_a, limbs_a), (root_b, limbs_b) in zip(first, second):
        if any(abs(a - b) > tolerance for a, b in zip(root_a, root_b)):
            return False
        if len(limbs_a) != len(limbs_b):
            return False
        for limb_a, limb_b in zip(limbs_a, limbs_b):
            if not all(close(a, b) for a, b in zip(limb_a, limb_b)):
                return False
    return True


def check_frames(frames: Sequence[Frame], limb_count: int) -> None:
    if not frames:
        raise ValueError("The animation has no frames")
    if len(frames) > 32767:
        raise ValueError(f"{len(frames)} frames is more than the game allows (32767)")
    for root, limbs in frames:
        if len(root) != 3 or len(limbs) != limb_count:
            raise ValueError(f"Every frame needs a root position and {limb_count} limb rotations")


def _string(text: str) -> bytes:
    raw = text.encode("utf-8")
    return struct.pack("<I", len(raw)) + raw


def _read_string(data: bytes, offset: int):
    (length,) = struct.unpack_from("<I", data, offset)
    start = offset + 4
    return data[start:start + length].decode("utf-8"), start + length


def player_data_path(header_data: bytes) -> str:
    """The MAPO resource path a player animation header points at (with ``__OTR__``)."""
    path, _end = _read_string(header_data, OTR_HEADER_SIZE + 6)
    return path


def resample_index(frame: int, new_count: int, old_count: int) -> int:
    """The original frame nearest to ``frame`` when the animation's length changes."""
    if new_count <= 1 or old_count <= 1:
        return 0
    return min(old_count - 1, int(round(frame * (old_count - 1) / (new_count - 1))))


def pack_player_animation(
    header_data: bytes, data_resource: bytes, frames: Sequence[Frame], limb_count: int
) -> Tuple[bytes, bytes]:
    """New ``(MNAO header, MAPO data)`` for a player animation.

    Both keep their original 0x40 resource headers. The face value of each frame
    comes from the original frame at the same point in the animation, so eyes
    and mouth still blink and talk in time when the length changes.
    """
    check_frames(frames, limb_count)
    data_path = player_data_path(header_data)
    per_frame = (limb_count + 1) * 3 + 1
    (count,) = struct.unpack_from("<I", data_resource, OTR_HEADER_SIZE)
    if count % per_frame:
        raise ValueError(f"{data_path} does not hold whole frames for {limb_count} limbs")
    old_frames = count // per_frame
    old_values = struct.unpack_from(f"<{count}h", data_resource, OTR_HEADER_SIZE + 4)

    values = []
    for frame_index, (root, limbs) in enumerate(frames):
        values.extend(root)
        for rotation in limbs:
            values.extend(rotation)
        source = resample_index(frame_index, len(frames), old_frames)
        values.append(old_values[source * per_frame + per_frame - 1])

    header = (
        header_data[:OTR_HEADER_SIZE]
        + struct.pack("<Ih", 1, len(frames))
        + _string(data_path)
    )
    data = (
        data_resource[:OTR_HEADER_SIZE]
        + struct.pack("<I", len(values))
        + struct.pack(f"<{len(values)}h", *values)
    )
    return header, data


def pack_normal_animation(header: bytes, frames: Sequence[Frame], limb_count: int) -> bytes:
    """A normal (type 0) animation resource with the original 0x40 header.

    Each of the ``(limb_count + 1) * 3`` channels is either constant (stored
    once, below the static limit) or animated (one value per frame).
    """
    check_frames(frames, limb_count)
    channels = []
    for root, limbs in frames:
        flat = list(root)
        for rotation in limbs:
            flat.extend(rotation)
        channels.append(flat)
    columns = list(zip(*channels))
    static = [index for index, column in enumerate(columns) if len(set(column)) == 1]
    animated = [index for index, column in enumerate(columns) if len(set(column)) > 1]
    static_limit = len(static)
    start_of = {}
    values = []
    for index in static:
        start_of[index] = len(values)
        values.append(columns[index][0])
    for index in animated:
        start_of[index] = len(values)
        values.extend(columns[index])
    if static_limit > 0xFFFF or (animated and start_of[animated[-1]] > 0xFFFF):
        raise ValueError("The animation is too long for the game's compact format")
    # The game reads an animated channel's value as values[start + frame].
    indices = [
        tuple(start_of[channel * 3 + axis] for axis in range(3))
        for channel in range(limb_count + 1)
    ]
    out = bytearray(header[:OTR_HEADER_SIZE])
    out += struct.pack("<Ih", 0, len(frames))
    out += struct.pack("<I", len(values)) + struct.pack(f"<{len(values)}h", *values)
    out += struct.pack("<I", len(indices))
    for triple in indices:
        out += struct.pack("<HHH", *triple)
    out += struct.pack("<H", static_limit)
    return bytes(out)


def euler_from_binary(rotation, order: str):
    """3x3 rotation matrix of a raw ``(x, y, z)`` game rotation."""
    return euler_matrix(*(value * ANGLE_UNIT for value in rotation), order)


__all__ = [
    "check_frames",
    "euler_from_binary",
    "frames_from_poses",
    "frames_match",
    "matrix_euler",
    "pack_normal_animation",
    "pack_player_animation",
    "player_data_path",
    "resample_index",
    "to_binary_angle",
]
