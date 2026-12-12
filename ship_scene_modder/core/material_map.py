"""Pack occlusion, roughness, metal and glow into one `<texture>_orm` image.

The engine reads red as occlusion, green as roughness, blue as metal, and alpha
as 255 minus glow. (255, 255, 0, 255) leaves a surface exactly as the game draws it.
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


def pack_material_map(occlusion=1.0, roughness=1.0, metal=0.0, glow=0.0):
    """(width, height, RGBA bytes), or None when the map wouldn't change anything."""
    width, height, channels = match_sizes((occlusion, roughness, metal, glow))
    pixels = numpy.empty((height, width, 4), dtype=numpy.uint8)
    for index, value in enumerate(channels):
        value = numpy.rint(numpy.clip(value, 0.0, 1.0) * 255.0)
        pixels[:, :, index] = 255 - value if index == 3 else value
    if (pixels == numpy.array(UNCHANGED, dtype=numpy.uint8)).all():
        return None
    return width, height, pixels.tobytes()
