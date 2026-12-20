"""Import visual and collision scene resources into Blender collections."""

import colorsys
import json
import struct
import zipfile
from array import array
from pathlib import Path

import bpy
from mathutils import Matrix, Vector
from bpy.types import Operator

from ..core.character_parts import (
    DISPLAY_LIST_TAG,
    attachment_display_lists,
    bone_from_matrix_refs,
    bone_from_name,
    folder_of,
    held_items,
    limb_part_names,
    placement_matrix,
    player_masks,
    PLAYER_MASKS,
)
from ..core.col_codec import parse_collision_header
from ..core.f3d_parser import parse_scene
# Shared folders a character's lists may call into (Link's Kokiri and Razor swords).
SHARED_FOLDERS = ("objects/gameplay_keep/",)
from ..core.skin import parse_skin_limb
from ..core.o2r import open_o2r
from ..paths import game_archive
from ..core.skeleton_parser import (
    LIMB_LOD,
    Skeleton,
    SkeletonLimb,
    parse_object_skeleton,
)
from ..core.uv_mapping import (
    TEXGEN_LINEAR,
    TEXGEN_NONE,
    axis_addressing,
    is_plain_repeat,
    mode_key,
    raw_to_uv,
)
from ..core.tex_codec import decode_palette, decode_texture, has_meaningful_alpha
from ..core.tpose_retarget import (
    Limb,
    classify,
    choose_order,
    lateral_axis_hints,
    mv,
    parents_from_child_sibling,
    tpose,
)


GAME_SCALE = 0.01
_DYNAMIC_MATRIX_SEGMENT = 0x0D
_MATRIX_SIZE = 0x40


def _texture_parts(data: bytes, resource_name: str):
    if len(data) < 0x50:
        raise ValueError(f"Texture resource is truncated: {resource_name}")
    texture_type, width, height, size = struct.unpack_from("<IIII", data, 0x40)
    if width <= 0 or height <= 0 or len(data) < 0x50 + size:
        raise ValueError(f"Invalid texture dimensions or payload: {resource_name}")
    return texture_type, width, height, data[0x50:0x50 + size]


def _texture_key(source):
    return (
        source.get("texture_path"),
        source.get("palette_path"),
        source.get("palette_index", 0),
    )


def _decode_scene_textures(archive, materials):
    decoded = {}
    for material in materials:
        texture_path = material.get("texture_path")
        if not texture_path or material["png"] is None:
            continue
        texture_data = archive.read_entry(texture_path)
        if texture_data is None:
            raise ValueError(f"Missing texture resource: {texture_path}")
        texture_type, width, height, pixels = _texture_parts(texture_data, texture_path)
        palette = None
        palette_path = material.get("palette_path")
        if palette_path:
            palette_data = archive.read_entry(palette_path)
            if palette_data is None:
                raise ValueError(f"Missing palette resource: {palette_path}")
            palette_type, _palette_width, _palette_height, palette_pixels = _texture_parts(
                palette_data, palette_path
            )
            palette = decode_palette(palette_pixels, palette_type)
        palette_index = material.get("palette_index", 0)
        rgba = decode_texture(
            texture_type,
            width,
            height,
            pixels,
            palette,
            palette_index=palette_index,
        )
        decoded[_texture_key(material)] = (width, height, rgba)
    return decoded


def _blender_pixels(width: int, height: int, rgba: bytes) -> array:
    result = array("f")
    row_size = width * 4
    for row in reversed(range(height)):
        start = row * row_size
        result.extend(channel / 255.0 for channel in rgba[start:start + row_size])
    return result


def _new_image(name: str, resource_path: str, width: int, height: int, rgba: bytes):
    image = bpy.data.images.new(name, width=width, height=height, alpha=True)
    image.pixels.foreach_set(_blender_pixels(width, height, rgba))
    image.update()
    image["ship_texture_path"] = resource_path
    image.pack()
    return image


def _math(nodes, links, operation, a, b=None, c=None):
    node = nodes.new("ShaderNodeMath")
    node.operation = operation
    for slot, value in enumerate((a, b, c)):
        if value is None:
            continue
        if isinstance(value, (int, float)):
            node.inputs[slot].default_value = float(value)
        else:
            links.new(value, node.inputs[slot])
    return node.outputs[0]


def _shift_factor(shift):
    if shift == 0:
        return 1.0
    return 1.0 / (1 << shift) if shift <= 10 else float(1 << (16 - shift))


def _uv_address_nodes(nodes, links, mode, width, height):
    """Material nodes reproducing the game's per-axis texture addressing (and G_TEXTURE_GEN).

    Returns the vector socket to feed the image node, or None when plain repeat is already exact."""
    if not width or not height or is_plain_repeat(mode, width, height):
        return None
    sizes = (width, height)
    texels = []
    if mode["texgen"] != TEXGEN_NONE:
        # The game derives UVs from the normal seen from the camera every frame; this follows the
        # view the same way so shiny/environment-mapped surfaces look right in the viewport.
        geometry = nodes.new("ShaderNodeNewGeometry")
        transform = nodes.new("ShaderNodeVectorTransform")
        transform.vector_type = "NORMAL"
        transform.convert_from = "WORLD"
        transform.convert_to = "CAMERA"
        links.new(geometry.outputs["Normal"], transform.inputs["Vector"])
        split = nodes.new("ShaderNodeSeparateXYZ")
        links.new(transform.outputs["Vector"], split.inputs["Vector"])
        for axis in range(2):
            d = _math(nodes, links, "MINIMUM", _math(nodes, links, "MAXIMUM", split.outputs[axis], -1.0), 1.0)
            if mode["texgen"] == TEXGEN_LINEAR:
                d = _math(nodes, links, "MULTIPLY", _math(nodes, links, "ARCCOSINE", _math(nodes, links, "MULTIPLY", d, -1.0)), 0.159155)
            else:
                d = _math(nodes, links, "MULTIPLY", _math(nodes, links, "ADD", d, 1.0), 0.25)
            texel = _math(nodes, links, "MULTIPLY", d, mode["scale"][axis] / 32.0 * _shift_factor(mode["shift"][axis]))
            texels.append(_math(nodes, links, "SUBTRACT", texel, mode["origin"][axis] / 4.0))
    else:
        uv = nodes.new("ShaderNodeUVMap")
        uv.uv_map = "UVMap"
        split = nodes.new("ShaderNodeSeparateXYZ")
        links.new(uv.outputs["UV"], split.inputs["Vector"])
        texels.append(_math(nodes, links, "MULTIPLY", split.outputs[0], float(width)))
        flipped = _math(nodes, links, "SUBTRACT", 1.0, split.outputs[1])
        texels.append(_math(nodes, links, "MULTIPLY", flipped, float(height)))
    if mode["texgen"] == TEXGEN_NONE:
        for axis in range(2):
            if mode["scale"][axis] == 0:
                texels[axis] = _math(nodes, links, "MULTIPLY", texels[axis], 0.0)
    addressed = []
    for axis, texel in enumerate(texels):
        clamp_to, period, mirror = axis_addressing(mode, axis, sizes[axis])
        if clamp_to is not None:
            texel = _math(nodes, links, "MINIMUM", _math(nodes, links, "MAXIMUM", texel, 0.0), clamp_to - 1e-3)
        if mirror:
            texel = _math(nodes, links, "PINGPONG", texel, float(period))
        elif clamp_to is None or period < clamp_to:
            texel = _math(nodes, links, "WRAP", texel, float(period), 0.0)
        addressed.append(texel)
    combine = nodes.new("ShaderNodeCombineXYZ")
    links.new(_math(nodes, links, "DIVIDE", addressed[0], float(width)), combine.inputs[0])
    links.new(
        _math(nodes, links, "SUBTRACT", 1.0, _math(nodes, links, "DIVIDE", addressed[1], float(height))),
        combine.inputs[1],
    )
    return combine.outputs["Vector"]


def _material_name(scene, index, texture_name, uv_mode_index=None):
    if uv_mode_index is None:
        return f"{scene}_mat{index:02d}_{texture_name}"
    return f"{scene}_mat{index:02d}_uv{uv_mode_index}_{texture_name}"


def _new_visual_material(
    scene: str,
    index: int,
    source,
    image,
    has_image_alpha: bool,
    uv_mode=None,
    uv_mode_index=None,
):
    texture_name = source["texture"] or "untextured"
    material = bpy.data.materials.new(
        _material_name(scene, index, texture_name, uv_mode_index)
    )
    material.use_nodes = True
    material.use_backface_culling = True
    material.surface_render_method = "DITHERED"
    material["ship_texture_path"] = source.get("texture_path") or ""
    nodes = material.node_tree.nodes
    links = material.node_tree.links
    nodes.clear()
    output = nodes.new("ShaderNodeOutputMaterial")
    shader = nodes.new("ShaderNodeBsdfPrincipled")
    links.new(shader.outputs["BSDF"], output.inputs["Surface"])
    uses_vertex_colors = source.get("uses_vertex_colors", True)
    material["ship_uses_vertex_colors"] = uses_vertex_colors
    vertex_color = None
    if uses_vertex_colors:
        vertex_color = nodes.new("ShaderNodeVertexColor")
        vertex_color.layer_name = "Color"
        base_color_source = vertex_color.outputs["Color"]
    else:
        base_color_source = None
    if image is not None:
        texture = nodes.new("ShaderNodeTexImage")
        texture.image = image
        texture.interpolation = "Closest"
        vector = _uv_address_nodes(nodes, links, uv_mode, source["w"], source["h"])
        if vector is not None:
            texture.extension = "EXTEND"
            links.new(vector, texture.inputs["Vector"])
        if uv_mode is not None:
            material["ship_uv_wrap"] = list(uv_mode["wrap"])
            material["ship_uv_texgen"] = uv_mode["texgen"]
        if vertex_color is not None:
            multiply = nodes.new("ShaderNodeMixRGB")
            multiply.blend_type = "MULTIPLY"
            multiply.inputs[0].default_value = 1.0
            links.new(texture.outputs["Color"], multiply.inputs[1])
            links.new(vertex_color.outputs["Color"], multiply.inputs[2])
            base_color_source = multiply.outputs["Color"]
        else:
            base_color_source = texture.outputs["Color"]
        color_input = shader.inputs.get("Base Color")
        alpha_input = shader.inputs.get("Alpha")
        if color_input is not None and base_color_source is not None:
            links.new(base_color_source, color_input)
        if alpha_input is not None and has_image_alpha:
            links.new(texture.outputs["Alpha"], alpha_input)
        material.diffuse_color = (1.0, 1.0, 1.0, 1.0)
    else:
        color_input = shader.inputs.get("Base Color")
        if color_input is not None and base_color_source is not None:
            links.new(base_color_source, color_input)
        material.diffuse_color = (0.8, 0.8, 0.8, 1.0)
    return material


def _create_visual_collection(context, scene, scene_data, decoded, collection_name=None):
    collection_name = collection_name or f"{scene}_Visual"
    collection = bpy.data.collections.new(collection_name)
    context.scene.collection.children.link(collection)
    created_images = []
    created_materials = []
    try:
        images = {}
        for material in scene_data["materials"]:
            key = _texture_key(material)
            resource_path = key[0]
            if resource_path and key in decoded and key not in images:
                width, height, rgba = decoded[key]
                image = _new_image(
                    material["texture"], resource_path, width, height, rgba
                )
                images[key] = image
                created_images.append(image)
        texture_alpha = {
            key: has_meaningful_alpha(rgba)
            for key, (_width, _height, rgba) in decoded.items()
        }
        mesh = bpy.data.meshes.new(collection_name)
        coordinates = [
            (vertex[0] * GAME_SCALE, -vertex[2] * GAME_SCALE, vertex[1] * GAME_SCALE)
            for vertex in scene_data["vertices"]
        ]
        uv_modes = scene_data.get("uv_modes") or []
        # Triangles that use a corner twice show nothing, and Blender freezes on them in Edit Mode.
        shown = [
            (face, mode) for face, mode in zip(
                scene_data["faces"], scene_data.get("face_uv_modes") or [None] * len(scene_data["faces"])
            ) if len(set(face[:3])) == 3
        ]
        scene_faces, face_uv_modes = [face for face, _mode in shown], [mode for _face, mode in shown]
        faces = [tuple(face[:3]) for face in scene_faces]
        mesh.from_pydata(coordinates, [], faces)
        mesh.update()

        uv_layer = mesh.uv_layers.new(name="UVMap")
        for face, polygon, mode_index in zip(scene_faces, mesh.polygons, face_uv_modes):
            material = scene_data["materials"][face[3]]
            mode = uv_modes[mode_index] if mode_index is not None else None
            for loop_index, vertex_index in zip(polygon.loop_indices, face[:3]):
                vertex = scene_data["vertices"][vertex_index]
                uv_layer.data[loop_index].uv = raw_to_uv(
                    mode, material["w"], material["h"], vertex[3], vertex[4]
                )

        color_attribute = mesh.color_attributes.new(
            name="Color", type="BYTE_COLOR", domain="POINT"
        )
        colors = array("f")
        for vertex in scene_data["vertices"]:
            colors.extend(channel / 255.0 for channel in vertex[5:9])
        color_attribute.data.foreach_set("color_srgb", colors)

        original_indices = mesh.attributes.new(
            name="orig_index", type="INT", domain="POINT"
        )
        original_indices.data.foreach_set("value", list(range(len(coordinates))))

        slots = {}
        for polygon, face, mode_index in zip(mesh.polygons, scene_faces, face_uv_modes):
            slot_key = (face[3], mode_index)
            if slot_key not in slots:
                source = scene_data["materials"][face[3]]
                key = _texture_key(source)
                resource_path = key[0]
                material = _new_visual_material(
                    scene,
                    face[3],
                    source,
                    images.get(key) if resource_path else None,
                    texture_alpha.get(key, False),
                    uv_modes[mode_index] if mode_index is not None else None,
                    mode_index,
                )
                created_materials.append(material)
                material["ship_palette_path"] = source.get("palette_path") or ""
                material["ship_palette_index"] = source.get("palette_index", 0)
                slots[slot_key] = len(mesh.materials)
                mesh.materials.append(material)
            polygon.material_index = slots[slot_key]

        obj = bpy.data.objects.new(collection_name, mesh)
        obj["ship_scene_name"] = scene
        collection.objects.link(obj)
    except (RuntimeError, ValueError, TypeError):
        _remove_collection(collection, created_materials, created_images)
        raise
    return collection, obj


def _game_to_blender(position):
    x, y, z = position
    return (x * GAME_SCALE, -z * GAME_SCALE, y * GAME_SCALE)


def _foot_toe_hints(skeleton: Skeleton, limb_parts):
    """Return each foot's vertex centroid in its corresponding limb frame."""
    limb_names = [
        limb.resource_path.rsplit("/", 1)[-1] for limb in skeleton.limbs
    ]
    roles = classify(
        [
            Limb(name, -1, (0, 0, 0))
            for name in limb_names
        ]
    )
    matrix_limb_order = tuple(
        index
        for index in (skeleton.draw_order or range(len(skeleton.limbs)))
        if skeleton.limbs[index].display_lists
    )
    foot_vertices = {
        index: set()
        for index, role in enumerate(roles)
        if role == "foot"
    }

    for limb_index, _limb, scene_data, _decoded in limb_parts:
        face_refs = scene_data.get("face_vertex_matrix_refs")
        if face_refs is None:
            face_refs = [[None] * 3 for _face in scene_data["faces"]]
        if len(face_refs) != len(scene_data["faces"]) or any(
            len(refs) != 3 for refs in face_refs
        ):
            raise ValueError("face_vertex_matrix_refs must have three entries per face")

        for face, refs in zip(scene_data["faces"], face_refs):
            for vertex_index, matrix_ref in zip(face[:3], refs):
                matrix_limb_index = _matrix_limb_index(
                    matrix_ref, limb_index, matrix_limb_order
                )
                if matrix_limb_index in foot_vertices:
                    vertex = scene_data["vertices"][vertex_index]
                    foot_vertices[matrix_limb_index].add(tuple(vertex[:3]))

    return {
        index: tuple(
            sum(vertex[axis] for vertex in vertices) / len(vertices)
            for axis in range(3)
        )
        for index, vertices in foot_vertices.items()
        if vertices
    }


def _skeleton_tpose(skeleton: Skeleton, limb_parts):
    """Return retargeted game-space rotations/positions and Blender matrices."""
    limb_count = len(skeleton.limbs)
    if skeleton.rest_pose and len(skeleton.rest_pose) != limb_count + 1:
        raise ValueError(
            f"Skeleton rest pose has {len(skeleton.rest_pose)} entries; "
            f"expected {limb_count + 1}"
        )

    parents = parents_from_child_sibling(
        [limb.child_index for limb in skeleton.limbs],
        [limb.sibling_index for limb in skeleton.limbs],
    )
    parsed_parents = tuple(
        parent if parent is not None else -1 for parent in skeleton.parents
    )
    if tuple(parents) != parsed_parents:
        raise ValueError("Parsed skeleton parent links do not match child/sibling links")

    root_translation = (0, 0, 0)
    limbs = []
    for index, limb in enumerate(skeleton.limbs):
        rotation = (
            skeleton.rest_pose[index + 1]
            if skeleton.rest_pose
            else (0.0, 0.0, 0.0)
        )
        translation = root_translation if index == 0 else limb.translation
        limbs.append(
            Limb(
                limb.resource_path.rsplit("/", 1)[-1],
                parents[index],
                translation,
                euler=rotation,
            )
        )

    order, scores = choose_order(limbs)
    rotations, positions, pose_info = tpose(
        limbs,
        order,
        foot_toe_hints=_foot_toe_hints(skeleton, limb_parts),
        body_axis_hints=lateral_axis_hints(limbs),
    )
    pose_info["euler_order"] = order
    pose_info["euler_order_scores"] = scores

    coordinate_rotation = Matrix(
        (
            (1.0, 0.0, 0.0),
            (0.0, 0.0, -1.0),
            (0.0, 1.0, 0.0),
        )
    )
    pose_matrices = []
    for rotation, position in zip(rotations, positions):
        game_rotation = Matrix(rotation)
        blender_rotation = (
            coordinate_rotation @ game_rotation @ coordinate_rotation.transposed()
        )
        matrix = blender_rotation.to_4x4()
        matrix.translation = Vector(_game_to_blender(position))
        pose_matrices.append(matrix)
    return limbs, rotations, positions, pose_matrices, pose_info


def _ground_pose_at_feet(
    limbs, rotations, positions, pose_matrices, limb_parts, matrix_limb_order
):
    """Translate a character's lowest foot vertex to game-space ground Y=0."""
    foot_indices = {
        index for index, role in enumerate(classify(limbs)) if role == "foot"
    }
    lowest_y = None
    for limb_index, _limb, scene_data, _decoded in limb_parts:
        if limb_index not in foot_indices:
            continue
        faces = scene_data["faces"]
        refs = scene_data.get("face_vertex_matrix_refs")
        if refs is None:
            refs = [[None] * 3 for _face in faces]
        if len(refs) != len(faces) or any(len(row) != 3 for row in refs):
            raise ValueError("face_vertex_matrix_refs must have three entries per face")
        for face_index, face in enumerate(faces):
            for corner, vertex_index in enumerate(face[:3]):
                matrix_limb_index = _matrix_limb_index(
                    refs[face_index][corner], limb_index, matrix_limb_order
                )
                vertex_position = scene_data["vertices"][vertex_index][:3]
                world_position = positions[matrix_limb_index]
                transformed = mv(rotations[matrix_limb_index], vertex_position)
                vertex_y = world_position[1] + transformed[1]
                lowest_y = vertex_y if lowest_y is None else min(lowest_y, vertex_y)

    if lowest_y is None:
        return
    for index, position in enumerate(positions):
        position[1] -= lowest_y
        pose_matrices[index].translation.z -= lowest_y * GAME_SCALE


def _matrix_limb_index(matrix_ref, current_limb_index, matrix_limb_order):
    if matrix_ref is None or matrix_ref >> 24 != _DYNAMIC_MATRIX_SEGMENT:
        return current_limb_index
    if not matrix_ref & 1:
        raise ValueError(f"Invalid segmented limb matrix address 0x{matrix_ref:08X}")

    offset = matrix_ref & 0x00FFFFFE
    if offset % _MATRIX_SIZE:
        raise ValueError(
            f"Unaligned limb matrix offset 0x{offset:X} in 0x{matrix_ref:08X}"
        )
    matrix_slot = offset // _MATRIX_SIZE
    if matrix_slot >= len(matrix_limb_order):
        raise ValueError(
            f"Limb matrix slot {matrix_slot} is outside the "
            f"{len(matrix_limb_order)}-matrix skeleton"
        )
    return matrix_limb_order[matrix_slot]


def _create_skeleton_armature(
    context, collection, scene, skeleton, limb_parts, matrix_limb_order
):
    """Create the armature in Blender space from the retargeted game-space pose."""
    armature_data = bpy.data.armatures.new(f"{scene}_Armature")
    armature_object = bpy.data.objects.new(f"{scene}_Armature", armature_data)
    collection.objects.link(armature_object)
    armature_object.show_in_front = True
    armature_data.display_type = "STICK"
    armature_object["ship_skeleton_resource"] = skeleton.resource_path
    limbs, rotations, positions, pose_matrices, pose_info = _skeleton_tpose(
        skeleton, limb_parts
    )
    _ground_pose_at_feet(
        limbs,
        rotations,
        positions,
        pose_matrices,
        limb_parts,
        matrix_limb_order,
    )
    armature_object["ship_tpose_euler_order"] = pose_info["euler_order"]
    armature_object["ship_tpose_retargeted_limbs"] = len(pose_info["retargeted"])

    previous_active = context.view_layer.objects.active
    previous_selected = list(context.selected_objects)
    previous_mode = context.mode
    if previous_mode != "OBJECT" and previous_active is not None:
        bpy.ops.object.mode_set(mode="OBJECT")

    bone_names = []
    try:
        for selected in context.selected_objects:
            selected.select_set(False)
        armature_object.select_set(True)
        context.view_layer.objects.active = armature_object
        bpy.ops.object.mode_set(mode="EDIT")
        try:
            edit_bones = armature_data.edit_bones
            coordinate_rotation = Matrix(
                (
                    (1.0, 0.0, 0.0),
                    (0.0, 0.0, -1.0),
                    (0.0, 1.0, 0.0),
                )
            )
            for index, limb in enumerate(limbs):
                basename = limb.name.rsplit("/", 1)[-1]
                bone = edit_bones.new(f"{index:02d}_{basename.removesuffix('Limb')}")
                matrix = pose_matrices[index]
                bone.head = Vector(_game_to_blender(positions[index]))
                bone_direction = coordinate_rotation @ Vector(
                    pose_info["bone_vectors"][index]
                ) * GAME_SCALE
                if bone_direction.length < 1e-6:
                    game_up = Vector(mv(rotations[index], (0.0, 1.0, 0.0)))
                    bone_direction = coordinate_rotation @ game_up
                    bone_direction.normalize()
                    bone_direction *= 30.0 * GAME_SCALE
                bone.tail = bone.head + bone_direction

                roll_axis = matrix.to_3x3() @ Vector((0.0, 0.0, 1.0))
                roll_axis -= bone_direction.normalized() * roll_axis.dot(
                    bone_direction.normalized()
                )
                if roll_axis.length > 1e-6:
                    bone.align_roll(roll_axis)
                bone_names.append(bone.name)

            # Parent bones according to hierarchy
            for index, parent_index in enumerate(skeleton.parents):
                if parent_index is not None:
                    edit_bones[bone_names[index]].parent = edit_bones[
                        bone_names[parent_index]
                    ]

        finally:
            bpy.ops.object.mode_set(mode="OBJECT")
    finally:
        if armature_object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for selected in context.selected_objects:
            selected.select_set(False)
        for selected in previous_selected:
            if bpy.data.objects.get(selected.name) is selected:
                selected.select_set(True)
        if previous_active is not None and bpy.data.objects.get(previous_active.name) is previous_active:
            context.view_layer.objects.active = previous_active
            if previous_mode != "OBJECT":
                mode = "EDIT" if previous_mode.startswith("EDIT_") else previous_mode
                bpy.ops.object.mode_set(mode=mode)
        else:
            context.view_layer.objects.active = None

    return armature_object, bone_names, pose_matrices


def _create_limb_visual_object(
    context,
    collection,
    armature_object,
    scene,
    limb_index: int,
    limb: SkeletonLimb,
    bone_names,
    pose_matrices,
    matrix_limb_order,
    scene_data,
    decoded,
    image_cache,
    material_cache,
    created_images,
    created_materials,
    object_name=None,
):
    faces = scene_data["faces"]
    if not faces:
        return None

    face_vertex_matrix_refs = scene_data.get("face_vertex_matrix_refs")
    if face_vertex_matrix_refs is None:
        face_vertex_matrix_refs = [[None] * 3 for _face in faces]
    if len(face_vertex_matrix_refs) != len(faces) or any(
        len(matrix_refs) != 3 for matrix_refs in face_vertex_matrix_refs
    ):
        raise ValueError("face_vertex_matrix_refs must have three entries per face")

    vertex_keys = list(dict.fromkeys(
        (vertex_index, face_vertex_matrix_refs[face_index][corner])
        for face_index, face in enumerate(faces)
        for corner, vertex_index in enumerate(face[:3])
    ))
    vertex_remap = {key: index for index, key in enumerate(vertex_keys)}
    coordinates = []
    vertex_limb_indices = []
    skin_weights = scene_data.get("skin_weights")
    vertex_weights = []
    for vertex_index, matrix_ref in vertex_keys:
        if skin_weights is not None:
            # A skin vertex sits at the weighted mix of its bones' placements.
            weights = skin_weights.get(vertex_index, ())
            position = Vector((0.0, 0.0, 0.0))
            for weight_limb, offset, weight in weights:
                position += weight * (pose_matrices[weight_limb] @ Vector(_game_to_blender(offset)))
            coordinates.append(tuple(position))
            vertex_weights.append({limb_: weight for limb_, _offset, weight in weights})
            vertex_limb_indices.append(
                max(weights, key=lambda item: item[2])[0] if weights else limb_index
            )
            continue
        matrix_limb_index = _matrix_limb_index(
            matrix_ref, limb_index, matrix_limb_order
        )
        vertex_limb_indices.append(matrix_limb_index)
        local_vertex = Vector(
            _game_to_blender(scene_data["vertices"][vertex_index][:3])
        )
        transformed = pose_matrices[matrix_limb_index] @ Vector(
            (local_vertex.x, local_vertex.y, local_vertex.z, 1.0)
        )
        coordinates.append(tuple(transformed[:3]))
    mesh_faces = []
    for face_index, face in enumerate(faces):
        mesh_faces.append(
            tuple(
                vertex_remap[
                    (vertex_index, face_vertex_matrix_refs[face_index][corner])
                ]
                for corner, vertex_index in enumerate(face[:3])
            )
        )
    used_vertices = [vertex_index for vertex_index, _matrix_ref in vertex_keys]
    if object_name is None:
        object_name = f"{scene}_{limb_index:02d}_{limb.resource_path.rsplit('/', 1)[-1]}"
    mesh = bpy.data.meshes.new(object_name)
    mesh.from_pydata(coordinates, [], mesh_faces)
    mesh.update()

    uv_modes = scene_data.get("uv_modes") or []
    face_uv_modes = scene_data.get("face_uv_modes") or [None] * len(faces)
    uv_layer = mesh.uv_layers.new(name="UVMap")
    for face, polygon, mode_index in zip(faces, mesh.polygons, face_uv_modes):
        material_source = scene_data["materials"][face[3]]
        mode = uv_modes[mode_index] if mode_index is not None else None
        for loop_index, vertex_index in zip(polygon.loop_indices, face[:3]):
            vertex = scene_data["vertices"][vertex_index]
            uv_layer.data[loop_index].uv = raw_to_uv(
                mode, material_source["w"], material_source["h"], vertex[3], vertex[4]
            )

    color_attribute = mesh.color_attributes.new(
        name="Color", type="BYTE_COLOR", domain="POINT"
    )
    colors = array("f")
    for vertex_index in used_vertices:
        colors.extend(
            channel / 255.0
            for channel in scene_data["vertices"][vertex_index][5:9]
        )
    color_attribute.data.foreach_set("color_srgb", colors)
    original_indices = mesh.attributes.new(
        name="orig_index", type="INT", domain="POINT"
    )
    original_indices.data.foreach_set("value", used_vertices)

    explicit_attribute = mesh.attributes.new(
        name="ship_explicit_matrix", type="INT", domain="POINT"
    )
    explicit_attribute.data.foreach_set("value", [
        int(
            matrix_ref is not None
            and matrix_ref >> 24 == _DYNAMIC_MATRIX_SEGMENT
            and bool(matrix_ref & 1)
        )
        for _vertex_index, matrix_ref in vertex_keys
    ])

    # Where each face came from, so export rewrites the right display list
    # and keeps faces in their original material run.
    source_lists = list(dict.fromkeys(source[0] for source in scene_data["face_src"]))
    source_index = {path: index for index, path in enumerate(source_lists)}
    source_attribute = mesh.attributes.new(name="ship_src_dl", type="INT", domain="FACE")
    source_attribute.data.foreach_set(
        "value", [source_index[source[0]] for source in scene_data["face_src"]]
    )
    offset_attribute = mesh.attributes.new(
        name="ship_src_offset", type="INT", domain="FACE"
    )
    offset_attribute.data.foreach_set(
        "value", [source[1] for source in scene_data["face_src"]]
    )

    slots = {}
    for polygon, face, mode_index in zip(mesh.polygons, faces, face_uv_modes):
        source = scene_data["materials"][face[3]]
        mode = uv_modes[mode_index] if mode_index is not None else None
        key = _texture_key(source)
        material_key = (
            key,
            source.get("uses_vertex_colors", True),
            mode_key(mode) if mode is not None else None,
            source.get("segment"),
        )
        if material_key not in slots:
            resource_path = source.get("texture_path")
            image = image_cache.get(key)
            if image is None and key in decoded:
                width, height, rgba = decoded[key]
                image = _new_image(
                    source["texture"], resource_path, width, height, rgba
                )
                image_cache[key] = image
                created_images.append(image)
            material = material_cache.get(material_key)
            if material is None:
                has_image_alpha = (
                    image is not None
                    and has_meaningful_alpha(decoded[key][2])
                )
                material = _new_visual_material(
                    scene, len(material_cache), source, image, has_image_alpha, mode
                )
                material["ship_palette_path"] = source.get("palette_path") or ""
                material["ship_palette_index"] = source.get("palette_index", 0)
                segment = source.get("segment")
                material["ship_segment"] = -1 if segment is None else segment
                if segment is not None:
                    material["ship_expression_textures"] = list(
                        scene_data.get("segment_textures", {}).get(segment, [])
                    )
                material["ship_uv_mode"] = json.dumps(mode) if mode is not None else ""
                material["ship_texture_size"] = [source.get("w", 0), source.get("h", 0)]
                material_cache[material_key] = material
                created_materials.append(material)
            slots[material_key] = len(mesh.materials)
            mesh.materials.append(material)
        polygon.material_index = slots[material_key]

    obj = bpy.data.objects.new(object_name, mesh)
    obj["ship_scene_name"] = scene
    obj["ship_source_dls"] = source_lists
    obj["ship_own_limb"] = limb_index
    if limb is not None:
        obj["ship_limb_resource"] = limb.resource_path
        obj["ship_limb_index"] = limb_index
    collection.objects.link(obj)
    obj.parent = armature_object
    if skin_weights is not None:
        groups = {}
        for vertex, weights in enumerate(vertex_weights):
            for weight_limb, weight in weights.items():
                if weight_limb not in groups:
                    groups[weight_limb] = obj.vertex_groups.new(name=bone_names[weight_limb])
                groups[weight_limb].add([vertex], weight, "REPLACE")
        obj["ship_skin"] = True
        vertex_limb_indices = []
    for matrix_limb_index in sorted(set(vertex_limb_indices)):
        vertex_group = obj.vertex_groups.new(name=bone_names[matrix_limb_index])
        vertex_indices = [
            index
            for index, vertex_limb_index in enumerate(vertex_limb_indices)
            if vertex_limb_index == matrix_limb_index
        ]
        vertex_group.add(vertex_indices, 1.0, "REPLACE")
    modifier = obj.modifiers.new(name=armature_object.name, type="ARMATURE")
    modifier.object = armature_object
    return obj


def _matrix_limb_order(skeleton):
    """Limb index for each segment-0x0D matrix slot, in the game's draw order."""
    draw_order = skeleton.draw_order or tuple(range(len(skeleton.limbs)))
    return tuple(
        index for index in draw_order if skeleton.limbs[index].display_lists
    )


def _attachment_bone(display_list, skeleton, scene_data, matrix_limb_order):
    """Return (limb index, how it was chosen) for a swappable part."""
    limb_paths = [limb.resource_path for limb in skeleton.limbs]
    limb_index = bone_from_name(display_list, limb_paths)
    if limb_index is not None:
        return limb_index, "name"
    limb_index = bone_from_matrix_refs(
        scene_data.get("face_vertex_matrix_refs") or (), matrix_limb_order
    )
    if limb_index is not None:
        return limb_index, "matrix"
    return 0, "root"


def _parse_character_attachments(archive, scene, skeleton):
    """Parse the object's display lists that the skeleton does not draw.

    Returns ``(attachments, skipped)``; each attachment is
    ``(display_list, limb_index, source, scene_data, decoded)``.
    """
    object_prefix = f"objects/{scene}/"
    object_display_lists = []
    skeleton_count = 0
    for name in archive.names:
        if not name.startswith(object_prefix):
            continue
        data = archive.read_entry(name) or b""
        tag = data[4:8]
        if tag == DISPLAY_LIST_TAG:
            object_display_lists.append(name)
        elif tag == b"LKSO":
            skeleton_count += 1
    display_lists = attachment_display_lists(
        object_display_lists,
        archive.read_entry,
        [limb.resource_path for limb in skeleton.limbs],
        [path for limb in skeleton.limbs for path in limb.display_lists],
        single_skeleton=skeleton_count <= 1,
    )
    matrix_limb_order = _matrix_limb_order(skeleton)
    attachments = []
    skipped = []
    items = held_items(scene)
    placed_lists = {item[1] for item in items}
    for display_list in display_lists:
        if display_list in placed_lists:
            continue
        try:
            scene_data = parse_scene(
                archive,
                scene,
                resource_folder="objects",
                display_lists=(display_list,),
                follow_folders=SHARED_FOLDERS,
            )
            if not scene_data["faces"]:
                continue
            limb_index, source = _attachment_bone(
                display_list, skeleton, scene_data, matrix_limb_order
            )
            decoded = _decode_scene_textures(archive, scene_data["materials"])
        except (ValueError, KeyError, IndexError, struct.error) as exc:
            skipped.append(f"{display_list.rsplit('/', 1)[-1]}: {exc}")
            continue
        attachments.append((display_list, limb_index, source, scene_data, decoded, None))

    # Masks the character wears, on its head bone.
    masks = player_masks(scene)
    head = next(
        (index for index, name in enumerate(limb_part_names(
            [limb.resource_path for limb in skeleton.limbs])[1]) if name == "Head"),
        None,
    )
    for label, display_list in masks if head is not None else ():
        try:
            if archive.read_entry(display_list) is None:
                continue
            scene_data = parse_scene(
                archive,
                scene,
                resource_folder="objects",
                display_lists=(display_list,),
                follow_folders=SHARED_FOLDERS + (folder_of(display_list),),
            )
            if not scene_data["faces"]:
                continue
            decoded = _decode_scene_textures(archive, scene_data["materials"])
        except (ValueError, KeyError, IndexError, struct.error) as exc:
            skipped.append(f"{label} mask: {exc}")
            continue
        attachments.append((display_list, head, "mask", scene_data, decoded, None))

    # Items the game places in code relative to a hand (or between the hands).
    part_names = limb_part_names([limb.resource_path for limb in skeleton.limbs])[1]
    for label, display_list, part, translation, rotation, scale in items:
        limb_index = part_names.index(part) if part in part_names else 0 if not part else None
        if limb_index is None:
            continue
        try:
            if archive.read_entry(display_list) is None:
                continue
            scene_data = parse_scene(
                archive,
                scene,
                resource_folder="objects",
                display_lists=(display_list,),
                follow_folders=SHARED_FOLDERS + (folder_of(display_list),),
            )
            if not scene_data["faces"]:
                continue
            decoded = _decode_scene_textures(archive, scene_data["materials"])
        except (ValueError, KeyError, IndexError, struct.error) as exc:
            skipped.append(f"{label}: {exc}")
            continue
        placement = (label, part, placement_matrix(translation, rotation, scale))
        attachments.append((display_list, limb_index, "held", scene_data, decoded, placement))
    return attachments, skipped


def _create_attachment_objects(
    context,
    parent_collection,
    armature_object,
    scene,
    attachments,
    bone_names,
    pose_matrices,
    matrix_limb_order,
    image_cache,
    material_cache,
    created_images,
    created_materials,
):
    """Create hidden, bone-deformed objects for each swappable part."""
    if not attachments:
        return None
    base_name = parent_collection.name.removesuffix("_Visual")
    collections = {}

    def collection_for(source):
        suffix = {"far_lod": "_FarLOD", "mask": "_Masks", "held": "_Items"}.get(
            source, "_Attachments"
        )
        if suffix not in collections:
            collections[suffix] = bpy.data.collections.new(base_name + suffix)
            parent_collection.children.link(collections[suffix])
        return collections[suffix]

    for display_list, limb_index, source, scene_data, decoded, placement in attachments:
        collection = collection_for(source)
        basename = display_list.rsplit("/", 1)[-1]
        part_matrix = None
        limb_poses = pose_matrices
        if placement is not None:
            part_matrix = _part_placement(placement, limb_index, pose_matrices, bone_names)
            limb_poses = list(pose_matrices)
            limb_poses[limb_index] = pose_matrices[limb_index] @ part_matrix
        obj = _create_limb_visual_object(
            context,
            collection,
            armature_object,
            scene,
            limb_index,
            None,
            bone_names,
            limb_poses,
            matrix_limb_order,
            scene_data,
            decoded,
            image_cache,
            material_cache,
            created_images,
            created_materials,
            object_name=f"{scene}_{ {'far_lod': 'lod', 'mask': 'mask', 'held': 'item'}.get(source, 'part')}_"
            + (_mask_label(display_list) if source == "mask"
               else placement[0] if placement is not None else basename),
        )
        if obj is None:
            continue
        obj["ship_attachment_dl"] = display_list
        obj["ship_root_dls"] = [display_list]
        obj["ship_attach_bone"] = bone_names[limb_index]
        obj["ship_attach_source"] = source
        if part_matrix is not None:
            # The game's placement of the item in its bone's space; export undoes it.
            obj["ship_part_placement"] = [value for row in part_matrix for value in row]
        obj.hide_render = True
        layer_collection = _find_layer_collection(
            context.view_layer.layer_collection, collection
        )
        if layer_collection is not None:
            obj.hide_set(True)
    return collections


_GAME_TO_BLENDER = Matrix((
    (GAME_SCALE, 0.0, 0.0, 0.0),
    (0.0, 0.0, -GAME_SCALE, 0.0),
    (0.0, GAME_SCALE, 0.0, 0.0),
    (0.0, 0.0, 0.0, 1.0),
))
# Lifted items are shown this far in front of the hands (game units).
_HELD_FORWARD = 800.0


def _part_placement(placement, limb_index, pose_matrices, bone_names):
    """Blender-space matrix placing an item in its bone's rest space."""
    _label, part, game_matrix = placement
    local = _GAME_TO_BLENDER @ Matrix(game_matrix) @ _GAME_TO_BLENDER.inverted()
    if part:
        return local
    # Between the hands, like a lifted bomb, in front of the character.
    hands = [
        pose_matrices[index].translation
        for index, name in enumerate(bone_names)
        if name.endswith(("LeftHand", "RightHand"))
    ]
    middle = sum(hands, Vector()) / len(hands) if hands else Vector()
    middle += Vector(_game_to_blender((0.0, 0.0, _HELD_FORWARD)))
    world = Matrix.Translation(middle) @ local
    return pose_matrices[limb_index].inverted() @ world


def _mask_label(display_list):
    return next(
        (label for label, path in PLAYER_MASKS if path == display_list),
        display_list.rsplit("/", 1)[-1],
    )


def _find_layer_collection(layer_collection, collection):
    if layer_collection.collection == collection:
        return layer_collection
    for child in layer_collection.children:
        found = _find_layer_collection(child, collection)
        if found is not None:
            return found
    return None


def _create_skeleton_visual_collection(
    context, scene, skeleton, limb_parts, collection_name, attachments=()
):
    collection = bpy.data.collections.new(collection_name)
    context.scene.collection.children.link(collection)
    created_images = []
    created_materials = []
    try:
        matrix_limb_order = _matrix_limb_order(skeleton)
        if (
            skeleton.skeleton_type == 1
            and len(matrix_limb_order) != skeleton.display_list_count
        ):
            raise ValueError(
                f"Skeleton declares {skeleton.display_list_count} flexible limb "
                f"matrices but has {len(matrix_limb_order)} drawable limbs"
            )
        armature_object, bone_names, pose_matrices = _create_skeleton_armature(
            context,
            collection,
            scene,
            skeleton,
            limb_parts,
            matrix_limb_order,
        )
        # Rest data the character export needs: the T-pose matrix of every bone
        # (to un-pose edited vertices) and the slot order of limb matrices.
        armature_object["ship_pose_matrices"] = [
            value for matrix in pose_matrices for row in matrix for value in row
        ]
        armature_object["ship_bone_names"] = list(bone_names)
        armature_object["ship_matrix_limb_order"] = list(matrix_limb_order)
        armature_object["ship_object_name"] = scene
        image_cache = {}
        material_cache = {}
        for limb_index, limb, scene_data, decoded in limb_parts:
            root_list = (
                limb.skin.display_list if limb.skin is not None
                else (limb.display_lists[0] if limb.display_lists else None)
            )
            if root_list is None:
                continue
            limb_object = _create_limb_visual_object(
                context,
                collection,
                armature_object,
                scene,
                limb_index,
                limb,
                bone_names,
                pose_matrices,
                matrix_limb_order,
                scene_data,
                decoded,
                image_cache,
                material_cache,
                created_images,
                created_materials,
            )
            if limb_object is not None:
                limb_object["ship_root_dls"] = [root_list]
        _create_attachment_objects(
            context,
            collection,
            armature_object,
            scene,
            attachments,
            bone_names,
            pose_matrices,
            matrix_limb_order,
            image_cache,
            material_cache,
            created_images,
            created_materials,
        )
    except (RuntimeError, ValueError, TypeError):
        _remove_collection(collection, created_materials, created_images)
        raise
    return collection


def _collision_material(index: int):
    material = bpy.data.materials.new(f"col_type_{index:02d}")
    red, green, blue = colorsys.hsv_to_rgb((index * 0.61803) % 1.0, 0.65, 0.95)
    material.diffuse_color = (red, green, blue, 1.0)
    return material


def _create_collision_collection(context, scene, header):
    collection_name = f"{scene}_Collision"
    collection = bpy.data.collections.new(collection_name)
    context.scene.collection.children.link(collection)
    mesh = None
    materials = []
    try:
        mesh = bpy.data.meshes.new(collection_name)
        coordinates = [
            _game_to_blender((vertex.x, vertex.y, vertex.z))
            for vertex in header.vertices
        ]
        faces = [polygon.vertex_indices() for polygon in header.polygons]
        mesh.from_pydata(coordinates, [], faces)
        mesh.update()

        material_count = max(
            len(header.surface_types),
            max((polygon.surface_type + 1 for polygon in header.polygons), default=0),
        )
        for index in range(material_count):
            material = _collision_material(index)
            materials.append(material)
            mesh.materials.append(material)
        for mesh_polygon, source_polygon in zip(mesh.polygons, header.polygons):
            mesh_polygon.material_index = source_polygon.surface_type

        flags = [
            polygon.flags()[0] | (polygon.flags()[1] << 3) | (polygon.flags()[2] << 6)
            for polygon in header.polygons
        ]
        flag_attribute = mesh.attributes.new("col_flags", "INT", "FACE")
        flag_attribute.data.foreach_set("value", flags)
        poly_attribute = mesh.attributes.new("col_poly", "INT", "FACE")
        poly_attribute.data.foreach_set("value", list(range(len(faces))))

        obj = bpy.data.objects.new(collection_name, mesh)
        obj["ship_scene_name"] = scene
        collection.objects.link(obj)
    except (RuntimeError, ValueError, TypeError):
        if mesh is not None and mesh.users == 0:
            bpy.data.meshes.remove(mesh)
        _remove_collection(collection, materials)
        raise
    return collection, obj


def _remove_collection(collection, extra_materials=(), extra_images=()):
    if collection is None:
        return
    materials = set(extra_materials)
    images = set(extra_images)
    for child in list(collection.children):
        _remove_collection(child)
    for obj in list(collection.objects):
        object_type = obj.type
        data = obj.data if object_type in {"MESH", "ARMATURE"} else None
        if data is not None:
            if object_type == "MESH":
                for material in data.materials:
                    if material is None:
                        continue
                    materials.add(material)
                    if material.use_nodes and material.node_tree is not None:
                        images.update(
                            node.image
                            for node in material.node_tree.nodes
                            if node.type == "TEX_IMAGE" and node.image is not None
                        )
        bpy.data.objects.remove(obj, do_unlink=True)
        if data is not None and data.users == 0:
            if object_type == "MESH":
                bpy.data.meshes.remove(data)
            else:
                bpy.data.armatures.remove(data)
    bpy.data.collections.remove(collection)
    for material in materials:
        if bpy.data.materials.get(material.name) is material and material.users == 0:
            bpy.data.materials.remove(material)
    for image in images:
        if bpy.data.images.get(image.name) is image and image.users == 0:
            bpy.data.images.remove(image)


class SHIP_SCENEMODDER_OT_import_scene(Operator):
    bl_idname = "ship_scene_modder.import_scene"
    bl_label = "Import Visual + Collision"
    bl_description = "Import a scene's visual geometry, textures, and collision"
    bl_options = {"REGISTER", "UNDO"}

    _timer = None
    _steps = None

    @classmethod
    def poll(cls, context):
        return _PROGRESS is None

    def execute(self, context):
        steps = self._import_steps(context)
        try:
            while True:
                next(steps)
        except StopIteration as done:
            return done.value

    def invoke(self, context, _event):
        global _PROGRESS
        self._steps = self._import_steps(context)
        _PROGRESS = {"factor": 0.0, "label": "Starting import"}
        context.window_manager.progress_begin(0, 100)
        self._timer = context.window_manager.event_timer_add(0.01, window=context.window)
        context.window_manager.modal_handler_add(self)
        _redraw(context)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type == "ESC":
            self._steps.close()
            self._finish(context)
            self.report({"WARNING"}, "Import cancelled")
            return {"CANCELLED"}
        if event.type != "TIMER":
            return {"PASS_THROUGH"}
        try:
            factor, label = next(self._steps)
        except StopIteration as done:
            self._finish(context)
            return done.value
        except Exception:
            self._finish(context)
            raise
        _PROGRESS.update(factor=factor, label=label)
        context.window_manager.progress_update(int(factor * 100))
        _redraw(context)
        return {"RUNNING_MODAL"}

    def _finish(self, context):
        global _PROGRESS
        _PROGRESS = None
        context.window_manager.event_timer_remove(self._timer)
        context.window_manager.progress_end()
        _redraw(context)

    def _import_steps(self, context):
        """The import, yielding ``(fraction done, what is happening)`` between steps."""
        settings = context.scene.ship_scene_modder
        scene = settings.scene_name.strip()
        asset_kind = settings.asset_kind or "scene"
        resource_folder = settings.asset_scope or "scenes/nonmq"
        visual_collection_name = settings.visual_collection_name or f"{scene}_Visual"
        full_scene = asset_kind == "scene" and resource_folder == "scenes/nonmq"
        archive_path = game_archive(context)
        if archive_path is None:
            self.report({"ERROR"}, "Choose the game's mm.o2r first")
            return {"CANCELLED"}
        if not scene:
            self.report({"ERROR"}, "Enter a scene name before importing")
            return {"CANCELLED"}
        if not archive_path.is_file():
            self.report({"ERROR"}, f"Base archive not found: {archive_path}")
            return {"CANCELLED"}
        collision_name = f"{scene}_Collision"
        if (
            visual_collection_name in bpy.data.collections
            or (full_scene and collision_name in bpy.data.collections)
        ):
            self.report(
                {"ERROR"},
                f"Collection {visual_collection_name!r} or {collision_name!r} already exists; "
                "rename or remove it first",
            )
            return {"CANCELLED"}

        yield 0.02, "Reading the game archive"
        skeleton = None
        limb_parts = []
        attachments = []
        skipped_attachments = []
        visual_face_count = 0
        scene_data = None
        decoded_textures = {}
        try:
            target_display_lists = json.loads(settings.target_display_lists or "[]")
            if not isinstance(target_display_lists, list) or not all(
                isinstance(name, str) for name in target_display_lists
            ):
                raise ValueError("Selected display-list target is invalid; scan the archive again")
            with open_o2r(archive_path) as archive:
                if asset_kind == "character":
                    skeleton = parse_object_skeleton(
                        archive, scene, settings.target_resource or None
                    )
                    if skeleton is None:
                        raise ValueError(
                            f"No supported skeleton found for {scene}; scan the archive again"
                        )
                far_lod_parts = []
                if skeleton is not None:
                    for limb_index, limb in enumerate(skeleton.limbs):
                        yield (
                            0.05 + 0.5 * limb_index / len(skeleton.limbs),
                            f"Reading {limb.resource_path.rsplit('/', 1)[-1]}",
                        )
                        if limb.skin is not None:
                            limb_scene_data = parse_skin_limb(archive, scene, limb)
                            limb_parts.append((
                                limb_index, limb, limb_scene_data,
                                _decode_scene_textures(archive, limb_scene_data["materials"]),
                            ))
                            visual_face_count += len(limb_scene_data["faces"])
                            continue
                        display_lists = tuple(
                            path for path in limb.display_lists if path
                        )
                        if not display_lists:
                            continue
                        if limb.limb_type == LIMB_LOD and len(display_lists) > 1:
                            # The far mesh is only drawn at a distance (never for a
                            # custom player model); keep it apart from the editable mesh.
                            far_lod_parts.extend(
                                (path, limb_index) for path in display_lists[1:]
                            )
                            display_lists = display_lists[:1]
                        for display_list in display_lists:
                            if archive.read_entry(display_list) is None:
                                raise ValueError(
                                    f"Missing display list {display_list} for limb "
                                    f"{limb.resource_path}"
                                )
                        limb_scene_data = parse_scene(
                            archive,
                            scene,
                            resource_folder="objects",
                            display_lists=display_lists,
                            follow_folders=SHARED_FOLDERS,
                        )
                        limb_textures = _decode_scene_textures(
                            archive, limb_scene_data["materials"]
                        )
                        limb_parts.append(
                            (limb_index, limb, limb_scene_data, limb_textures)
                        )
                        visual_face_count += len(limb_scene_data["faces"])
                    yield 0.55, "Reading swappable parts (hands, sword, shield)"
                    attachments, skipped_attachments = _parse_character_attachments(
                        archive, scene, skeleton
                    )
                    yield 0.65, "Reading distance (low-detail) meshes"
                    for far_path, limb_index in far_lod_parts:
                        far_data = parse_scene(
                            archive,
                            scene,
                            resource_folder="objects",
                            display_lists=(far_path,),
                            follow_folders=SHARED_FOLDERS,
                        )
                        if far_data["faces"]:
                            attachments.append((
                                far_path,
                                limb_index,
                                "far_lod",
                                far_data,
                                _decode_scene_textures(archive, far_data["materials"]),
                                None,
                            ))
                else:
                    yield 0.05, "Reading display lists"
                    scene_data = parse_scene(
                        archive,
                        scene,
                        resource_folder=resource_folder,
                        display_lists=target_display_lists or None,
                        merge_identical_roots=True,
                    )
                    yield 0.4, f"Decoding {len(scene_data['materials'])} materials"
                    decoded_textures = _decode_scene_textures(
                        archive, scene_data["materials"]
                    )
                    visual_face_count = len(scene_data["faces"])
                collision_header = None
                if full_scene:
                    yield 0.6, "Reading collision"
                    collision_name_in_archive = next(
                        (
                            name for name in archive.names
                            if name.startswith(f"scenes/nonmq/{scene}/")
                            and "CollisionHeader" in name
                        ),
                        None,
                    )
                    if collision_name_in_archive is not None:
                        collision_data = archive.read_entry(collision_name_in_archive)
                        if collision_data is None:
                            raise ValueError(
                                f"Could not read collision resource {collision_name_in_archive}"
                            )
                        collision_header = parse_collision_header(collision_data)
        except (OSError, ValueError, RuntimeError, struct.error, zipfile.BadZipFile) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}

        yield 0.7, f"Building {visual_face_count:,} faces in Blender"
        visual_collection = collision_collection = None
        try:
            if skeleton is not None:
                visual_collection = _create_skeleton_visual_collection(
                    context,
                    scene,
                    skeleton,
                    limb_parts,
                    visual_collection_name,
                    attachments,
                )
            else:
                visual_collection, _visual_obj = _create_visual_collection(
                    context,
                    scene,
                    scene_data,
                    decoded_textures,
                    collection_name=visual_collection_name,
                )
                if settings.asset_kind in {"", "scene", "room"}:
                    from .op_ground_mix import show_both_textures

                    show_both_textures(
                        _visual_obj.data.materials, archive_path, f"{settings.asset_scope or 'scenes/nonmq'}/{scene}"
                    )
            if collision_header is not None:
                collision_collection, _collision_obj = _create_collision_collection(
                    context, scene, collision_header
                )
        except (RuntimeError, ValueError, TypeError) as exc:
            _remove_collection(collision_collection)
            _remove_collection(visual_collection)
            self.report({"ERROR"}, f"Import failed: {exc}")
            return {"CANCELLED"}

        imported_message = f"Imported {visual_face_count} visual faces for {scene}"
        if skeleton is not None:
            imported_message += f" with {len(skeleton.limbs)} skeleton bones"
            if attachments:
                imported_message += (
                    f", {len(attachments)} hidden attachment parts"
                )
            if skipped_attachments:
                imported_message += (
                    f" ({len(skipped_attachments)} parts skipped: "
                    + "; ".join(skipped_attachments[:3])
                    + ")"
                )
        if collision_header is not None:
            imported_message += f" and {len(collision_header.polygons)} collision faces"
        elif full_scene:
            imported_message += " (no CollisionHeader found)"
        elif settings.target_resource:
            imported_message += f" from {settings.target_resource}"
        self.report({"INFO"}, imported_message)
        return {"FINISHED"}


def import_progress():
    """``{"factor", "label"}`` while an import runs, else None."""
    return _PROGRESS


def _redraw(context):
    for window in context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


_PROGRESS = None

CLASSES = (SHIP_SCENEMODDER_OT_import_scene,)
