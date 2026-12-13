"""The maps of a game material: occlusion, roughness and metal in one image, emission, and normals.

`<texture>_orm` has occlusion in red, roughness in green and metal in blue, the layout glTF and most
engines use. (255, 255, 0) leaves a surface exactly as the game draws it. `<texture>_glow` is the
emission colour; black adds nothing. `<texture>_nrm` is an OpenGL-style tangent-space normal map.
Values are numbers from 0 to 1, or 2-D arrays of them (rows from the top down).
"""

import numpy

UNCHANGED = (255, 255, 0, 255)


def resize(values, width, height):
    """A 2-D array at another size, blending between pixels (the texture's edges don't wrap)."""
    values = numpy.asarray(values, dtype=numpy.float32)
    rows, columns = values.shape
    if (rows, columns) == (height, width):
        return values
    y = numpy.clip((numpy.arange(height) + 0.5) * rows / height - 0.5, 0, rows - 1)
    x = numpy.clip((numpy.arange(width) + 0.5) * columns / width - 0.5, 0, columns - 1)
    top, left = numpy.floor(y).astype(int), numpy.floor(x).astype(int)
    bottom, right = numpy.minimum(top + 1, rows - 1), numpy.minimum(left + 1, columns - 1)
    down, across = (y - top)[:, None], (x - left)[None, :]
    upper = values[top][:, left] * (1 - across) + values[top][:, right] * across
    lower = values[bottom][:, left] * (1 - across) + values[bottom][:, right] * across
    return upper * (1 - down) + lower * down


def match_sizes(values):
    """(width, height, values): every array at the size of the largest; numbers are left alone."""
    arrays = [value for value in values if numpy.ndim(value) == 2]
    if not arrays:
        return 1, 1, list(values)
    height = max(array.shape[0] for array in arrays)
    width = max(array.shape[1] for array in arrays)
    return width, height, [
        resize(value, width, height) if numpy.ndim(value) == 2 else value for value in values
    ]


def output_node(tree):
    """The Material Output the game uses: the active one, if it isn't for Cycles only."""
    outputs = [n for n in tree.nodes if n.type == "OUTPUT_MATERIAL" and getattr(n, "target", "ALL") != "CYCLES"]
    return next((n for n in outputs if getattr(n, "is_active_output", False)), outputs[0] if outputs else None)


def srgb_to_linear(values):
    values = numpy.asarray(values, dtype=numpy.float32)
    return numpy.where(values <= 0.04045, values / 12.92, ((values + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(values):
    values = numpy.clip(numpy.asarray(values, dtype=numpy.float32), 0.0, 1.0)
    return numpy.where(values <= 0.0031308, values * 12.92, 1.055 * values ** (1.0 / 2.4) - 0.055)


def pack_emission(color, strength=1.0):
    """(width, height, RGBA bytes) of an emission map, or None when nothing glows. `color` is three
    linear channels; it is multiplied by `strength` and can't get brighter than the screen's white."""
    width, height, (red, green, blue, strength) = match_sizes((*color, strength))
    pixels = numpy.full((height, width, 4), 255, dtype=numpy.uint8)
    for index, channel in enumerate((red, green, blue)):
        pixels[:, :, index] = numpy.rint(linear_to_srgb(numpy.multiply(channel, strength)) * 255.0)
    return (width, height, pixels.tobytes()) if pixels[:, :, :3].any() else None


def scale_normals(rgba, strength):
    """A normal map's RGBA bytes with its bumps made stronger or weaker, as Blender's Strength does."""
    if strength == 1.0:
        return rgba
    pixels = numpy.frombuffer(rgba, dtype=numpy.uint8).reshape(-1, 4).copy()
    normals = pixels[:, :3].astype(numpy.float32) / 127.5 - 1.0
    flat = numpy.array((0.0, 0.0, 1.0), dtype=numpy.float32)
    normals = flat + (normals - flat) * max(strength, 0.0)
    normals[:, 2] = numpy.maximum(normals[:, 2], 0.05)
    normals /= numpy.linalg.norm(normals, axis=1, keepdims=True)
    pixels[:, :3] = numpy.rint((normals * 0.5 + 0.5) * 255.0)
    return pixels.tobytes()


def pack_material_map(occlusion=1.0, roughness=1.0, metal=0.0):
    """(width, height, RGBA bytes), or None when the map wouldn't change anything."""
    width, height, channels = match_sizes((occlusion, roughness, metal))
    pixels = numpy.full((height, width, 4), 255, dtype=numpy.uint8)
    for index, value in enumerate(channels):
        pixels[:, :, index] = numpy.rint(numpy.clip(value, 0.0, 1.0) * 255.0)
    if (pixels == numpy.array(UNCHANGED, dtype=numpy.uint8)).all():
        return None
    return width, height, pixels.tobytes()
