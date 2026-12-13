"""Material maps: metal, roughness, glow and occlusion for the artist hub engine build.

The settings are the material's own Principled BSDF sliders or images; exporting packs
them into one `<texture>_orm` resource next to the texture (see core/material_map.py).
"""

import bpy
import numpy
from bpy.props import EnumProperty
from bpy.types import Operator

from ..core.material_map import match_sizes, pack_material_map
from ..core.tex_codec import encode_rgba32_resource, write_png_rgba
from .op_export_character import material_image
from .op_paint import _basename, image_rgba, map_notes, map_target, normal_map_material

# Occlusion has no Principled socket, so it lives in an image node with this name (or label).
OCCLUSION_NODE = "Occlusion"

CHANNELS = {
    "metal": ("Metal", "Metallic", "How metallic the surface is: 0 for cloth, skin and wood, 1 for metal"),
    "rough": ("Roughness", "Roughness", "How blurred its reflections are: 0 mirror-smooth, 1 matte, as the game draws it"),
    "glow": ("Glow", "Emission Strength", "How much the texture shines by itself in the dark, from 0 to 1"),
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
            and OCCLUSION_NODE.lower() in (node.name.lower(), node.label.lower())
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
    slider was moved from where Blender starts it (roughness 0.5, no metal, no glow)."""
    shader = principled(material)
    if shader is None:
        return False
    return bool(material.get("ship_material_map")) or occlusion_node(material) is not None or any(
        shader.inputs[socket].links or abs(shader.inputs[socket].default_value - start) > 1e-4
        for socket, start in (("Metallic", 0.0), ("Roughness", 0.5), ("Emission Strength", 0.0))
    )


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
    if not socket.links:
        value = socket.default_value
        if socket.type == "RGBA":
            index = ("Red", "Green", "Blue").index(output) if output else None
            return value[index] if output else value[0] * 0.2126 + value[1] * 0.7152 + value[2] * 0.0722
        return float(value)
    link = socket.links[0]
    node = link.from_node
    if node.type == "TEX_IMAGE" and node.image is not None:
        return _image_channel(node.image, "Alpha" if link.from_socket.name == "Alpha" else output)
    if node.type == "REROUTE" or node.type == "RGBTOBW":
        return _value(node.inputs[0], material, output)
    if node.type == "VALUE":
        return float(node.outputs[0].default_value)
    if node.type == "SEPARATE_COLOR" and node.mode == "RGB":
        return _value(node.inputs[0], material, link.from_socket.name)
    if node.type == "INVERT" and not node.inputs[0].links and node.inputs[0].default_value == 1.0:
        return 1.0 - _value(node.inputs[1], material, output)
    if node.type == "MATH" and node.operation in ("MULTIPLY", "ADD", "SUBTRACT"):
        _width, _height, (a, b) = match_sizes([_value(node.inputs[i], material) for i in (0, 1)])
        result = a * b if node.operation == "MULTIPLY" else a + b if node.operation == "ADD" else a - b
        return numpy.clip(result, 0.0, 1.0) if node.use_clamp else result
    raise ValueError(
        f"Material {material.name!r}: the {node.bl_label!r} node can't be exported in a material map. "
        "Connect the image straight to the Principled BSDF, or bake the result to an image"
    )


def _glow(shader, material):
    strength = _value(shader.inputs["Emission Strength"], material)
    if not shader.inputs["Emission Strength"].links and strength <= 0.0:
        return 0.0
    color = shader.inputs["Emission Color"]
    if color.links:
        node = color.links[0].from_node
        if node.type == "TEX_IMAGE" and node.image == material_image(material):
            return strength  # the game always glows in the texture's own colours
    _width, _height, (a, b) = match_sizes([strength, _value(color, material)])
    return a * b


def _occlusion(material):
    node = occlusion_node(material)
    if node is None:
        return 1.0
    # An image that packs several channels (the usual "ORM" layout) keeps occlusion in red.
    split = any(link.to_node.type == "SEPARATE_COLOR" for link in node.outputs["Color"].links)
    return _image_channel(node.image, "Red" if split else None)


def packed_material_map(material):
    """The material's `_orm` texture resource, or None if it has none or it changes nothing."""
    if not has_material_map(material):
        return None
    shader = principled(material)
    packed = pack_material_map(
        occlusion=_occlusion(material),
        roughness=_value(shader.inputs["Roughness"], material),
        metal=_value(shader.inputs["Metallic"], material),
        glow=_glow(shader, material),
    )
    return None if packed is None else encode_rgba32_resource(*packed)


class SHIP_SCENEMODDER_OT_add_material_map(Operator):
    bl_idname = "ship_scene_modder.add_material_map"
    bl_label = "Add Material Map"
    bl_description = (
        "Let the active material be metallic, glossy or glowing in the game. "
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
        # Glow in the texture's own colours, as in the game.
        color = shader.inputs["Emission Color"]
        node = next(
            (
                node for node in material.node_tree.nodes
                if node.type == "TEX_IMAGE" and node.image is not None
                and node.image == material_image(material)
            ),
            None,
        )
        if node is not None and not color.links:
            material.node_tree.links.new(node.outputs["Color"], color)
        material["ship_material_map"] = True
        context.scene.ship_scene_modder.export_materials = True
        notes = map_notes(material, "material map")
        self.report(
            {"WARNING"} if notes else {"INFO"},
            "Material map added; set its metal, roughness and glow" + "".join(f"; note: {n}" for n in notes),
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
        for name, value in (("Metallic", 0.0), ("Roughness", 0.5), ("Emission Strength", 0.0)):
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
            f"Paint {label.lower()} instead of using one value: makes a grey "
            f"<texture>_{properties.channel}.png (or uses the one already there) and connects it. "
            "White is 1, black is 0"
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
        value = 1.0 if socket is None else min(max(socket.default_value, 0.0), 1.0)
        path = folder / f"{_basename(texture_path)}_{self.channel}.png"
        if not path.exists():
            grey = round(value * 255)
            write_png_rgba(str(path), width, height, bytes((grey, grey, grey, 255)) * (width * height))
        image = bpy.data.images.load(str(path), check_existing=True)
        image.colorspace_settings.name = "Non-Color"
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
