"""Show both textures on ground the game mixes out of two (core/ground_mix.py finds out which)."""

import bpy
import numpy as np

from ..core.ground_mix import UNCHANGED, texture_mixes
from ..core.o2r import open_o2r
from .op_materials import MIXED
from .op_import_scene import _decode_scene_textures, _new_image

DONE = "ship_mix_texture"  # on a material: the second texture it shows
_found = {}


def _key(path, folder):
    return str(path), path.stat().st_mtime, folder


def mixes_known(path, folder):
    """Whether ``scene_mixes`` has the answer ready; finding it takes a second."""
    return _key(path, folder) in _found


def scene_mixes(path, folder):
    """``{texture path: (TextureMix, the second picture as (height, width, 4) bytes)}`` of a scene's folder."""
    key = _key(path, folder)
    if key not in _found:
        result = {}
        with open_o2r(path) as archive:
            for mine, mix in texture_mixes(archive, folder).items():
                source = {"texture_path": mix.other, "palette_path": mix.palette, "png": mix.other}
                try:
                    (width, height, rgba), = _decode_scene_textures(archive, [source]).values()
                except ValueError:
                    continue  # unreadable: the first picture has to do
                result[mine] = (mix, np.frombuffer(rgba, dtype=np.uint8).reshape(height, width, 4))
        _found[key] = result
    return _found[key]


def _second_image(mix, pixels):
    for image in bpy.data.images:
        if image.get("ship_texture_path") == mix.other and (image.get("ship_palette_path") or None) == mix.palette:
            return image
    height, width = pixels.shape[:2]
    image = _new_image(mix.other.rsplit("/", 1)[-1], mix.other, width, height, pixels.tobytes())
    image["ship_palette_path"] = mix.palette or ""
    image["ship_palette_index"] = 0
    return image


def show_both_textures(materials, path, folder):
    """Mix the second texture into every imported material the game shows with two; returns how many changed."""
    waiting = [
        material for material in materials
        if material is not None and material.get("ship_texture_path") and material.node_tree is not None
        and DONE not in material and not material.get("ship_uv_texgen")
    ]
    if not waiting:
        return 0
    mixes, changed = scene_mixes(path, folder), 0
    for material in waiting:
        mix, pixels = mixes.get(material["ship_texture_path"], (None, None))
        tree = material.node_tree
        first = next((
            node for node in tree.nodes if node.type == "TEX_IMAGE" and node.image is not None
            and node.image.get("ship_texture_path") == material["ship_texture_path"]
        ), None)
        if mix is None or first is None or not first.outputs["Color"].links:
            continue
        uses = [link.to_socket for link in first.outputs["Color"].links]
        x, y = first.location

        def node(kind, dx, dy):
            made = tree.nodes.new(kind)
            made.location = (x + dx, y + dy)
            return made

        def placed(picture, place, wrap, dy):
            uv, mapping = node("ShaderNodeUVMap", -520, dy), node("ShaderNodeMapping", -320, dy)
            uv.uv_map = "UVMap"
            mapping.inputs["Scale"].default_value = (place[0], place[2], 1.0)
            mapping.inputs["Location"].default_value = (place[1], place[3], 0.0)
            tree.links.new(uv.outputs["UV"], mapping.inputs["Vector"])
            tree.links.new(mapping.outputs["Vector"], picture.inputs["Vector"])
            picture.extension = wrap

        if mix.place != UNCHANGED:
            placed(first, mix.place, mix.wrap, 0)
        second = node("ShaderNodeTexImage", 0, -320)
        second.image, second.interpolation = _second_image(mix, pixels), first.interpolation
        placed(second, mix.other_place, mix.other_wrap, -320)
        both = node("ShaderNodeMix", 480, 0)
        both.data_type = "RGBA"
        if isinstance(mix.amount, str):  # painted on the ground, as its colours' alpha
            paint = node("ShaderNodeVertexColor", 100, 240)
            paint.layer_name = "Color"
            share = paint.outputs["Alpha"]
            if mix.amount == "1-alpha":
                rest = node("ShaderNodeMath", 280, 240)
                rest.operation = "SUBTRACT"
                rest.inputs[0].default_value = 1.0
                tree.links.new(share, rest.inputs[1])
                share = rest.outputs[0]
            tree.links.new(share, both.inputs[0])
        else:
            both.inputs[0].default_value = mix.amount
        # The game mixes the colours as they are stored, not as light.
        for picture, slot, dy in ((first, 6, 0), (second, 7, -320)):
            stored = node("ShaderNodeGamma", 300, dy)
            stored.inputs["Gamma"].default_value = 1.0 / 2.2
            tree.links.new(picture.outputs["Color"], stored.inputs["Color"])
            tree.links.new(stored.outputs["Color"], both.inputs[slot])
        light = node("ShaderNodeGamma", 660, 0)
        light.name = light.label = MIXED
        light.inputs["Gamma"].default_value = 2.2
        tree.links.new(both.outputs[2], light.inputs["Color"])
        for socket in uses:
            tree.links.new(light.outputs["Color"], socket)
        material[DONE] = mix.other
        changed += 1
    return changed
