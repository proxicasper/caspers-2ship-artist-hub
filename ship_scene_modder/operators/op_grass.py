"""Painted grass: lay a fine paintable area over some ground, paint it, and see the plants.

The game's ground has few, large triangles, so painting happens on a finer copy of the chosen faces.
The plants shown are the ones the Artist Hub engine draws (core/grass.py places them for both).
"""

import tempfile
import time
from pathlib import Path

import bmesh
import bpy
import numpy as np
from bpy.props import BoolProperty, CollectionProperty, FloatProperty, IntProperty, PointerProperty, StringProperty
from bpy.types import Operator, OperatorFileListElement, PropertyGroup
from mathutils import Matrix

from ..core.f3d_parser import parse_scene
from ..core.grass import (
    MAX_TRIANGLES, SOUND_RATE, default_tuft, game_normals, pack_grass, pack_sounds,
    paint_field, ready_sound,
    resource_path, scatter, sounds_path,
)
from ..core.o2r import open_o2r
from ..paths import game_archive
from .loading import Stepped, draw_loading, finish, redraw_views
from .op_export_character import is_new_image_material, material_image
from .op_ground_mix import mixes_known, scene_mixes, show_both_textures
from .op_import_scene import GAME_SCALE
from .op_moving_bones import blob_resource
from .op_paint import image_rgba

LIFT = 0.02  # the area floats this far above the ground, so both can be seen
PAINT_GROUP = "Grass"
HEIGHT_GROUP = "Height"
COLOR_LAYER = "Grass Colour"
FINEST = 1.0  # longest edge of a paintable triangle, in Blender units
MOST_FACES = 80000
MOST_SHOWN = 60000  # plants in the preview, and their vertices; the game has no such limit
MOST_SHOWN_VERTICES = 4000000
MOST_PIXELS = 2048  # the longest side of a plant's picture; bigger ones are made smaller


def _to_game(point):
    return (point[0] / GAME_SCALE, point[2] / GAME_SCALE, -point[1] / GAME_SCALE)


def is_area(obj):
    return obj is not None and obj.type == "MESH" and bool(obj.ship_grass.scene)


def grass_area(context):
    """The area belonging to the active object: itself, or the one its preview shows."""
    obj = context.active_object
    if is_area(obj):
        return obj
    if obj is not None and is_area(obj.parent):
        return obj.parent
    return None


def plant_images(plant):
    """The images the plant's faces show: one entry for each different one, None for faces without."""
    slots = [slot.material for slot in plant.material_slots]
    used = {min(polygon.material_index, max(len(slots) - 1, 0)) for polygon in plant.data.polygons}
    return {material_image(slots[index]) if slots else None for index in used}


def plant_image(plant):
    """The plant's picture, or None for a plant with only painted colours."""
    images = plant_images(plant) if plant is not None and plant.type == "MESH" else set()
    return next((image for image in images if image is not None), None)


def _shown(plant, pixels):
    """Which pixels of its picture the plant shows: on one of its faces, and not see-through. The rest is
    background, whatever colour it has."""
    height, width = pixels.shape[:2]
    solid = pixels[:, :, 3] >= 128
    uvs = next((layer for layer in plant.data.uv_layers if layer.active_render), None)
    if uvs is None:
        return solid
    plant.data.calc_loop_triangles()
    corners = np.array([[uvs.data[loop].uv for loop in triangle.loops] for triangle in plant.data.loop_triangles])
    if not len(corners) or corners.min() < -0.01 or corners.max() > 1.01:
        return solid  # a repeating picture shows all of it
    corners = (corners * (1.0, -1.0) + (0.0, 1.0)) * (width, height)
    on_face = np.zeros((height, width), dtype=bool)
    for a, b, c in corners:
        left, top = np.maximum(np.floor(np.minimum(np.minimum(a, b), c)).astype(int), 0)
        right, bottom = np.ceil(np.maximum(np.maximum(a, b), c)).astype(int)
        y, x = np.mgrid[top:min(bottom, height), left:min(right, width)] + 0.5
        sides = [(q[0] - p[0]) * (y - p[1]) - (q[1] - p[1]) * (x - p[0]) for p, q in ((a, b), (b, c), (c, a))]
        on_face[top:bottom, left:right] |= (
            np.all([side >= 0.0 for side in sides], axis=0) | np.all([side <= 0.0 for side in sides], axis=0)
        )
    shown = solid & on_face
    return shown if shown.any() else solid


def _bleed(pixels, shown):
    """Spread the colours the plant shows over the rest, so no edge of the background's colour shows around a blade."""
    levels = []
    alpha = shown[:, :, None].astype(np.float32)
    level = (pixels[:, :, :3].astype(np.float32) * alpha, alpha)
    while True:
        levels.append(level)
        height, width = level[0].shape[:2]
        if height == 1 and width == 1:
            break
        level = tuple(
            sum(padded[y::2, x::2] for y in (0, 1) for x in (0, 1))
            for padded in (np.pad(part, ((0, height % 2), (0, width % 2), (0, 0))) for part in level)
        )
    filled = levels[-1][0] / np.maximum(levels[-1][1], 1e-6)
    for color, alpha in reversed(levels[:-1]):
        height, width = color.shape[:2]
        below = filled.repeat(2, axis=0).repeat(2, axis=1)[:height, :width]
        filled = np.where(alpha > 0.0, color / np.maximum(alpha, 1e-6), below)
    result = pixels.copy()
    result[:, :, :3] = np.clip(np.rint(filled), 0, 255).astype(np.uint8)
    return result


def _pixels(image):
    """An image as a (height, width, 4) array of bytes, top row first."""
    width, height, data = image_rgba(image)
    return np.frombuffer(data, dtype=np.uint8).reshape(height, width, 4)


def _alpha_source(plant, image):
    """``(picture, 'Alpha' or 'Color')`` when the material showing ``image`` takes its see-through parts from
    another picture plugged into Alpha, else None."""
    for slot in plant.material_slots:
        material = slot.material
        if material_image(material) != image:
            continue
        shader = next((node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED"), None)
        pending, seen = [shader.inputs["Alpha"]] if shader is not None else [], set()
        while pending:
            for link in pending.pop(0).links:
                node = link.from_node
                if node.type == "TEX_IMAGE" and node.image is not None:
                    return None if node.image == image else (node.image, link.from_socket.name)
                if node.as_pointer() not in seen:
                    seen.add(node.as_pointer())
                    pending.extend(node.inputs)
    return None


def _with_alpha_picture(plant, image, pixels):
    """The colour picture with the see-through parts of the picture plugged into Alpha, as Blender shows it."""
    source = _alpha_source(plant, image)
    if source is None:
        return pixels
    picture, socket = source
    height, width = pixels.shape[:2]
    if tuple(picture.size) != (width, height):
        picture = picture.copy()
        try:
            picture.scale(width, height)
            alpha = _pixels(picture)
        finally:
            bpy.data.images.remove(picture)
    else:
        alpha = _pixels(picture)
    result = pixels.copy()
    if socket == "Alpha":
        result[:, :, 3] = alpha[:, :, 3]
    else:  # its colour: light is solid, dark is see-through
        result[:, :, 3] = np.clip(np.rint(alpha[:, :, :3].astype(np.float32) @ [0.299, 0.587, 0.114]), 0, 255)
    return result


def plant_texture(plant):
    """``(width, height, RGBA bytes)`` of the plant's picture for the game, or None."""
    images = plant_images(plant)
    if images <= {None}:
        return None
    if len(images) > 1:
        raise ValueError(
            f"Every face of the grass plant {plant.name!r} has to use the same image. "
            "Put its blades together in one picture."
        )
    image = next(iter(images))
    if not plant.data.uv_layers:
        raise ValueError(f"The grass plant {plant.name!r} has an image but no UV map. Unwrap it first.")
    longest = max(image.size)
    if longest > MOST_PIXELS:
        smaller = image.copy()
        try:
            smaller.scale(*(max(1, round(side * MOST_PIXELS / longest)) for side in image.size))
            pixels = _pixels(smaller)
        finally:
            bpy.data.images.remove(smaller)
    else:
        pixels = _pixels(image)
    pixels = _with_alpha_picture(plant, image, pixels)
    if not (pixels[:, :, 3] >= 128).any():
        raise ValueError(f"The image {image.name!r} of the grass plant is completely see-through.")
    return pixels.shape[1], pixels.shape[0], _bleed(pixels, _shown(plant, pixels)).tobytes()


def plant_triangles(plant):
    """``[(game position, rgba bytes, uv)]``: RGB from the colour attribute or material (white with an
    image), alpha = how much the wind moves it, from 0 at the foot to 255 at the top. uv (0, 0) is the
    image's top left."""
    mesh = plant.data
    textured = plant_image(plant) is not None
    uvs = next((layer for layer in mesh.uv_layers if layer.active_render), None) if textured else None
    mesh.calc_loop_triangles()
    colors = mesh.color_attributes.active_color or (
        mesh.color_attributes[0] if len(mesh.color_attributes) else None
    )
    # As it looks in Blender: turned and sized, but not moved.
    shape = plant.matrix_world.to_3x3()
    points = [shape @ vertex.co for vertex in mesh.vertices]
    heights = [point.z for point in points]
    foot, tall = (min(heights), max(max(heights) - min(heights), 1e-6)) if heights else (0.0, 1.0)
    result = []
    for triangle in mesh.loop_triangles:
        material = (
            plant.material_slots[triangle.material_index].material if plant.material_slots else None
        )
        plain = tuple(value ** (1 / 2.2) for value in material.diffuse_color[:3]) if material else (0.4, 0.6, 0.2)
        for loop, vertex in zip(triangle.loops, triangle.vertices):
            co = points[vertex]
            rgb = (1.0, 1.0, 1.0) if textured else plain
            if colors is not None and not textured:
                rgb = colors.data[loop if colors.domain == "CORNER" else vertex].color_srgb[:3]
            sway = ((co.z - foot) / tall) ** 1.5
            result.append((
                _to_game(co),
                tuple(max(0, min(255, round(value * 255))) for value in (*rgb, sway)),
                (uvs.data[loop].uv[0], 1.0 - uvs.data[loop].uv[1]) if uvs is not None else (0.0, 0.0),
            ))
    return result


# Each area's painted triangles, kept between setting changes. Painting, filling or moving the area reads them again.
_painted = {}


def forget_paint(area):
    _painted.pop(area.name, None)


def plant_color(plant):
    """The plant's average colour (sRGB 0..1): grass painted this colour keeps the plant's own colours."""
    image = plant_image(plant)
    if image is not None and image.size[0] and image.size[1]:
        pixels = _pixels(image)
        seen = pixels[_shown(plant, pixels)]
        if len(seen):
            return tuple(float(value) / 255.0 for value in seen[:, :3].mean(axis=0))
    corners = plant_triangles(plant) if plant is not None and plant.type == "MESH" else []
    if not corners:
        return (0.3, 0.5, 0.15)
    return tuple(sum(color[k] for _p, color, _uv in corners) / len(corners) / 255.0 for k in range(3))


def ensure_layers(area):
    """The height and colour paint, made the first time they're needed (also for older areas)."""
    count = len(area.data.vertices)
    if area.vertex_groups.get(HEIGHT_GROUP) is None:
        area.vertex_groups.new(name=HEIGHT_GROUP).add(range(count), 0.5, "REPLACE")
    if area.data.color_attributes.get(COLOR_LAYER) is None:
        fill_color(area, plant_color(area.ship_grass.plant))
        forget_paint(area)
    follow_plant(area)


def follow_plant(area):
    """Keep the colour paint up with the plant, whose colours may have changed. Painted colours stay as they
    are: they're the colour the grass should have. Unpainted ground takes the plant's new colour."""
    layer, image = area.data.color_attributes.get(COLOR_LAYER), plant_image(area.ship_grass.plant)
    if layer is None or area.ship_grass.plant is None or (image is not None and not image.size[0]):
        return
    before, now = area.get("ship_grass_reference"), plant_color(area.ship_grass.plant)
    if before is not None:
        before = np.array(before, dtype=np.float32)
        if np.abs(before - now).max() < 0.5 / 255.0:
            return
        colors = np.empty(len(layer.data) * 4, dtype=np.float32)
        layer.data.foreach_get("color_srgb", colors)
        colors = colors.reshape(-1, 4)
        colors[np.abs(colors[:, :3] - before).max(axis=1) <= 1.5 / 255.0, :3] = now
        layer.data.foreach_set("color_srgb", colors.ravel())
    area["ship_grass_reference"] = list(now)
    forget_paint(area)


def fill_color(area, color):
    layer = area.data.color_attributes.get(COLOR_LAYER) or area.data.color_attributes.new(
        COLOR_LAYER, "BYTE_COLOR", "POINT"
    )
    layer.data.foreach_set("color_srgb", np.tile(np.array((*color, 1.0), dtype=np.float32), len(layer.data)))
    area["ship_grass_reference"] = list(color)


def _weights(area, name, empty):
    group = area.vertex_groups.get(name)
    if group is None:
        return [empty] * len(area.data.vertices)
    return [
        next((item.weight for item in vertex.groups if item.group == group.index), 0.0)
        for vertex in area.data.vertices
    ]


def _soft_colors(pixels, uv, mirrored):
    """A picture's colour (sRGB 0..1) around each uv, averaged over an eighth of its size: no fine detail."""
    pixels = pixels[:, :, :3].astype(np.float64)
    height, width = pixels.shape[:2]
    for axis, size in ((0, height), (1, width)):
        reach = max(1, size // 16)
        ends = [(0, 0)] * 3
        ends[axis] = (reach + 1, reach)
        total = np.cumsum(np.pad(pixels, ends, mode="wrap"), axis=axis)
        whole = 2 * reach + 1
        pixels = (
            np.take(total, range(whole, whole + size), axis=axis) - np.take(total, range(size), axis=axis)
        ) / whole
    at = np.array(uv, dtype=np.float64)
    for axis in (0, 1):
        if mirrored[axis]:  # every other copy runs backwards
            flipped = np.floor(at[:, axis]) % 2 == 1
            at[flipped, axis] = 1.0 - at[flipped, axis]
    x = np.floor(at[:, 0] * width).astype(np.int64) % width
    y = np.floor((1.0 - at[:, 1]) * height).astype(np.int64) % height
    return pixels[y, x] / 255.0


def _ground_mixes(area):
    path = game_archive(bpy.context)
    if path is None or not path.is_file():
        return {}
    return scene_mixes(path, f"{area.ship_grass.folder or 'scenes/nonmq'}/{area.ship_grass.scene}")


def light_like_ground(field, area):
    """A copy of the area's field that takes the light as the game's own ground does there."""
    path = game_archive(bpy.context)
    if path is None or not path.is_file():
        return field
    with open_o2r(path) as archive:
        ground = parse_scene(archive, area.ship_grass.scene, resource_folder=area.ship_grass.folder or "scenes/nonmq")
    materials = ground["materials"]
    faces = [face[:3] for face in ground["faces"] if not materials[face[3]]["uses_vertex_colors"]]
    if not faces:
        return field
    corners = np.array([vertex[:9] for vertex in ground["vertices"]], dtype=np.float64)[np.array(faces)]
    normals = np.where(corners[:, :, 5:8] > 127.0, corners[:, :, 5:8] - 256.0, corners[:, :, 5:8]) / 127.0
    field = field.copy()
    put = field["corners"]
    put["normal"] = np.clip(np.rint(game_normals(
        put["position"].reshape(-1, 3), corners[:, :, :3], normals, put["normal"].reshape(-1, 3) / 127.0,
    ) * 127.0), -127, 127).reshape(-1, 3, 3)
    return field


def ground_colors(area):
    """``(colour 0..1, lit by the game, normal)`` of the ground at each corner of the area's triangles."""
    mesh = area.data
    mesh.calc_loop_triangles()
    which = np.repeat(np.arange(len(mesh.loop_triangles)), 3)
    weights = np.tile(np.eye(3), (len(mesh.loop_triangles), 1)).T[:, :, None]

    def corners(count, name):
        values = np.empty(len(mesh.loop_triangles) * count, dtype=np.int32)
        mesh.loop_triangles.foreach_get(name, values)
        return values.reshape(-1, count)

    points = corners(3, "vertices")[which]
    loops = corners(3, "loops")[which]
    materials = corners(1, "material_index")[which][:, 0]

    def blend(values, index):
        return sum(weight * values[index[:, k]] for k, weight in enumerate(weights))

    normals = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
    mesh.vertices.foreach_get("normal", normals)
    normal = blend(normals.reshape(-1, 3), points) @ np.array(area.matrix_world.to_3x3().inverted())
    normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-6)
    normal = normal[:, (0, 2, 1)] * (1.0, 1.0, -1.0)  # game axes

    uv = np.zeros((len(which), 2))
    uvs = next((layer for layer in mesh.uv_layers if layer.active_render), None)
    if uvs is not None:
        values = np.empty(len(mesh.loops) * 2, dtype=np.float32)
        uvs.uv.foreach_get("vector", values)
        uv = blend(values.reshape(-1, 2), loops)
    light = np.ones((len(which), 4))
    layer = next((c for c in mesh.color_attributes if c.name != COLOR_LAYER), None)
    if layer is not None:
        values = np.empty(len(layer.data) * 4, dtype=np.float32)
        layer.data.foreach_get("color_srgb", values)
        light = blend(values.reshape(-1, 4), points if layer.domain == "POINT" else loops)

    mixes = _ground_mixes(area)
    colors, lit = np.full((len(which), 3), 0.5), np.ones(len(which), dtype=bool)
    for index in np.unique(materials):
        here = materials == index
        material = mesh.materials[index] if index < len(mesh.materials) else None
        if material is None:
            continue
        image = material_image(material)
        mix, other = mixes.get(material.get("ship_texture_path"), (None, None))
        if image is not None and image.size[0] and image.size[1]:
            at, mirrored = uv[here], [wrap & 1 for wrap in material.get("ship_uv_wrap", (0, 0))]
            if mix is not None:
                at, mirrored = at * mix.place[::2] + mix.place[1::2], [mix.wrap == "MIRROR"] * 2
            colors[here] = _soft_colors(_pixels(image), at, mirrored)
        else:
            colors[here] = [value ** (1 / 2.2) for value in material.diffuse_color[:3]]
        if mix is not None:
            at, amount = uv[here] * mix.other_place[::2] + mix.other_place[1::2], mix.amount
            if isinstance(amount, str):  # painted on the ground, as its colours' alpha
                alpha = light[here, 3:]
                amount = alpha if amount == "alpha" else 1.0 - alpha
            colors[here] = colors[here] * (1.0 - amount) + _soft_colors(
                other, at, [mix.other_wrap == "MIRROR"] * 2
            ) * amount
        if not is_new_image_material(material) and material.get("ship_uses_vertex_colors", False):
            lit[here] = False
            colors[here] *= light[here, :3]
    return colors.reshape(-1, 3, 3), lit.reshape(-1, 3), normal.reshape(-1, 3, 3)


def area_field(area):
    """The area's paint and ground, as core.grass keeps them. Kept until the paint or the ground's use changes."""
    mesh = area.data
    blends = area.ship_grass.root_blend > 0.0
    key = (tuple(map(tuple, area.matrix_world)), blends)
    found = _painted.get(area.name)
    if found is not None and found[0] == key:
        return found[1]
    mesh.calc_loop_triangles()
    points = np.empty(len(mesh.loop_triangles) * 3, dtype=np.int32)
    mesh.loop_triangles.foreach_get("vertices", points)
    points = points.reshape(-1, 3)
    places = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
    mesh.vertices.foreach_get("co", places)
    placed = np.array(Matrix.Translation((0.0, 0.0, -LIFT)) @ area.matrix_world)
    places = places.reshape(-1, 3) @ placed[:3, :3].T + placed[:3, 3]
    places = places[:, (0, 2, 1)] * (1.0, 1.0, -1.0) / GAME_SCALE
    tint = np.ones(3)
    layer, reference = mesh.color_attributes.get(COLOR_LAYER), area.get("ship_grass_reference")
    if layer is not None and layer.domain == "POINT" and reference is not None:
        colors = np.empty(len(layer.data) * 4, dtype=np.float32)
        layer.data.foreach_get("color_srgb", colors)
        tint = (colors.reshape(-1, 4)[:, :3] / np.maximum(np.array(reference), 0.02))[points]
    ground = {}
    if blends:
        ground = dict(zip(("ground", "lit", "normal"), ground_colors(area)))
    field = paint_field(
        places[points], np.array(_weights(area, PAINT_GROUP, 0.0))[points], tint,
        np.array(_weights(area, HEIGHT_GROUP, 0.5))[points], **ground,
    )
    _painted[area.name] = (key, field)
    return field


def _sizes(settings):
    return settings.size_min, max(settings.size_min, settings.size_max)


def update_preview(area):
    """Rebuild the plants shown for an area; returns how many there are."""
    return finish(preview_steps(area))


def preview_steps(area):
    """``update_preview`` in steps, as ``Stepped`` wants them."""
    yield 0.0, "Placing the plants"
    preview = next((child for child in area.children if child.get("ship_grass_preview")), None)
    if preview is None:
        preview = bpy.data.objects.new(area.name + "_Plants", bpy.data.meshes.new(area.name + "_Plants"))
        preview["ship_grass_preview"] = True
        preview.hide_select = True
        area.users_collection[0].objects.link(preview)
        preview.parent = area
    preview.matrix_parent_inverse = area.matrix_world.inverted()
    follow_plant(area)
    # Filled before it's shown: Blender draws in between. The plants shown until then stay.
    before, name = preview.data, area.name + "_Plants"
    mesh = bpy.data.meshes.new(name)
    try:
        grown = yield from _fill_preview(area, preview, mesh)
        preview.data = mesh
        bpy.data.meshes.remove(before)
        mesh.name = name
    except BaseException:  # also when it's stopped halfway
        bpy.data.meshes.remove(mesh)
        raise
    return grown


def _fill_preview(area, preview, mesh):
    """Put the plants in an empty mesh; returns how many there are in the game."""
    plant = area.ship_grass.plant
    vertices = plant_triangles(plant) if plant is not None and plant.type == "MESH" else []
    image = plant_image(plant)
    preview.hide_set(False)
    settings = area.ship_grass
    blend = settings.root_blend
    copies = scatter(
        area_field(area), settings.density, _sizes(settings), settings.seed, settings.variation,
        settings.height_variation,
    )
    yield 0.15, "Building the plants"
    grown = len(copies["rank"])
    area["ship_grass_count"] = grown
    most = min(MOST_SHOWN, MOST_SHOWN_VERTICES // max(len(vertices), 1))
    if grown > most:
        # An even pick, so the whole field is there, only thinner.
        chosen = np.argsort(copies["rank"], kind="stable")[:most]
        copies = {name: values[chosen] for name, values in copies.items()}
    shown = len(copies["rank"])
    area["ship_grass_shown"] = shown
    if not vertices or not shown:
        return grown
    shape = np.array([v[0] for v in vertices], dtype=np.float64)
    color = np.array([v[1] for v in vertices], dtype=np.float64)[:, :3]
    place, tint = copies["position"], copies["tint"][:, None, :]
    turn, size = (copies[name][:, None] for name in ("turn", "size"))
    # The same turn about +Y as the engine's.
    x = (shape[:, 0] * np.cos(turn) + shape[:, 2] * np.sin(turn)) * size + place[:, 0:1]
    y = shape[:, 1] * size + place[:, 1:2]
    z = (shape[:, 2] * np.cos(turn) - shape[:, 0] * np.sin(turn)) * size + place[:, 2:3]
    points = np.stack([x, -z, y], axis=-1).reshape(-1, 3) * GAME_SCALE
    count = len(points)
    yield 0.35, "Building the plants"
    mesh.vertices.add(count)
    mesh.vertices.foreach_set("co", points.astype(np.float32).ravel())
    mesh.loops.add(count)
    mesh.loops.foreach_set("vertex_index", np.arange(count, dtype=np.int32))
    mesh.polygons.add(count // 3)
    mesh.polygons.foreach_set("loop_start", np.arange(0, count, 3, dtype=np.int32))
    yield 0.55, "Colouring the plants"
    # Beside a picture the colour is a factor, which can be above 1: that takes a float colour.
    colors = mesh.color_attributes.new("Color", "BYTE_COLOR" if image is None else "FLOAT_COLOR", "POINT")
    rgba = np.ones((count, 4), dtype=np.float32)
    if image is None:
        rgba[:, :3] = np.clip(color[None] * tint / 255.0, 0.0, 1.0).reshape(-1, 3)
        colors.data.foreach_set("color_srgb", rgba.ravel())
    else:
        rgba[:, :3] = np.broadcast_to(tint ** 2.2, (shown, len(vertices), 3)).reshape(-1, 3)
        colors.data.foreach_set("color", rgba.ravel())
        uvs = mesh.uv_layers.new(name="UVMap")
        uv = np.array([(v[2][0], 1.0 - v[2][1]) for v in vertices], dtype=np.float32)
        uvs.data.foreach_set("uv", np.tile(uv, (shown, 1)).ravel())
    yield 0.7, "Colouring the plants"
    if blend > 0.0:
        below = np.ones((count, 4), dtype=np.float32)
        below[:, :3] = np.repeat(copies["ground"], len(vertices), axis=0)
        layer = mesh.color_attributes.new("Ground", "BYTE_COLOR", "POINT")
        layer.data.foreach_set("color_srgb", below.ravel())
        yield 0.8, "Colouring the plants"
        layer = mesh.attributes.new("Height", "FLOAT", "POINT")
        tall = np.maximum(shape[:, 1], 0.0) / max(shape[:, 1].max(), 1e-6)
        layer.data.foreach_set("value", np.tile(tall, shown).astype(np.float32))
    yield 0.95, "Showing the plants"
    mesh.update()
    if image is None and blend <= 0.0:
        material = _plant_material()
    else:
        material = _preview_material(preview.name, image, blend)
    mesh.materials.append(material)
    return grown


def _preview_material(name, image, blend):
    """The preview's own material: the picture cut out as in the game, times the paint, over the ground's colour."""
    material = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    material.use_nodes = True
    tree = material.node_tree
    tree.nodes.clear()

    def node(kind, x, y):
        made = tree.nodes.new(kind)
        made.location = (x, y)
        return made

    output, shader = node("ShaderNodeOutputMaterial", 560, 200), node("ShaderNodeBsdfPrincipled", 260, 200)
    tree.links.new(shader.outputs[0], output.inputs["Surface"])
    shader.inputs["Roughness"].default_value = 1.0
    paint = node("ShaderNodeVertexColor", -920, -40)
    paint.layer_name = "Color"
    color = paint.outputs["Color"]
    if image is not None:
        picture = node("ShaderNodeTexImage", -1000, 300)
        picture.image = image
        tinted = node("ShaderNodeMix", -500, 200)
        tinted.data_type, tinted.blend_type = "RGBA", "MULTIPLY"
        tinted.inputs[0].default_value = 1.0
        tree.links.new(picture.outputs["Color"], tinted.inputs[6])
        tree.links.new(color, tinted.inputs[7])
        color = tinted.outputs[2]
        cut = node("ShaderNodeMath", -60, -120)
        cut.operation = "GREATER_THAN"
        cut.inputs[1].default_value = 0.5
        tree.links.new(picture.outputs["Alpha"], cut.inputs[0])
        tree.links.new(cut.outputs[0], shader.inputs["Alpha"])
    if blend > 0.0:
        ground = node("ShaderNodeVertexColor", -500, -60)
        ground.layer_name = "Ground"
        height = node("ShaderNodeAttribute", -700, -240)
        height.attribute_name = "Height"
        fade = node("ShaderNodeMapRange", -500, -240)
        fade.interpolation_type = "SMOOTHSTEP"
        fade.inputs["From Max"].default_value = blend
        mixed = node("ShaderNodeMix", -60, 200)
        mixed.data_type = "RGBA"
        tree.links.new(height.outputs["Fac"], fade.inputs["Value"])
        tree.links.new(fade.outputs[0], mixed.inputs[0])
        tree.links.new(ground.outputs["Color"], mixed.inputs[6])
        tree.links.new(color, mixed.inputs[7])
        color = mixed.outputs[2]
    tree.links.new(color, shader.inputs["Base Color"])
    return material


def _plant_material():
    material = bpy.data.materials.get("Grass")
    if material is None:
        material = bpy.data.materials.new("Grass")
        material.use_nodes = True
        shader = next(node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
        shader.inputs["Roughness"].default_value = 1.0
        color = material.node_tree.nodes.new("ShaderNodeVertexColor")
        color.layer_name = "Color"
        color.location = (-220, 200)
        material.node_tree.links.new(color.outputs["Color"], shader.inputs["Base Color"])
    return material


def _new_tuft(collection):
    """The plant a new area starts with: an ordinary mesh, free to edit or replace."""
    corners = default_tuft()
    mesh = bpy.data.meshes.new("Grass Tuft")
    mesh.from_pydata(
        [(p[0] * GAME_SCALE, -p[2] * GAME_SCALE, p[1] * GAME_SCALE) for p, _color in corners],
        [], [(i, i + 1, i + 2) for i in range(0, len(corners), 3)],
    )
    colors = mesh.color_attributes.new("Color", "BYTE_COLOR", "POINT")
    for item, (_position, color) in zip(colors.data, corners):
        item.color_srgb = (*color[:3], 1.0)
    mesh.materials.append(_plant_material())
    plant = bpy.data.objects.new("Grass Tuft", mesh)
    collection.objects.link(plant)
    return plant


_waiting = set()


def _settings_changed(settings, _context):
    """Rebuilds the preview once a slider has stopped moving, not at every step of a drag."""
    area = settings.id_data
    if not is_area(area) or area.mode != "OBJECT":
        return
    name = area.name
    if name not in _waiting:
        _waiting.add(name)
        bpy.app.timers.register(lambda: _rebuild(name), first_interval=0.3)
    _changed_at[name] = time.monotonic()


_changed_at = {}


def _rebuild(name):
    still = 0.3 - (time.monotonic() - _changed_at.get(name, 0.0))
    if still > 0.01:
        return still
    _waiting.discard(name)
    area = bpy.data.objects.get(name)
    if not is_area(area) or area.mode != "OBJECT":
        return None
    for window in bpy.context.window_manager.windows:
        view = next((space for space in window.screen.areas if space.type == "VIEW_3D"), None)
        region = next((part for part in view.regions if part.type == "WINDOW"), None) if view else None
        if region is not None:
            with bpy.context.temp_override(window=window, area=view, region=region):
                if bpy.ops.ship_scene_modder.grass_rebuild("INVOKE_DEFAULT", area=name) == {"CANCELLED"}:
                    _waiting.add(name)
                    return 0.3  # something else is at work
            return None
    update_preview(area)
    return None


class SHIP_SCENEMODDER_OT_grass_rebuild(Stepped, Operator):
    bl_idname = "ship_scene_modder.grass_rebuild"
    bl_label = "Show the Plants Again"
    bl_options = {"INTERNAL"}

    area: StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    def steps(self, _context):
        area = bpy.data.objects.get(self.area)
        if is_area(area):
            yield from preview_steps(area)
        return {"FINISHED"}


class SHIP_SCENEMODDER_PG_GrassSound(PropertyGroup):
    sound: PointerProperty(type=bpy.types.Sound)


def _only_mesh(obj):
    """The one mesh inside a group (an empty, as imported models often come), else None."""
    meshes = [child for child in obj.children_recursive if child.type == "MESH"]
    return meshes[0] if len(meshes) == 1 else None


def _can_be_plant(_settings, obj):
    if obj.type != "MESH":
        return obj.type == "EMPTY" and _only_mesh(obj) is not None and _can_be_plant(_settings, _only_mesh(obj))
    return not is_area(obj) and not obj.get("ship_grass_preview") and "ship_actor" not in obj


def _plant_picked(settings, context):
    """A group picked as the plant stands for the mesh inside it."""
    for key in ("plant", "far_plant"):
        obj = getattr(settings, key)
        if obj is not None and obj.type != "MESH":
            setattr(settings, key, _only_mesh(obj))
            return
    _settings_changed(settings, context)


class SHIP_SCENEMODDER_PG_Grass(PropertyGroup):
    scene: StringProperty(options={"HIDDEN"})
    folder: StringProperty(options={"HIDDEN"})
    plant: PointerProperty(
        name="Plant", type=bpy.types.Object, update=_plant_picked, poll=_can_be_plant,
        description="The mesh that grows here. Its vertex colours are its colours in the game",
    )
    far_plant: PointerProperty(
        name="Far Plant", type=bpy.types.Object, update=_plant_picked, poll=_can_be_plant,
        description=(
            "Optional: a simpler version of your plant, as big as the plant itself, with as few triangles as you can. "
            "The game shows it far away, and grass with a far plant reaches twice as far"
        ),
    )
    far_from: FloatProperty(
        name="Far From", default=15.0, min=2.0, soft_max=40.0, max=100.0,
        description=(
            "How far from the camera the far plant takes over, in Blender's units (Link is about half a unit tall). "
            "Closer by when there is a lot of grass in view"
        ),
    )
    far_density: FloatProperty(
        name="Far Density", default=1.0, min=0.05, max=1.0, subtype="FACTOR",
        description=(
            "How many of the plants are left where the far plant takes over: 1 all of them, 0.5 half. Lower it if the "
            "grass looks too thick far away"
        ),
    )
    density: FloatProperty(
        name="Density", default=8.0, min=0.1, soft_max=40.0, max=200.0, update=_settings_changed,
        description="Plants on one square metre where the paint is strongest",
    )
    size_min: FloatProperty(
        name="Smallest", default=0.8, min=0.05, max=10.0, update=_settings_changed,
        description="Size of the plants where the height is painted blue (1: as modelled)",
    )
    size_max: FloatProperty(
        name="Largest", default=1.3, min=0.05, max=10.0, update=_settings_changed,
        description="Size of the plants where the height is painted red (1: as modelled)",
    )
    height_variation: FloatProperty(
        name="Height Variation", default=0.15, min=0.0, max=1.0, subtype="FACTOR", update=_settings_changed,
        description="0: exactly as tall as painted. 1: any size from Smallest to Largest, whatever is painted",
    )
    variation: FloatProperty(
        name="Colour Variation", default=0.15, min=0.0, max=0.6, subtype="FACTOR", update=_settings_changed
    )
    root_blend: FloatProperty(
        name="Root Blend", default=0.0, min=0.0, max=1.0, subtype="FACTOR", update=_settings_changed,
        description=(
            "How far up the plants take on the colour of the ground they stand on. 0: not at all. "
            "1: it fades out at the tips"
        ),
    )
    sway: FloatProperty(
        name="Sway", default=1.0, min=0.0, max=1.0, subtype="FACTOR",
        description="How much the wind will move these plants (the game doesn't use it yet)",
    )
    seed: IntProperty(name="Arrangement", default=0, min=0, update=_settings_changed)
    brushes: CollectionProperty(type=SHIP_SCENEMODDER_PG_GrassSound)
    rustles: CollectionProperty(type=SHIP_SCENEMODDER_PG_GrassSound)


class SHIP_SCENEMODDER_OT_grass_area(Operator):
    bl_idname = "ship_scene_modder.grass_area"
    bl_label = "New Grass Area"
    bl_description = (
        "Lay a paintable area over the selected faces of the ground (in Edit Mode), "
        "or over the whole object (in Object Mode)"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return (
            obj is not None and obj.type == "MESH" and context.mode in {"OBJECT", "EDIT_MESH"}
            and not is_area(obj) and not obj.get("ship_grass_preview")
        )

    def execute(self, context):
        ground = context.active_object
        settings = context.scene.ship_scene_modder
        scene = settings.scene_name.strip()
        if not scene or settings.asset_kind not in {"", "scene", "room"}:
            self.report({"ERROR"}, "Grass grows in scenes: choose the scene or room in the asset list first")
            return {"CANCELLED"}
        only_selected = context.mode == "EDIT_MESH"
        if only_selected:
            bpy.ops.object.mode_set(mode="OBJECT")
        work = bmesh.new()
        work.from_mesh(ground.data)
        if only_selected:
            bmesh.ops.delete(work, geom=[face for face in work.faces if not face.select], context="FACES")
        if not work.faces:
            work.free()
            self.report({"ERROR"}, "Select the ground faces where grass should grow")
            return {"CANCELLED"}
        work.transform(ground.matrix_world)
        # Its picture and colours stay, so the ground can be seen while painting.
        for layer in list(work.verts.layers.deform.values()):
            work.verts.layers.deform.remove(layer)
        bmesh.ops.remove_doubles(work, verts=work.verts, dist=0.001)
        bmesh.ops.triangulate(work, faces=work.faces)
        # Big grounds get coarser paint, so Blender stays quick.
        finest = max(FINEST, (2.5 * sum(face.calc_area() for face in work.faces) / MOST_FACES) ** 0.5)
        for _ in range(12):
            long = [edge for edge in work.edges if edge.calc_length() > finest * 1.5]
            if not long:
                break
            bmesh.ops.subdivide_edges(work, edges=long, cuts=1)
            bmesh.ops.triangulate(work, faces=work.faces)
        mesh = bpy.data.meshes.new(f"{scene}_GrassArea")
        work.to_mesh(mesh)
        work.free()
        for slot in ground.material_slots:
            mesh.materials.append(slot.material)
        name = f"{scene}_Grass"
        collection = bpy.data.collections.get(name)
        if collection is None:
            collection = bpy.data.collections.new(name)
            context.scene.collection.children.link(collection)
        area = bpy.data.objects.new(f"{scene}_GrassArea", mesh)
        area.location.z = LIFT
        area.hide_render = True
        collection.objects.link(area)
        area.vertex_groups.new(name=PAINT_GROUP)
        area.ship_grass.scene = scene
        area.ship_grass.folder = settings.asset_scope or "scenes/nonmq"
        plant = next((obj for obj in collection.objects if obj.name.startswith("Grass Tuft")), None)
        if plant is None:
            plant = _new_tuft(collection)
            center = sum((vertex.co for vertex in mesh.vertices), mesh.vertices[0].co * 0) / len(mesh.vertices)
            plant.location = (center.x, center.y, max(vertex.co.z for vertex in mesh.vertices) + 1.0)
        area.ship_grass.plant = plant
        for obj in context.selected_objects:
            obj.select_set(False)
        area.select_set(True)
        context.view_layer.objects.active = area
        context.view_layer.update()
        bpy.ops.ship_scene_modder.grass_paint("INVOKE_DEFAULT")
        return {"FINISHED"}


PAINT_MODES = {"PAINT_WEIGHT", "PAINT_VERTEX"}
LAYERS = (
    ("WHERE", "Where", "Where the plants grow: red is thick, blue is none"),
    ("HEIGHT", "Height", "How tall they grow: red is the largest, blue is the smallest"),
    ("COLOUR", "Colour", "The colour they take on. The colour it starts with leaves the plant's own colours"),
)


def painting_layer(context):
    area = grass_area(context)
    if area is None or context.mode not in PAINT_MODES:
        return None
    if context.mode == "PAINT_VERTEX":
        return "COLOUR"
    group = area.vertex_groups.active
    return "HEIGHT" if group is not None and group.name == HEIGHT_GROUP else "WHERE"


class SHIP_SCENEMODDER_OT_grass_paint(Stepped, Operator):
    bl_idname = "ship_scene_modder.grass_paint"
    bl_label = "Paint Grass"
    bl_description = "Paint the grass. Press again to see the plants"
    bl_options = {"REGISTER", "UNDO"}

    layer: bpy.props.EnumProperty(items=LAYERS, default="WHERE")

    @classmethod
    def description(cls, _context, properties):
        return next(text for key, _label, text in LAYERS if key == properties.layer) + ". Press again to see the plants"

    @classmethod
    def poll(cls, context):
        return grass_area(context) is not None and context.mode in {"OBJECT"} | PAINT_MODES

    def steps(self, context):
        area = grass_area(context)
        if context.mode in PAINT_MODES:
            bpy.ops.object.mode_set(mode="OBJECT")
            forget_paint(area)
            area.display_type = "WIRE"
            count = yield from preview_steps(area)
            self.report({"INFO"}, f"{count:,} plants")
            return {"FINISHED"}
        context.view_layer.objects.active = area
        area.display_type = "TEXTURED"
        ensure_layers(area)
        # Scenes imported before the importer did this.
        path = game_archive(context)
        if path is not None and path.is_file():
            folder = f"{area.ship_grass.folder}/{area.ship_grass.scene}"
            if not mixes_known(path, folder):
                yield 0.1, "Loading the ground's textures", True
            show_both_textures(area.data.materials, path, folder)
        _paint_on(context, area, self.layer)
        return {"FINISHED"}


def _paint_on(context, area, layer):
    """Start painting a layer, also from another one."""
    if layer == "COLOUR":
        area.data.color_attributes.active_color = area.data.color_attributes[COLOR_LAYER]
        bpy.ops.object.mode_set(mode="VERTEX_PAINT")
        _show_paint(context)
    else:
        area.vertex_groups.active = area.vertex_groups[HEIGHT_GROUP if layer == "HEIGHT" else PAINT_GROUP]
        bpy.ops.object.mode_set(mode="WEIGHT_PAINT")
        _show_ground(context)
    # Without their picture, the plants would be plain cards in front of the colour.
    hidden = layer == "COLOUR" and plant_image(area.ship_grass.plant) is not None
    for child in area.children:
        if child.get("ship_grass_preview"):
            child.hide_set(hidden)


class SHIP_SCENEMODDER_OT_grass_switch(Operator):
    bl_idname = "ship_scene_modder.grass_switch"
    bl_label = "Switch Between Where and Height"
    bl_description = "Keep painting on another layer of the grass"
    bl_options = {"REGISTER", "UNDO"}

    layer: bpy.props.EnumProperty(
        items=(("OTHER", "The Other One", "Height while painting Where, and Where while painting Height"), *LAYERS),
        default="OTHER", options={"SKIP_SAVE"},
    )

    @classmethod
    def description(cls, _context, properties):
        return next((text for key, _label, text in LAYERS if key == properties.layer), (
            "Switch between painting where the grass grows and how tall it grows, without pressing Done Painting. "
            "Or press X with the mouse over the 3D view"
        ))

    @classmethod
    def poll(cls, context):
        return painting_layer(context) is not None

    def execute(self, context):
        now = painting_layer(context)
        layer = self.layer if self.layer != "OTHER" else "WHERE" if now == "HEIGHT" else "HEIGHT"
        if layer != now:
            area = grass_area(context)
            ensure_layers(area)
            _paint_on(context, area, layer)
        name = next(label for key, label, _text in LAYERS if key == layer)
        self.report({"INFO"}, f"Painting {name}")
        _banner.show(name.upper())
        return {"FINISHED"}


class _Banner:
    """A word in large letters at the top of the 3D view, for a moment."""

    SHOWN, FADE = 2.0, 0.4  # seconds, the second as part of the first

    def __init__(self):
        self.text, self.until, self.handle = "", 0.0, None
        self.timer = self._step  # the same object every time, or Blender doesn't know it again

    def show(self, text):
        self.text, self.until = text, time.monotonic() + self.SHOWN
        if self.handle is None:
            self.handle = bpy.types.SpaceView3D.draw_handler_add(self._draw_view, (), "WINDOW", "POST_PIXEL")
        if not bpy.app.timers.is_registered(self.timer):
            bpy.app.timers.register(self.timer)
        redraw_views()

    def hide(self):
        if bpy.app.timers.is_registered(self.timer):
            bpy.app.timers.unregister(self.timer)
        if self.handle is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self.handle, "WINDOW")
            self.handle = None

    def _step(self):
        redraw_views()
        left = self.until - time.monotonic()
        if left > 0.0:
            return max(left - self.FADE, 0.03)
        self.hide()
        return None

    def _draw_view(self):
        context = bpy.context
        if painting_layer(context) is None:
            return
        # The bars and side panels can lie over the view.
        view = context.region
        left, right, top = view.x, view.x + view.width, view.y + view.height
        for region in context.area.regions:
            if region.width <= 1 or region.height <= 1:
                continue  # closed
            if region.type in {"HEADER", "TOOL_HEADER"} and region.alignment == "TOP":
                top = min(top, region.y)
            elif region.type == "TOOLS":
                left = max(left, region.x + region.width)
            elif region.type == "UI":
                right = min(right, region.x)
        self.draw((left + right) / 2 - view.x, top - view.y, context.preferences.system.ui_scale)

    def draw(self, middle, top, scale):
        import blf

        alpha = min(max((self.until - time.monotonic()) / self.FADE, 0.0), 1.0)
        blf.size(0, 56.0 * scale)
        width, height = blf.dimensions(0, self.text)
        blf.position(0, middle - width / 2, top - height - 24.0 * scale, 0.0)
        blf.enable(0, blf.SHADOW)  # readable on bright and dark ground
        blf.shadow(0, 6, 0.0, 0.0, 0.0, alpha)
        blf.shadow_offset(0, 0, 0)
        blf.color(0, 1.0, 1.0, 1.0, alpha)
        blf.draw(0, self.text)
        blf.disable(0, blf.SHADOW)


_banner = _Banner()


class SHIP_SCENEMODDER_OT_grass_fill(Operator):
    bl_idname = "ship_scene_modder.grass_fill"
    bl_label = "Fill"
    bl_description = "Paint the whole area at once"
    bl_options = {"REGISTER", "UNDO"}

    layer: bpy.props.EnumProperty(items=LAYERS, default="WHERE")
    weight: FloatProperty(default=1.0, min=0.0, max=1.0)

    @classmethod
    def description(cls, _context, properties):
        if properties.layer == "COLOUR":
            return "Start over with the plant's own colours"
        if properties.layer == "HEIGHT":
            return "Every plant halfway between Smallest and Largest"
        return "Grass everywhere" if properties.weight > 0.0 else "No grass anywhere"

    @classmethod
    def poll(cls, context):
        return grass_area(context) is not None and context.mode in {"OBJECT"} | PAINT_MODES

    def execute(self, context):
        area = grass_area(context)
        ensure_layers(area)
        if self.layer == "COLOUR":
            fill_color(area, plant_color(area.ship_grass.plant))
        else:
            group = HEIGHT_GROUP if self.layer == "HEIGHT" else PAINT_GROUP
            area.vertex_groups[group].add(range(len(area.data.vertices)), self.weight, "REPLACE")
        forget_paint(area)
        if context.mode == "OBJECT":
            update_preview(area)
        return {"FINISHED"}


def _show_ground(context):
    """Let the ground's picture show through the paint."""
    space = context.space_data
    if space is None or space.type != "VIEW_3D":
        return
    if space.shading.type in {"SOLID", "WIREFRAME"}:
        space.shading.type = "MATERIAL"
    space.overlay.weight_paint_mode_opacity = min(space.overlay.weight_paint_mode_opacity, 0.5)


def _show_paint(context):
    """Show the colour being painted."""
    space = context.space_data
    if space is not None and space.type == "VIEW_3D":
        space.shading.type = "SOLID"
        space.shading.color_type = "VERTEX"


# The sounds a grass area has: (where they are kept, title, what they are)
SOUND_KINDS = (
    ("brushes", "Brushing Against Link", (
        "Sounds of grass brushing against Link, on top of his footsteps where the grass is taller than his "
        "knees. Each step plays a short piece of one of them, picked at random"
    )),
    ("rustles", "Rustling in the Wind", (
        "Recordings of grass rustling, up to a minute long. They play one after another near the grass, and get "
        "louder when a gust passes through it"
    )),
)


def _game_sound(sound):
    """A sound of the file as the game plays it."""
    import aud

    try:
        # Read from a file: Blender has no sounds of its own ready when it runs without a window or with audio off.
        with tempfile.TemporaryDirectory() as folder:
            path = Path(bpy.path.abspath(sound.filepath))
            if sound.packed_file is not None:
                path = Path(folder) / ("sound" + path.suffix)
                path.write_bytes(sound.packed_file.data)
            samples = aud.Sound(str(path)).rechannel(1).resample(SOUND_RATE, 3).data()
    except (aud.error, OSError) as error:
        raise ValueError(f"The sound {sound.name} can't be read: {error}") from error
    try:
        return ready_sound(samples[:, 0])
    except ValueError as error:
        raise ValueError(f"The sound {sound.name} {error}") from error


class SHIP_SCENEMODDER_OT_grass_sounds_add(Operator):
    bl_idname = "ship_scene_modder.grass_sounds_add"
    bl_label = "Add Sounds"
    bl_options = {"REGISTER", "UNDO"}

    kind: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    files: CollectionProperty(type=OperatorFileListElement, options={"HIDDEN", "SKIP_SAVE"})
    directory: StringProperty(subtype="DIR_PATH", options={"HIDDEN"})
    filter_folder: BoolProperty(default=True, options={"HIDDEN"})
    filter_sound: BoolProperty(default=True, options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return grass_area(context) is not None

    @classmethod
    def description(cls, _context, properties):
        return next((text for kind, _label, text in SOUND_KINDS if kind == properties.kind), "Add sounds")

    def invoke(self, context, _event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        sounds, added = getattr(grass_area(context).ship_grass, self.kind), 0
        for file in self.files:
            path = Path(self.directory) / file.name
            if not path.is_file():
                continue
            sound = None
            try:
                sound = bpy.data.sounds.load(str(path))
                _game_sound(sound)
                sound.pack()  # the .blend keeps it, even if the file moves
            except (RuntimeError, ValueError) as error:
                if sound is not None:
                    bpy.data.sounds.remove(sound)
                self.report({"ERROR"}, str(error))
                continue
            sounds.add().sound = sound
            added += 1
        return {"FINISHED"} if added else {"CANCELLED"}


class SHIP_SCENEMODDER_OT_grass_sounds_remove(Operator):
    bl_idname = "ship_scene_modder.grass_sounds_remove"
    bl_label = "Remove Sound"
    bl_description = "Take this sound off the grass"
    bl_options = {"REGISTER", "UNDO"}

    kind: StringProperty(options={"HIDDEN"})
    index: IntProperty(options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return grass_area(context) is not None

    def execute(self, context):
        getattr(grass_area(context).ship_grass, self.kind).remove(self.index)
        return {"FINISHED"}


def _far_plant(settings):
    """The far plant as ``pack_grass`` wants it, or None."""
    plant = settings.far_plant
    vertices = plant_triangles(plant) if plant is not None and plant.type == "MESH" else []
    if not vertices:
        return None
    image = plant_image(plant)
    same = image is not None and image == plant_image(settings.plant) and len(plant_images(plant)) == 1
    return {
        "vertices": vertices, "texture": "same" if same else plant_texture(plant),
        "distance": settings.far_from / GAME_SCALE, "density": settings.far_density,
    }


def grass_modifications(scene):
    """``grass_steps`` at once."""
    return finish(grass_steps(scene))


def grass_steps(scene):
    """``(modifications, report lines)`` for every grass area painted for a scene, in steps."""
    plants, sounds, total, folder = [], [], 0, "scenes/nonmq"
    for area in sorted((obj for obj in bpy.context.scene.objects if is_area(obj)), key=lambda obj: obj.name):
        settings = area.ship_grass
        if settings.scene != scene or settings.plant is None:
            continue
        yield 0.0, "Writing painted grass"
        forget_paint(area)  # the paint as it is now, even while painting
        follow_plant(area)
        vertices, field = plant_triangles(settings.plant), area_field(area)
        if not vertices or not len(field):
            continue
        folder = settings.folder or folder
        yield 0.1, "Lighting the grass like the ground"
        field = light_like_ground(field, area)
        yield 0.6, "Writing painted grass"
        look = {
            "density": settings.density, "size": _sizes(settings), "seed": settings.seed,
            "variation": settings.variation, "height_variation": settings.height_variation,
        }
        total += len(scatter(field, **look)["rank"])
        plants.append({
            "vertices": vertices, "field": field, "sway": settings.sway, "root_blend": settings.root_blend,
            "texture": plant_texture(settings.plant), "far": _far_plant(settings), **look,
        })
        sounds.append([
            [_game_sound(entry.sound) for entry in getattr(settings, kind) if entry.sound is not None]
            for kind, _label, _text in SOUND_KINDS
        ])
    if not plants:
        return {}, []
    if sum(len(plant["field"]) for plant in plants) > MAX_TRIANGLES:
        raise ValueError("There is too much painted ground in this scene. Paint fewer or smaller grass areas.")
    changes = {resource_path(scene, folder): blob_resource(pack_grass(plants))}
    lines = [f"{total:,} plants (they need the Artist Hub build of 2S2H)"]
    # Always written, so another mod's sounds never play on this grass.
    changes[sounds_path(scene, folder)] = blob_resource(pack_sounds(sounds))
    count = sum(len(kind) for plant in sounds for kind in plant)
    if count:
        lines.append(f"{count} grass sounds")
    return changes, lines


def draw_grass(layout, context):
    """The panel's grass box."""
    box = layout.box()
    box.label(text="Painted Grass", icon="OUTLINER_OB_CURVES")
    draw_loading(box, "ship_scene_modder.grass_paint", "ship_scene_modder.grass_rebuild")
    area = grass_area(context)
    if area is None:
        column = box.column(align=True)
        column.label(text="Select the ground, or some of its")
        column.label(text="faces in Edit Mode.")
        box.operator("ship_scene_modder.grass_area", icon="ADD")
        return
    layer = painting_layer(context)
    if layer is not None:
        row = box.row(align=True)
        for key, label, _text in LAYERS:
            row.operator("ship_scene_modder.grass_switch", text=label, depress=key == layer).layer = key
        if layer != "COLOUR":
            toggle = box.operator("ship_scene_modder.grass_switch", text="Toggle Between Where/Height", icon="EVENT_X")
            toggle.layer = "OTHER"
        label = next(text for key, _label, text in LAYERS if key == layer)
        box.label(text=label.split(":")[0] + ":" if ":" in label else label)
        if ":" in label:
            lines = box.column(align=True)
            for line in label.split(": ")[1].split(", "):  # on their own lines, or a narrow panel cuts them off
                lines.label(text=line.capitalize())
        done = box.operator("ship_scene_modder.grass_paint", text="Done Painting", icon="CHECKMARK", depress=True)
        done.layer = layer
        row = box.row(align=True)
        if layer == "WHERE":
            for text, weight in (("Fill All", 1.0), ("Clear All", 0.0)):
                fill = row.operator("ship_scene_modder.grass_fill", text=text)
                fill.layer, fill.weight = layer, weight
        else:
            fill = row.operator("ship_scene_modder.grass_fill", text="Start Over")
            fill.layer, fill.weight = layer, 0.5
        return
    box.label(text="Paint:")
    row = box.row(align=True)
    for key, label, _text in LAYERS:
        row.operator("ship_scene_modder.grass_paint", text=label, icon="BRUSH_DATA").layer = key
    settings = area.ship_grass
    box.prop(settings, "plant")
    box.prop(settings, "far_plant")
    if settings.far_plant is not None:
        box.prop(settings, "far_from")
        box.prop(settings, "far_density")
    box.prop(settings, "density")
    sizes = box.row(align=True)
    sizes.prop(settings, "size_min")
    sizes.prop(settings, "size_max")
    box.prop(settings, "height_variation")
    box.prop(settings, "variation")
    box.prop(settings, "root_blend")
    box.prop(settings, "seed")
    for kind, label, _text in SOUND_KINDS:
        column = box.column(align=True)
        column.label(text=label + ":")
        for index, entry in enumerate(getattr(settings, kind)):
            row = column.row(align=True)
            row.label(text=entry.sound.name if entry.sound else "Missing sound", icon="SOUND")
            remove = row.operator("ship_scene_modder.grass_sounds_remove", text="", icon="X")
            remove.kind, remove.index = kind, index
        column.operator("ship_scene_modder.grass_sounds_add", icon="ADD").kind = kind
    count = int(area.get("ship_grass_count", 0))
    shown = int(area.get("ship_grass_shown", count))
    box.label(text=f"{count:,} plants in the game")
    if shown < count:
        box.label(text=f"{shown:,} shown in Blender")


_shortcuts = []


def register_properties():
    bpy.utils.register_class(SHIP_SCENEMODDER_PG_GrassSound)
    bpy.utils.register_class(SHIP_SCENEMODDER_PG_Grass)
    bpy.types.Object.ship_grass = PointerProperty(type=SHIP_SCENEMODDER_PG_Grass)
    keys = bpy.context.window_manager.keyconfigs.addon
    if keys is not None:  # it can be, without a window
        # Blender has nothing on X here, and it swaps the two colours in its other paint modes.
        keymap = keys.keymaps.new(name="Weight Paint", space_type="EMPTY")
        _shortcuts.append((keymap, keymap.keymap_items.new("ship_scene_modder.grass_switch", "X", "PRESS")))


def unregister_properties():
    _banner.hide()
    for keymap, item in _shortcuts:
        keymap.keymap_items.remove(item)
    _shortcuts.clear()
    if hasattr(bpy.types.Object, "ship_grass"):
        del bpy.types.Object.ship_grass
        bpy.utils.unregister_class(SHIP_SCENEMODDER_PG_Grass)
        bpy.utils.unregister_class(SHIP_SCENEMODDER_PG_GrassSound)


CLASSES = (
    SHIP_SCENEMODDER_OT_grass_area,
    SHIP_SCENEMODDER_OT_grass_paint,
    SHIP_SCENEMODDER_OT_grass_switch,
    SHIP_SCENEMODDER_OT_grass_rebuild,
    SHIP_SCENEMODDER_OT_grass_fill,
    SHIP_SCENEMODDER_OT_grass_sounds_add,
    SHIP_SCENEMODDER_OT_grass_sounds_remove,
)
