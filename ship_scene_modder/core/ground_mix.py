"""Which scene textures the game shows mixed with a second one, as it does for much of its ground.

Imported materials show one picture. Its display lists say whether the game fades a second picture over
it, by how much, and where on the surface each of the two goes. Pure Python.
"""

import struct
from collections import Counter, namedtuple

from .crc64 import crc64
from .uv_mapping import G_TX_CLAMP, G_TX_MIRROR, _shift_factor

# ``amount``: how much of the other picture shows, 0..1, or "alpha" / "1-alpha" for the vertex colours' alpha.
# ``place`` and ``other_place``: (u scale, u offset, v scale, v offset) from the imported UVs to each picture's
# own; ``wrap`` and ``other_wrap``: "REPEAT", "MIRROR" or "EXTEND".
TextureMix = namedtuple("TextureMix", "other palette amount place other_place wrap other_wrap")
UNCHANGED = (1.0, 0.0, 1.0, 0.0)

LONG_COMMANDS = {0x20, 0x31, 0x32, 0x33, 0x35, 0x36, 0x42}
TEXEL0, TEXEL1 = 1, 2
PRIMITIVE_ALPHA, SHADE_ALPHA, ENVIRONMENT_ALPHA, PRIM_LOD_FRACTION = 10, 11, 12, 14


def _fade(high, low):
    """``(from texel, to texel, what decides)`` when the first step is (to - from) * x + from."""
    to, away, by, start = (high >> 20) & 15, (low >> 28) & 15, (high >> 15) & 31, (low >> 15) & 7
    if {to, away} == {TEXEL0, TEXEL1} and start == away:
        return away, to, by
    return None


def list_mixes(data, names):
    """``[(texture, other texture, other's palette, amount, shown, tile, other's tile, triangles)]`` of one display
    list. The last three before the count are tiles, ``(s, t, shift s, shift t, wrap s, wrap t)`` with s and t their
    origin in texels; ``shown`` is the one imported UVs follow."""
    found = Counter()
    pending = palette = fade = None
    memory, tiles, layouts, origins = {}, {}, {}, {}
    render, lod, primitive, environment, load_at = 0, 0.0, 1.0, 1.0, 0
    offset = 0x48
    while offset + 8 <= len(data):
        high, low = struct.unpack_from("<II", data, offset)
        op = high >> 24
        offset += 8
        if op in LONG_COMMANDS:
            if offset + 8 > len(data):
                break
            first, second = struct.unpack_from("<II", data, offset)
            offset += 8
            if op == 0x20:
                pending = names.get((first << 32) | second)
        elif op == 0xF5:  # set tile
            tile, address = (low >> 24) & 7, high & 0x1FF
            if tile == 7:
                load_at = address
            else:
                tiles[tile] = address
                layouts[tile] = (low & 15, (low >> 10) & 15, (low >> 8) & 3, (low >> 18) & 3)
        elif op == 0xF2:  # tile size
            origins[(low >> 24) & 7] = (((high >> 12) & 0xFFF) / 4.0, (high & 0xFFF) / 4.0)
        elif op in (0xF3, 0xF4):  # load block, load tile
            if (low >> 24) & 7 != 7:
                load_at = tiles.get((low >> 24) & 7, 0)
            memory[load_at] = (pending, palette)
        elif op == 0xF0:  # load palette
            palette = pending
        elif op == 0xD7:
            render = (high >> 8) & 7
        elif op == 0xFC:
            fade = _fade(high, low)
        elif op == 0xFA:
            lod, primitive = (high & 255) / 255.0, (low & 255) / 255.0
        elif op == 0xFB:
            environment = (low & 255) / 255.0
        elif op in (0x05, 0x06, 0x07) and fade is not None:
            start, to, by = fade
            amount = {
                PRIM_LOD_FRACTION: lod, PRIMITIVE_ALPHA: primitive, ENVIRONMENT_ALPHA: environment,
                SHADE_ALPHA: "alpha",
            }.get(by)
            used = [(render + texel - TEXEL0) & 7 for texel in (start, to)]
            pictures = [memory.get(tiles.get(tile), (None, None)) for tile in used]
            shown, *places = [
                origins.get(tile, (0.0, 0.0)) + layouts.get(tile, (0, 0, 0, 0)) for tile in (render, *used)
            ]
            if amount is None or pictures[0][0] is None or pictures[1][0] is None:
                continue
            back = "1-alpha" if amount == "alpha" else 1.0 - amount
            for mine, other, share in ((0, 1, amount), (1, 0, back)):
                found[(pictures[mine][0], *pictures[other], share, shown, places[mine], places[other])] += (
                    1 if op == 0x05 else 2
                )
        elif op == 0xDF:
            break
    return [(*key, count) for key, count in found.items()]


def _place(shown, tile, shown_size, size):
    """From UVs made for ``shown`` and a picture of ``shown_size`` to a picture of ``size`` in ``tile``."""
    result = []
    for axis in (0, 1):
        ratio = _shift_factor(tile[2 + axis]) / _shift_factor(shown[2 + axis])
        scale = shown_size[axis] * ratio / size[axis]
        offset = (shown[axis] * ratio - tile[axis]) / size[axis]
        # Blender's v runs the other way.
        result += [scale, offset] if axis == 0 else [scale, 1.0 - scale - offset]
    return tuple(result)


def _wrap(tile):
    for flag, name in ((G_TX_CLAMP, "EXTEND"), (G_TX_MIRROR, "MIRROR")):
        if (tile[4] | tile[5]) & flag:
            return name
    return "REPEAT"


def texture_mixes(archive, folder):
    """``{texture path: TextureMix}`` for a scene's folder, e.g. "scenes/nonmq/Z2_F01". A texture mixed in several
    ways gets the one most triangles use."""
    inside = [name for name in archive.names if name.startswith(folder + "/")]
    names = {crc64(name): name for name in inside}
    counts = {}
    for name in inside:
        data = archive.read_entry(name)
        if data is None or data[4:8] != b"TLDO":
            continue
        for mine, *mix, count in list_mixes(data, names):
            counts.setdefault(mine, Counter())[tuple(mix)] += count
    result = {}
    for mine, mixes in counts.items():
        other, palette, amount, shown, tile, other_tile = mixes.most_common(1)[0][0]
        sizes = []
        for path in (mine, other):
            data = archive.read_entry(path) or b""
            sizes.append(struct.unpack_from("<II", data, 0x44) if len(data) >= 0x4C else (0, 0))
        if not all(sizes[0] + sizes[1]):
            continue
        result[mine] = TextureMix(
            other, palette, amount,
            _place(shown, tile, sizes[0], sizes[0]), _place(shown, other_tile, sizes[0], sizes[1]),
            _wrap(tile), _wrap(other_tile),
        )
    return result


__all__ = ["TextureMix", "UNCHANGED", "list_mixes", "texture_mixes"]
