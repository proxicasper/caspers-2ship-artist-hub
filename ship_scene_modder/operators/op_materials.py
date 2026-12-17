"""Materials in the game, the way most game engines take them: one Principled BSDF per material.

* **Base Color**: an image (the game's own texture, your own, or a plain colour on a new material)
* **Normal**: an image through a Normal Map node -> `<texture>_nrm`
* **Metallic**, **Roughness** and occlusion: sliders or images -> `<texture>_orm`
* **Emission**: a colour or image, times its strength -> `<texture>_glow`

The game lights the result like everything else in it. Anything that only Blender can draw
(procedural textures, colour nodes, toon shaders) has to be baked to an image first, as for any
other engine; the export says which material and what it left out. The maps need the Artist Hub
engine build; other builds show the plain texture.
"""

import bpy
import numpy

from ..core.material_map import output_node, scale_normals
from ..core.tex_codec import encode_rgba32_resource
from .op_export_character import is_new_image_material, material_texture_path
from .op_material_map import (
    MaterialError, check_layout, packed_emission, packed_material_map, source_of
)
from .op_paint import image_rgba, map_notes


MIXED = "Both Textures"  # the last node of a ground's two textures, mixed as the game does by itself


def used_materials(collection):
    """Materials that at least one face uses."""
    found = []
    for obj in collection.all_objects:
        if obj.type != "MESH" or not obj.data.polygons:
            continue
        indices = numpy.empty(len(obj.data.polygons), dtype=numpy.int32)
        obj.data.polygons.foreach_get("material_index", indices)
        for index in numpy.unique(indices):
            material = obj.material_slots[index].material if index < len(obj.material_slots) else None
            if material is not None and material not in found:
                found.append(material)
    return found


def _check_base_color(shader, material):
    """Raises MaterialError when Base Color is more than an image (times the game's vertex colours)."""
    source = source_of(shader.inputs["Base Color"])
    if source is None:
        color = shader.inputs["Base Color"].default_value
        if not is_new_image_material(material) and any(abs(v - 0.8) > 1e-4 for v in color[:3]):
            raise MaterialError("a plain Base Color can't replace a game texture; use an image or a new material")
        return
    sources = [source]
    node = source.node
    if not node.mute and node.type in {"MIX_RGB", "MIX"} and node.blend_type == "MULTIPLY":
        sockets = {socket.identifier: socket for socket in node.inputs}
        if node.type == "MIX" and node.data_type == "RGBA":
            fac, colors = sockets["Factor_Float"], (sockets["A_Color"], sockets["B_Color"])
        else:
            fac, colors = node.inputs[0], (node.inputs[1], node.inputs[2])
        parts = [source_of(socket) for socket in colors]
        if not fac.links and fac.default_value == 1.0 and None not in parts and any(
            part.node.type == "VERTEX_COLOR" for part in parts
        ):
            sources = [part for part in parts if part.node.type != "VERTEX_COLOR"]
    for part in sources:
        if part.node.type == "VERTEX_COLOR" or part.node.name == MIXED:
            continue
        if part.node.type != "TEX_IMAGE" or part.node.mute or part.name != "Color":
            raise MaterialError(
                f"the “{part.node.bl_label}” node on Base Color isn't used; bake the colour to an image"
            )
        if part.node.image is not None:
            check_layout(part.node, material)


def _check_alpha(shader, material):
    source = source_of(shader.inputs["Alpha"])
    if source is None:
        if shader.inputs["Alpha"].default_value < 1.0:
            raise MaterialError("the Alpha slider isn't used; see-through parts come from the image's own alpha")
    elif source.node.type != "TEX_IMAGE" or source.name != "Alpha":
        raise MaterialError("Alpha only works from the Base Color image's own alpha")


def packed_normal_map(shader, material, flip_green):
    """The material's `_nrm` texture resource, or None if it has no normal map."""
    source = source_of(shader.inputs["Normal"])
    if source is None:
        return None
    node = source.node
    if node.type != "NORMAL_MAP" or node.space != "TANGENT":
        raise MaterialError(f"the “{node.bl_label}” node on Normal isn't used; bake it to a normal map")
    if node.mute:
        return None
    if node.inputs["Strength"].links:
        raise MaterialError("the normal map's Strength has to be a plain number")
    image = source_of(node.inputs["Color"])
    if image is None:
        return None
    if image.node.type != "TEX_IMAGE" or image.name != "Color":
        raise MaterialError(f"the “{image.node.bl_label}” node before Normal Map isn't used; bake the normal map")
    if image.node.image is None:
        return None
    check_layout(image.node, material)
    width, height, rgba = image_rgba(image.node.image)
    if flip_green:
        pixels = bytearray(rgba)
        pixels[1::4] = bytes(255 - value for value in pixels[1::4])
        rgba = bytes(pixels)
    return encode_rgba32_resource(
        width, height, scale_normals(rgba, float(node.inputs["Strength"].default_value))
    )


def material_maps(material, flip_green=False):
    """({suffix: resource}, what was left out) for one material."""
    if not material.use_nodes or material.node_tree is None:
        return {}, []
    output = output_node(material.node_tree)
    source = source_of(output.inputs["Surface"]) if output is not None else None
    if source is None:
        return {}, []
    shader = source.node
    if shader.type != "BSDF_PRINCIPLED":
        return {}, [
            f"only its image is shown, because its surface is “{shader.bl_label}”; "
            "games need a Principled BSDF connected to the Material Output"
        ]
    maps, problems = {}, []
    for check in (_check_base_color, _check_alpha):
        try:
            check(shader, material)
        except MaterialError as exc:
            problems.append(str(exc))
    for suffix, pack in (
        ("_nrm", lambda: packed_normal_map(shader, material, flip_green)),
        ("_orm", lambda: packed_material_map(material)),
        ("_glow", lambda: packed_emission(material)),
    ):
        try:
            data = pack()
        except ValueError as exc:  # MaterialError, or an image without pixels
            problems.append(str(exc))
            continue
        if data is not None:
            maps[suffix] = data
    if output.inputs["Displacement"].links:
        problems.append("displacement isn't shown in the game")
    return maps, problems


def material_modifications(scene, collection_name, resource_folder, flip_green=False):
    """Every map the materials of a collection need besides their textures.

    Returns (resources, report lines). Problems in one material never stop the export: they are
    reported, and the rest of that material is exported.
    """
    collection = bpy.data.collections.get(collection_name)
    if collection is None:
        raise ValueError(f"Collection {collection_name!r} is required to export materials")
    folder = f"{resource_folder}/{scene}"
    resources, owners, lines = {}, {}, []
    said = {}  # problem -> the materials it's about
    counts = {"_nrm": 0, "_orm": 0, "_glow": 0}
    for material in used_materials(collection):
        maps, problems = material_maps(material, flip_green)
        path = material_texture_path(material, folder)
        if not path:
            if maps:
                problems.append("it has no texture in the game, so it can't have maps; use a new material instead")
            maps = {}
        if maps:
            problems.extend(map_notes(material, "_glow" if set(maps) == {"_glow"} else "_orm"))
        for suffix, data in maps.items():
            name = path + suffix
            if name in resources:
                if resources[name] != data:
                    said.setdefault(
                        f"it shares a game texture with “{owners[name]}”, and a texture can only have one "
                        f"look; “{owners[name]}” was used", []
                    ).append(material.name)
                continue
            resources[name] = data
            owners[name] = material.name
            counts[suffix] += 1
        for problem in problems:
            said.setdefault(problem, []).append(material.name)
    for problem, names in said.items():
        about = ", ".join(f"“{name}”" for name in names[:2])
        lines.append(f"WARNING: {about}{f' and {len(names) - 2} more' if len(names) > 2 else ''}: {problem}")
    made = [
        f"{count} {name if count != 1 else name[:-1]}"
        for count, name in (
            (counts["_nrm"], "normal maps"), (counts["_orm"], "material maps"), (counts["_glow"], "emission maps"),
        ) if count
    ]
    if made:
        lines.insert(0, ", ".join(made) + ", for the Artist Hub build of 2S2H")
    return resources, lines


__all__ = ["material_maps", "material_modifications", "used_materials"]
