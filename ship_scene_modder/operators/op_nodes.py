"""Materials in the game: whatever a material's nodes show in Blender is exported, without any buttons.

Three cases, chosen per material:

* It only shows the game's texture (or a new image), as imported: nothing extra is written.
* Its changes fit the simple maps (an image on a Normal Map node; metal, roughness and glow as
  sliders or images): these become `<texture>_nrm` and `<texture>_orm`, as before.
* Anything else becomes a `<texture>_nodes` program (see core/node_shader.py).

All three need the Artist Hub engine build; other builds show the plain texture.
"""

import bpy
import numpy

from ..core.crc64 import crc64
from ..core.node_shader import NodeShader, NodeShaderError, node_resource, output_node
from ..core.tex_codec import encode_rgba32_resource
from .op_export_character import is_new_image_material, material_image, material_texture_path
from .op_material_map import has_material_map, occlusion_node, packed_material_map
from .op_paint import image_rgba


# --- does the material need a program?


def _source(socket):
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
    source = _source(socket)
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
    if _source(vector) is None:
        return node.extension == "REPEAT"
    value = _expression(vector, moving)
    if value == ("UV",):
        return node.extension == "REPEAT"
    if value[0] != "COMBINE":
        return False
    texgen = bool(material.get("ship_uv_texgen", 0))
    return all(isinstance(value[i + 1], tuple) and _game_axis(value[i + 1], i, texgen) for i in range(2))


def is_own_texture(node, material):
    """True for an image node showing the material's own texture exactly as the game draws it."""
    if node.type != "TEX_IMAGE" or node.image is None or node.mute:
        return False
    path = material.get("ship_texture_path")
    if path:
        shown = node.image.get("ship_texture_path")
        if not shown or (shown != path and shown not in material.get("ship_expression_textures", [])):
            return False
    elif node.image != material_image(material):
        return False
    return shows_like_the_game(node, material)


def _plain_color(shader, material):
    source = _source(shader.inputs["Base Color"])
    if source is None:
        color = shader.inputs["Base Color"].default_value
        # A game material without a texture in Blender is left alone unless its colour was changed;
        # a new material's plain colour is exported as a small texture.
        return is_new_image_material(material) or all(abs(v - 0.8) < 1e-4 for v in color[:3])
    node = source.node
    if node.type == "VERTEX_COLOR":
        return True
    if node.type == "TEX_IMAGE":
        return source.name == "Color" and is_own_texture(node, material)
    if node.mute:
        return False
    if node.type == "MIX_RGB" and node.blend_type == "MULTIPLY":
        fac, colors = node.inputs[0], (node.inputs[1], node.inputs[2])
    elif node.type == "MIX" and node.data_type == "RGBA" and node.blend_type == "MULTIPLY":
        sockets = {socket.identifier: socket for socket in node.inputs}
        fac, colors = sockets["Factor_Float"], (sockets["A_Color"], sockets["B_Color"])
    else:
        return False
    sources = [_source(socket) for socket in colors]
    return (
        not fac.links and fac.default_value == 1.0 and None not in sources
        and {s.node.type for s in sources} == {"TEX_IMAGE", "VERTEX_COLOR"}
        and all(s.node.type != "TEX_IMAGE" or is_own_texture(s.node, material) for s in sources)
    )


def _plain_normal(shader, material):
    source = _source(shader.inputs["Normal"])
    if source is None:
        return True
    node = source.node
    if node.type != "NORMAL_MAP" or node.mute or node.space != "TANGENT":
        return False
    if node.inputs["Strength"].links or abs(node.inputs["Strength"].default_value - 1.0) > 1e-6:
        return False
    image = _source(node.inputs["Color"])
    return image is None or (
        image.node.type == "TEX_IMAGE" and image.name == "Color" and image.node.image is not None
        and shows_like_the_game(image.node, material)
    )


def _images_before(socket, found):
    for link in socket.links:
        if not link.is_valid:
            continue
        if link.from_node.type == "TEX_IMAGE":
            found.add(link.from_node)
        else:
            for inner in link.from_node.inputs:
                _images_before(inner, found)
    return found


def _plain_channels(shader, material):
    """True when metal, roughness and glow fit a material map."""
    strength, color = shader.inputs["Emission Strength"], shader.inputs["Emission Color"]
    if strength.links or strength.default_value > 0.0:
        source = _source(color)
        if source is None or not is_own_texture(source.node, material) or source.name != "Color":
            return False  # the map can only glow in the texture's own colours
        if not strength.links and strength.default_value > 1.0:
            return False
    for name in ("Metallic", "Roughness", "Emission Strength"):
        if any(not shows_like_the_game(node, material) for node in _images_before(shader.inputs[name], set())):
            return False
    try:
        packed_material_map(material)
    except ValueError:
        return False
    return True


def needs_program(material):
    """True when the simple maps can't show what the material's nodes do."""
    if material is None or not material.use_nodes or material.node_tree is None:
        return False
    output = output_node(material.node_tree)
    if output is None:
        return False
    source = _source(output.inputs["Surface"])
    if source is None:
        return False
    shader = source.node
    if shader.type != "BSDF_PRINCIPLED" or shader.mute:
        return True
    alpha = _source(shader.inputs["Alpha"])
    if alpha is None:
        if shader.inputs["Alpha"].default_value < 1.0:
            return True
    elif alpha.name != "Alpha" or not is_own_texture(alpha.node, material):
        return True
    if not (_plain_color(shader, material) and _plain_normal(shader, material) and _plain_channels(shader, material)):
        return True
    # Scenery with its lighting painted in has no lights for a material map; a program still works there.
    return (
        bool(material.get("ship_texture_path")) and bool(material.get("ship_uses_vertex_colors", True))
        and has_material_map(material) and occlusion_node(material) is None
        and packed_material_map(material) is not None
    )


# --- exporting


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


def _quote(material):
    return f"“{material.name}”"


def _image_path(folder, image):
    return f"{folder}/shipNode_{crc64(image.name):016X}"


def node_program(material, folder, character, fps):
    """(resource, {image path: image}, notes) for a material's nodes. Raises NodeShaderError."""
    shader = NodeShader(
        material.node_tree, lambda node: is_own_texture(node, material), character=character, fps=fps
    )
    code = shader.program()
    images = {_image_path(folder, image): image for image, _wrap in shader.images}
    resource = node_resource(code, [(_image_path(folder, image), wrap) for image, wrap in shader.images])
    notes = list(shader.notes)
    output = output_node(material.node_tree)
    if output.inputs["Displacement"].links:
        notes.append("displacement isn't shown in the game")
    if occlusion_node(material) is not None:
        notes.append("its Occlusion image isn't used together with other nodes")
    return resource, images, notes


def material_modifications(scene, collection_name, resource_folder, character, normal_map, fps=24.0):
    """Everything the materials of a collection need besides their textures.

    normal_map(material) returns a `_nrm` resource or None. Returns (resources, report lines).
    Problems in one material never stop the export: they are reported, and that material shows its
    plain texture.
    """
    collection = bpy.data.collections.get(collection_name)
    if collection is None:
        raise ValueError(f"Collection {collection_name!r} is required to export materials")
    folder = f"{resource_folder}/{scene}"
    resources, owners, lines = {}, {}, []
    images = {}
    said = {}  # note -> the materials it's about
    counts = {"_nrm": 0, "_orm": 0, "_nodes": 0}

    def add(material, path, suffix, data):
        name = path + suffix
        if name in resources:
            if resources[name] != data:
                lines.append(
                    f"WARNING: {_quote(material)} and {_quote(owners[name])} share a game texture, which can "
                    f"only look one way; {_quote(owners[name])} was used"
                )
            return
        resources[name] = data
        owners[name] = material
        counts[suffix] += 1

    materials = used_materials(collection)
    programs = {material for material in materials if needs_program(material)}
    # A texture with a program doesn't use the simple maps, so programs go first.
    claimed = {}
    for material in sorted(programs, key=lambda m: m.name):
        path = material_texture_path(material, folder)
        if not path:
            lines.append(
                f"WARNING: {_quote(material)} has no texture in the game, so its nodes can't be shown; "
                "give those faces a new material instead"
            )
            continue
        try:
            resource, used, notes = node_program(material, folder, character, fps)
            for image_path, image in used.items():
                if image_path not in images:
                    images[image_path] = encode_rgba32_resource(*image_rgba(image))
        except (NodeShaderError, ValueError) as exc:
            lines.append(f"WARNING: {_quote(material)} shows only its texture: {exc}")
            continue
        for variant in dict.fromkeys([path, *material.get("ship_expression_textures", [])]):
            add(material, variant, "_nodes", resource)
            claimed.setdefault(variant, material)
        for note in notes:
            said.setdefault(note, []).append(material)
    for material in materials:
        path = material_texture_path(material, folder)
        if material in programs or not path:
            continue
        if path in claimed:
            continue
        for suffix, pack in (("_nrm", normal_map), ("_orm", packed_material_map)):
            data = pack(material)
            if data is not None:
                add(material, path, suffix, data)
    for note, about in said.items():
        names = ", ".join(_quote(material) for material in about[:2])
        lines.append(f"{names}{f' and {len(about) - 2} more' if len(about) > 2 else ''}: {note}")
    resources.update(images)
    made = [
        f"{count} {name if count != 1 else name[:-1]}"
        for count, name in (
            (counts["_nodes"], "node materials"), (counts["_nrm"], "normal maps"), (counts["_orm"], "material maps"),
        ) if count
    ]
    if made:
        lines.insert(0, ", ".join(made) + ", for the Artist Hub build of 2S2H")
    return resources, lines


__all__ = ["is_own_texture", "material_modifications", "needs_program", "used_materials"]
