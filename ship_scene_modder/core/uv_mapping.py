"""Exact Fast3D texture-coordinate mapping between game vertex values and Blender UVs.

The game does not sample a texture at ``s / (32 * width)``. Following the 2Ship2Harkinian renderer
(libultraship ``Interpreter``), a vertex coordinate goes through:

1. ``G_TEXTURE`` (0xD7) scale: ``U = s * scale >> 16`` (``0xFFFF`` is treated as exactly 1 so
   unedited vertices round-trip bit-exactly; ``0`` collapses to one texel and is left to the nodes).
2. Division by 32 (S10.5 fixed point), then the render tile's ``shift`` (``>> n`` for 1..10,
   ``<< (16 - n)`` for 11..15) and minus the tile origin ``uls / 4``.
3. Per-axis addressing: clamp to the tile size, then mirror or wrap with the period given by the
   tile mask (or the texture size).

Steps 1-2 are linear and go into the Blender UV layer, so UV editing stays exact and invertible.
Step 3 is not, so the importer reproduces it in material nodes from the same mode record.

Surfaces drawn with ``G_TEXTURE_GEN`` ignore the stored coordinates; the game computes them from
the vertex normal every frame. Their stored values are still round-tripped unchanged.
"""

G_TX_MIRROR = 1
G_TX_CLAMP = 2

TEXGEN_NONE = 0
TEXGEN_SPHERE = 1
TEXGEN_LINEAR = 2

IDENTITY_MODE = {
    "scale": (0xFFFF, 0xFFFF),
    "shift": (0, 0),
    "origin": (0, 0),
    "tile_size": (0, 0),
    "wrap": (0, 0),
    "mask": (0, 0),
    "texgen": TEXGEN_NONE,
}


def make_mode(scale, tile, texgen=TEXGEN_NONE):
    """Build a hashable-friendly mode dict from G_TEXTURE scale and a render-tile state.

    tile keys: cms, cmt, masks, maskt, shifts, shiftt, uls, ult, lrs, lrt (raw 10.2 tile bounds)."""
    cms, cmt = tile["cms"], tile["cmt"]
    # libultraship: wrap with no mask behaves as clamp.
    if cms == 0 and tile["masks"] == 0:
        cms = G_TX_CLAMP
    if cmt == 0 and tile["maskt"] == 0:
        cmt = G_TX_CLAMP
    tile_w = ((tile["lrs"] - tile["uls"]) >> 2) + 1 if tile["lrs"] >= tile["uls"] else 0
    tile_h = ((tile["lrt"] - tile["ult"]) >> 2) + 1 if tile["lrt"] >= tile["ult"] else 0
    return {
        "scale": (int(scale[0]), int(scale[1])),
        "shift": (int(tile["shifts"]), int(tile["shiftt"])),
        "origin": (int(tile["uls"]), int(tile["ult"])),
        "tile_size": (tile_w, tile_h),
        "wrap": (cms, cmt),
        "mask": (int(tile["masks"]), int(tile["maskt"])),
        "texgen": int(texgen),
    }


def mode_key(mode):
    return tuple(
        tuple(value) if isinstance(value, (list, tuple)) else value
        for _key, value in sorted(mode.items())
    )


def _scale_factor(scale):
    # 0xFFFF is the usual "no scaling" value. A scale of 0 makes the game sample a single texel and
    # cannot be inverted, so the UV layer keeps the stored value (the material nodes reproduce the
    # single-texel look instead).
    return 1.0 if scale in (0xFFFF, 0) else scale / 65536.0


def _shift_factor(shift):
    if shift == 0:
        return 1.0
    if shift <= 10:
        return 1.0 / (1 << shift)
    return float(1 << (16 - shift))


def raw_to_texel(mode, s, t):
    """Game vertex (s, t) -> texel coordinates before wrapping."""
    mode = mode or IDENTITY_MODE
    out = []
    for axis, value in enumerate((s, t)):
        u = value * _scale_factor(mode["scale"][axis]) / 32.0
        u *= _shift_factor(mode["shift"][axis])
        u -= mode["origin"][axis] / 4.0
        out.append(u)
    return out[0], out[1]


def texel_to_raw(mode, x, y):
    """Inverse of raw_to_texel, rounded to the S10.5 integers stored in vertex records."""
    mode = mode or IDENTITY_MODE
    out = []
    for axis, value in enumerate((x, y)):
        u = value + mode["origin"][axis] / 4.0
        u /= _shift_factor(mode["shift"][axis])
        u = u * 32.0 / _scale_factor(mode["scale"][axis])
        out.append(int(round(u)))
    return out[0], out[1]


def raw_to_uv(mode, width, height, s, t):
    """Game vertex (s, t) -> Blender UV for a width x height image (V flipped)."""
    if not width or not height:
        return 0.0, 0.0
    x, y = raw_to_texel(mode, s, t)
    return x / width, 1.0 - y / height


def uv_to_raw(mode, width, height, u, v):
    """Blender UV -> game vertex (s, t); exact inverse of raw_to_uv up to integer rounding."""
    if not width or not height:
        return 0, 0
    return texel_to_raw(mode, u * width, (1.0 - v) * height)


def axis_addressing(mode, axis, size):
    """How the renderer addresses one axis of a ``size``-texel image.

    Returns (clamp_to, period, mirror): clamp texel coordinates to [0, clamp_to) when clamp_to is
    not None, then mirror (ping-pong) or wrap with ``period`` texels."""
    mode = mode or IDENTITY_MODE
    wrap = mode["wrap"][axis]
    mask = mode["mask"][axis]
    tile = mode["tile_size"][axis]
    period = size
    if mask and (1 << mask) >= tile and (1 << mask) < size:
        period = 1 << mask
    clamp_to = None
    if wrap & G_TX_CLAMP:
        clamp_to = tile if 0 < tile <= size else size
        if clamp_to < period:
            period = clamp_to
    return clamp_to, period, bool(wrap & G_TX_MIRROR)


def is_plain_repeat(mode, width, height):
    """True when plain texture repeat over the full image reproduces the game exactly."""
    if mode is None:
        return True
    if mode["texgen"] or 0 in mode["scale"]:
        return False
    for axis, size in enumerate((width, height)):
        clamp_to, period, mirror = axis_addressing(mode, axis, size)
        if clamp_to is not None or mirror or period != size:
            return False
    return True


__all__ = [
    "G_TX_CLAMP",
    "G_TX_MIRROR",
    "IDENTITY_MODE",
    "TEXGEN_LINEAR",
    "TEXGEN_NONE",
    "TEXGEN_SPHERE",
    "axis_addressing",
    "is_plain_repeat",
    "make_mode",
    "mode_key",
    "raw_to_texel",
    "raw_to_uv",
    "texel_to_raw",
    "uv_to_raw",
]
