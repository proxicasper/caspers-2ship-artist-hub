"""Metallic, roughness, occlusion and emission for the Artist Hub engine build.

The settings are the material's own Principled BSDF sliders or images; exporting packs them
into `<texture>_orm` and `<texture>_glow` resources next to the texture (see core/material_map.py).
"""

import bpy
import numpy
from bpy.props import EnumProperty
from bpy.types import Operator

from ..core.material_map import match_sizes, pack_emission, pack_material_map, srgb_to_linear
from ..core.tex_codec import encode_rgba32_resource, write_png_rgba
from .op_paint import _basename, image_rgba, map_notes, map_target, normal_map_material

# Occlusion has no Principled socket, so it lives in an image node with this name (or label).
OCCLUSION_NAMES = {"occlusion", "ambient occlusion", "ao"}
GLTF_OUTPUT = "glTF Material Output"

CHANNELS = {
    "metal": ("Metallic", "Metallic", "How metallic the surface is: 0 for cloth, skin and wood, 1 for metal"),
    "rough": ("Roughness", "Roughness", "How blurred its reflections are: 0 mirror-smooth, 1 matte, as the game draws it"),
    "glow": ("Emission", "Emission Color", "Light the surface gives off by itself, in its own colours"),
    "occlusion": ("Occlusion", None, "Dark areas where less light gets in, such as folds and gaps"),
}


def principled(material):
    if material is None or material.node_tree is None:
        return None
    return next((node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED"), None)


def occlusion_node(material):
    return next(
        (
            node for node in material.node_tree.nodes
            if node.type == "TEX_IMAGE" and node.image is not None
            and OCCLUSION_NAMES & {node.name.lower(), node.label.lower()}
        ),
        None,
    )


def channel_image(material, channel):
    """The image directly connected to a channel, for the sidebar."""
    if channel == "occlusion":
        node = occlusion_node(material)
        return node.image if node is not None else None
    socket = principled(material).inputs[CHANNELS[channel][1]]
    node = socket.links[0].from_node if socket.links else None
    return node.image if node is not None and node.type == "TEX_IMAGE" else None


def has_material_map(material):
    """True once Add Material Map was used, an image is connected to one of the channels, or a
    slider was moved from where Blender starts it (roughness 0.5, no metal)."""
    shader = principled(material)
    if shader is None:
        return False
    return bool(material.get("ship_material_map")) or occlusion_node(material) is not None or any(
        shader.inputs[socket].links or abs(shader.inputs[socket].default_value - start) > 1e-4
        for socket, start in (("Metallic", 0.0), ("Roughness", 0.5))
    )


class MaterialError(ValueError):
    """Something in a material that a game can't use, in words for the export report."""


# --- is an image laid out the way the game lays out the material's texture?


def source_of(socket):
    """The output connected to a socket, looking through reroutes; None when nothing is."""
    while socket.links:
        link = socket.links[0]
        if link.is_muted or not link.is_valid:
            return None
        if link.from_node.type != "REROUTE":
            return link.from_socket
        socket = link.from_node.inputs[0]
    return None


def _moving_nodes(tree):
    """Text of every animated or driven property's path, to look node names up in."""
    animation = tree.animation_data
    if animation is None:
        return ""
    return "".join(curve.data_path for curve in animation.drivers) + (
        "keyed" if animation.action is not None else ""
    )


def _expression(socket, moving):
    """What a UV node chain computes, as nested tuples. Unknown nodes give ("?",)."""
    source = source_of(socket)
    if source is None:
        value = socket.default_value
        return ("value", *value) if hasattr(value, "__len__") else round(float(value), 5)
    node = source.node
    if node.mute or f'nodes["{node.name}"]' in moving or "keyed" in moving:
        return ("?",)
    if node.type == "MATH" and not node.use_clamp:
        count = 3 if node.operation == "WRAP" else 1 if node.operation == "ARCCOSINE" else 2
        return (node.operation, *(_expression(node.inputs[i], moving) for i in range(count)))
    if node.type == "COMBXYZ":
        return ("COMBINE", *(_expression(node.inputs[i], moving) for i in range(3)))
    if node.type == "SEPXYZ":
        return (_expression(node.inputs[0], moving), list(node.outputs).index(source))
    if node.type == "UVMAP":
        return ("UV",) if node.uv_map in ("", "UVMap") else ("?",)
    if node.type == "TEX_COORD" and source.name == "UV":
        return ("UV",)
    if node.type == "NEW_GEOMETRY" and source.name == "Normal":
        return ("NORMAL",)
    if node.type == "VECT_TRANSFORM" and (node.convert_from, node.convert_to) == ("WORLD", "CAMERA"):
        return ("VIEW", _expression(node.inputs[0], moving))
    if node.type == "MAPPING" and node.vector_type in ("POINT", "VECTOR", "TEXTURE"):
        wanted = {"Location": 0.0, "Rotation": 0.0, "Scale": 1.0}
        if all(
            not node.inputs[name].links and all(abs(v - value) < 1e-6 for v in node.inputs[name].default_value)
            for name, value in wanted.items() if name in node.inputs
        ):
            return _expression(node.inputs["Vector"], moving)
    return ("?",)


def _is_view_expression(value):
    return not isinstance(value, tuple) or (value[0] != "?" and value != ("UV",) and all(
        _is_view_expression(part) for part in value if isinstance(part, tuple)
    ))


def _game_axis(value, axis, texgen):
    """True for one axis of the importer's own texture addressing (see _uv_address_nodes)."""
    if axis == 1:
        if value[0] != "SUBTRACT" or value[1] != 1.0:
            return False
        value = value[2]
    if not isinstance(value, tuple) or value[0] != "DIVIDE":
        return False
    texel, size = value[1], value[2]
    if not isinstance(texel, tuple):
        return False
    if texgen:
        return _is_view_expression(texel)
    if texel[0] == "PINGPONG" or (texel[0] == "WRAP" and texel[3] == 0.0):
        texel = texel[1]
    if texel[0] == "MINIMUM" and isinstance(texel[1], tuple) and texel[1][0] == "MAXIMUM" and texel[1][2] == 0.0:
        texel = texel[1][1]
    if texel[0] == "MULTIPLY" and texel[2] == 0.0:
        texel = texel[1]
    base = (("UV",), 0) if axis == 0 else ("SUBTRACT", 1.0, (("UV",), 1))
    return texel == ("MULTIPLY", base, size)


def shows_like_the_game(node, material):
    """True when an image node is laid out the way the game lays out the material's texture."""
    if node.projection != "FLAT":
        return False
    vector = node.inputs["Vector"]
    moving = _moving_nodes(node.id_data)
    if source_of(vector) is None:
        return node.extension == "REPEAT"
    value = _expression(vector, moving)
    if value == ("UV",):
        return node.extension == "REPEAT"
    if not isinstance(value, tuple) or value[0] != "COMBINE":
        return False
    texgen = bool(material.get("ship_uv_texgen", 0))
    return all(isinstance(value[i + 1], tuple) and _game_axis(value[i + 1], i, texgen) for i in range(2))


def check_layout(node, material):
    if not shows_like_the_game(node, material):
        raise MaterialError(
            f"“{node.image.name}” is moved, scaled or projected by its nodes, which the game ignores; "
            "change the mesh's UVs instead"
        )


# --- reading the Principled BSDF's inputs


def _image_channel(image, output):
    width, height, rgba = image_rgba(image)
    pixels = numpy.frombuffer(rgba, dtype=numpy.uint8).reshape(height, width, 4) / 255.0
    if output in ("Red", "Green", "Blue"):
        return pixels[:, :, ("Red", "Green", "Blue").index(output)]
    if output == "Alpha":
        return pixels[:, :, 3]
    # How Blender turns a colour into a number.
    return pixels[:, :, 0] * 0.2126 + pixels[:, :, 1] * 0.7152 + pixels[:, :, 2] * 0.0722


def _value(socket, material, output=None):
    """A socket's value: a number, or a 2-D array when an image is connected."""
    source = source_of(socket)
    if source is None:
        value = socket.default_value
        if socket.type == "RGBA":
            index = ("Red", "Green", "Blue").index(output) if output else None
            return value[index] if output else value[0] * 0.2126 + value[1] * 0.7152 + value[2] * 0.0722
        return float(value)
    node = source.node
    if not node.mute:
        if node.type == "TEX_IMAGE" and node.image is not None:
            check_layout(node, material)
            return _image_channel(node.image, "Alpha" if source.name == "Alpha" else output)
        if node.type == "RGBTOBW":
            return _value(node.inputs[0], material)
        if node.type == "VALUE":
            return float(node.outputs[0].default_value)
        if node.type == "SEPARATE_COLOR" and node.mode == "RGB":
            return _value(node.inputs[0], material, source.name)
        if node.type == "INVERT" and not node.inputs[0].links and node.inputs[0].default_value == 1.0:
            return 1.0 - _value(node.inputs[1], material, output)
        if node.type == "MATH" and node.operation in ("MULTIPLY", "ADD", "SUBTRACT"):
            _width, _height, (a, b) = match_sizes([_value(node.inputs[i], material) for i in (0, 1)])
            result = a * b if node.operation == "MULTIPLY" else a + b if node.operation == "ADD" else a - b
            return numpy.clip(result, 0.0, 1.0) if node.use_clamp else result
    raise MaterialError(f"the “{node.bl_label}” node on {socket.name} isn't used; bake the result to an image")


def _color(socket, material):
    """A colour socket's three linear channels: numbers, or 2-D arrays when an image is connected."""
    source = source_of(socket)
    if source is None:
        return tuple(socket.default_value[:3])
    node = source.node
    if node.type == "RGB":
        return tuple(node.outputs[0].default_value[:3])
    if node.type == "TEX_IMAGE" and node.image is not None and not node.mute and source.name == "Color":
        check_layout(node, material)
        channels = tuple(_image_channel(node.image, name) for name in ("Red", "Green", "Blue"))
        if node.image.colorspace_settings.name == "sRGB":
            channels = tuple(srgb_to_linear(channel) for channel in channels)
        return channels
    raise MaterialError(f"the “{node.bl_label}” node on {socket.name} isn't used; bake the result to an image")


def _occlusion(material):
    node = occlusion_node(material)
    if node is not None:
        # An image that packs several channels (the usual "ORM" layout) keeps occlusion in red.
        split = any(link.to_node.type == "SEPARATE_COLOR" for link in node.outputs["Color"].links)
        return _image_channel(node.image, "Red" if split else None)
    # Where Blender's glTF exporter looks for it.
    for group in material.node_tree.nodes:
        if group.type == "GROUP" and group.node_tree is not None and group.node_tree.name.startswith(GLTF_OUTPUT):
            socket = group.inputs.get("Occlusion")
            if socket is not None and socket.links:
                return _value(socket, material, "Red")
    return 1.0


def packed_material_map(material):
    """The material's `_orm` texture resource, or None if it has none or it changes nothing."""
    if not has_material_map(material):
        return None
    shader = principled(material)
    packed = pack_material_map(
        occlusion=_occlusion(material),
        roughness=_value(shader.inputs["Roughness"], material),
        metal=_value(shader.inputs["Metallic"], material),
    )
    return None if packed is None else encode_rgba32_resource(*packed)


def packed_emission(material):
    """The material's `_glow` texture resource, or None if it doesn't glow."""
    shader = principled(material)
    strength = shader.inputs["Emission Strength"]
    if not strength.links and strength.default_value <= 0.0:
        return None
    packed = pack_emission(_color(shader.inputs["Emission Color"], material), _value(strength, material))
    return None if packed is None else encode_rgba32_resource(*packed)


class SHIP_SCENEMODDER_OT_add_material_map(Operator):
    bl_idname = "ship_scene_modder.add_material_map"
    bl_label = "Add Material Map"
    bl_description = (
        "Set how metallic, rough and glowing the active material is. "
        "It starts out matte, exactly as the game draws it"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        material = normal_map_material(context)
        return principled(material) is not None and not has_material_map(material)

    def execute(self, context):
        material = normal_map_material(context)
        shader = principled(material)
        if shader.inputs["Metallic"].default_value == 0.0 and shader.inputs["Roughness"].default_value == 0.5:
            shader.inputs["Roughness"].default_value = 1.0
        material["ship_material_map"] = True
        context.scene.ship_scene_modder.export_materials = True
        notes = map_notes(material, "_orm")
        self.report(
            {"WARNING"} if notes else {"INFO"},
            "Material map added; set its metallic, roughness and emission" + "".join(f"; note: {n}" for n in notes),
        )
        return {"FINISHED"}


class SHIP_SCENEMODDER_OT_remove_material_map(Operator):
    bl_idname = "ship_scene_modder.remove_material_map"
    bl_label = "Remove Material Map"
    bl_description = "Make the active material matte again, as the game draws it. Image files are kept"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return has_material_map(normal_map_material(context))

    def execute(self, context):
        material = normal_map_material(context)
        shader = principled(material)
        tree = material.node_tree
        for name, value in (
            ("Metallic", 0.0), ("Roughness", 0.5), ("Emission Strength", 0.0), ("Emission Color", (1.0,) * 4)
        ):
            for link in list(shader.inputs[name].links):
                node = link.from_node
                tree.links.remove(link)
                if node.type == "TEX_IMAGE" and not any(output.links for output in node.outputs):
                    tree.nodes.remove(node)
            shader.inputs[name].default_value = value
        node = occlusion_node(material)
        while node is not None:
            tree.nodes.remove(node)
            node = occlusion_node(material)
        if "ship_material_map" in material:
            del material["ship_material_map"]
        return {"FINISHED"}


class SHIP_SCENEMODDER_OT_paint_material_channel(Operator):
    bl_idname = "ship_scene_modder.paint_material_channel"
    bl_label = "Use an Image"
    bl_options = {"REGISTER", "UNDO"}

    channel: EnumProperty(
        items=[(key, label, text) for key, (label, _socket, text) in CHANNELS.items()],
    )

    @classmethod
    def description(cls, context, properties):
        label, _socket, _text = CHANNELS[properties.channel]
        return (
            f"Paint {label.lower()} instead of using one value: makes a "
            f"<texture>_{properties.channel}.png (or uses the one already there) and connects it. "
            + ("Paint what glows in its own colour; black doesn't glow" if properties.channel == "glow"
               else "White is 1, black is 0")
        )

    @classmethod
    def poll(cls, context):
        return has_material_map(normal_map_material(context))

    def execute(self, context):
        material = normal_map_material(context)
        label, socket_name, _text = CHANNELS[self.channel]
        try:
            folder, texture_path, (width, height) = map_target(context, material)
        except ValueError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        shader = principled(material)
        tree = material.node_tree
        socket = shader.inputs[socket_name] if socket_name else None
        if channel_image(material, self.channel) is not None or (socket is not None and socket.links):
            self.report({"WARNING"}, f"{label} already has something connected")
            return {"CANCELLED"}
        glow = self.channel == "glow"
        value = 0.0 if glow else 1.0 if socket is None else min(max(socket.default_value, 0.0), 1.0)
        path = folder / f"{_basename(texture_path)}_{self.channel}.png"
        if not path.exists():
            grey = round(value * 255)
            write_png_rgba(str(path), width, height, bytes((grey, grey, grey, 255)) * (width * height))
        image = bpy.data.images.load(str(path), check_existing=True)
        image.colorspace_settings.name = "sRGB" if glow else "Non-Color"
        if glow and shader.inputs["Emission Strength"].default_value <= 0.0:
            shader.inputs["Emission Strength"].default_value = 1.0
        image["ship_normal_for"] = texture_path
        try:
            image.filepath = bpy.path.relpath(str(path))
        except ValueError:
            pass
        node = tree.nodes.new("ShaderNodeTexImage")
        node.label = label
        node.image = image
        node.location = (
            shader.location.x - 900, shader.location.y - 300 * list(CHANNELS).index(self.channel)
        )
        if socket is not None:
            tree.links.new(node.outputs["Color"], socket)
        tree.nodes.active = node  # so Texture Paint mode paints this image
        self.report({"INFO"}, f"{path.name} connected")
        return {"FINISHED"}


CLASSES = (
    SHIP_SCENEMODDER_OT_add_material_map,
    SHIP_SCENEMODDER_OT_remove_material_map,
    SHIP_SCENEMODDER_OT_paint_material_channel,
)
