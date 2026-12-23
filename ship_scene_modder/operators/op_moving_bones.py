"""New bones that move in the game (a tail, ears, extra joints).

A bone ticked "Moves in the game" in the panel is exported; any other bone the
artist added is a helper and is not. The game's own skeleton and animations are
left unchanged: the new bones go in companion resources that the Casper's
Artist Hub engine reads and other 2S2H builds ignore.

* ``<skeleton>_extra`` lists the new bones (parents first): the bone each hangs
  from (a game bone, or an earlier new bone), the joint position and resting
  rotation relative to it, and the display list drawn on it. The resting
  rotation is the pose the bone holds in animations without data for it: zero
  (the modelled shape), or the pose saved with "Save resting pose".
* Each new bone's mesh is built from new objects (not imported game parts)
  whose vertices are mostly weighted to it. A vertex can also follow a game
  bone or another new bone (to keep seams joined); new bones' matrices sit in
  the slots after the skeleton's own. The list is rebuilt from a template
  game part so game materials of that part and new images both work.
* ``<animation>_extra`` holds the new bones' rotations for every frame
  (written by the animation export).
"""

import struct

import bpy
from bpy.props import BoolProperty
from bpy.types import Operator
from mathutils import Matrix, Quaternion, Vector

from ..core.animation_writer import matrix_euler, to_binary_angle
from ..core.bone_helpers import helper_bone_map, two_strongest
from ..core.character_writer import (
    Corner,
    Triangle,
    is_new_material,
    limb_matrix_ref,
    new_material_key,
    rebuild_display_list,
    vertex_resource_path,
)
from ..core.crc64 import crc64
from ..core.f3d_parser import parse_scene
from ..core.uv_mapping import uv_to_raw

GAME_SCALE = 0.01
RESTING_KEY = "ship_resting_pose"
_COORDINATES = Matrix(((1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0)))
BLOB_HEADER = bytes.fromhex("00000000424c424f00000000efbeaddeefbeadde") + bytes(0x40 - 20)
ENGINE_NOTE = (
    "New moving bones need the Casper's Artist Hub engine; other 2S2H builds don't draw them"
)


def blob_resource(data: bytes) -> bytes:
    """A Blob resource (OTR header, size, bytes) as the engine's Blob factory reads it."""
    return BLOB_HEADER + struct.pack("<I", len(data)) + data


def _string(text: str) -> bytes:
    raw = text.encode("utf-8")
    return struct.pack("<I", len(raw)) + raw


def moving_bone_names(armature):
    """Bones ticked to move in the game, parents before children."""
    game = set(armature["ship_bone_names"])
    names = [
        bone.name for bone in armature.data.bones
        if bone.name not in game and getattr(bone, "ship_moves", False)
    ]
    depth = {name: len(armature.data.bones[name].parent_recursive) for name in names}
    return sorted(names, key=lambda name: (depth[name], names.index(name)))


class MovingBones:
    """The new bones of an armature: parents, rest matrices and game values."""

    def __init__(self, armature, pose_matrices, order):
        self.armature = armature
        self.game_names = list(armature["ship_bone_names"])
        self.names = moving_bone_names(armature)
        combined = self.game_names + self.names
        bones = armature.data.bones
        game_and_moving = set(combined)
        # Each game bone must hang from a game bone: the game draws its own skeleton.
        for name in self.game_names:
            parent = bones[name].parent
            while parent is not None and parent.name not in self.game_names:
                if parent.name in self.names:
                    raise ValueError(
                        f"The game bone {name} hangs from the new bone {parent.name}. New bones "
                        "can hang from game bones, but not the other way round."
                    )
                parent = parent.parent
        # Nearest game-or-new ancestor (helpers in between are skipped).
        self.parents = []
        for name in self.names:
            parent = bones[name].parent
            while parent is not None and parent.name not in game_and_moving:
                parent = parent.parent
            self.parents.append(combined.index(parent.name) if parent is not None else 0)
        # A new bone's game frame takes its parent's orientation (rest rotation zero), so
        # its animated angles stay small and far from gimbal lock, where the engine's
        # per-angle blending between frames would flip. Only the joint position is its own.
        self.rest = list(pose_matrices)
        for name, parent in zip(self.names, self.parents):
            matrix = self.rest[parent].to_3x3().normalized().to_4x4()
            matrix.translation = bones[name].head_local
            self.rest.append(matrix)
        self.order = order
        # Every bone (helper or not) -> the game or new bone it counts as.
        self.bone_index = {name: index for index, name in enumerate(combined)}
        self.bone_index.update(helper_bone_map(bones, combined))

    def __bool__(self):
        return bool(self.names)

    def is_moving(self, index):
        return index >= len(self.game_names)

    def game_rotation(self, parent_matrix, matrix):
        """Local rotation of ``matrix`` under ``parent_matrix`` in game space (3x3 rows)."""
        local = parent_matrix.to_3x3().normalized().inverted() @ matrix.to_3x3().normalized()
        rotation = _COORDINATES.transposed() @ local @ _COORDINATES
        return [list(row) for row in rotation]

    def rest_values(self):
        """Per new bone: (parent code, joint position, rest rotation) in game units."""
        values = []
        for k, parent in enumerate(self.parents):
            index = len(self.game_names) + k
            parent_matrix, matrix = self.rest[parent], self.rest[index]
            offset = parent_matrix.to_3x3().normalized().inverted() @ (
                matrix.translation - parent_matrix.translation
            )
            position = tuple(
                _int16(value / GAME_SCALE, f"{self.names[k]}'s joint position")
                for value in (offset.x, offset.z, -offset.y)
            )
            angles = matrix_euler(self.game_rotation(parent_matrix, self.resting(k)), self.order)
            rotation = tuple(to_binary_angle(angle) for angle in angles)
            code = parent if parent < len(self.game_names) else -(parent - len(self.game_names) + 1)
            values.append((code, position, rotation))
        return values

    def resting(self, k):
        """New bone ``k``'s frame in its saved resting pose (its rest frame without one).

        A pose-bone rotation R turns the bone's frame by ml R ml^-1 relative to its parent's
        (ml = the bone's rest matrix), whatever the parent's pose, so each bone's resting
        rotation can be stored on its own."""
        index = len(self.game_names) + k
        matrix = self.rest[index]
        saved = self.armature.data.bones[self.names[k]].get(RESTING_KEY)
        if saved is None:
            return matrix
        local = self.armature.data.bones[self.names[k]].matrix_local.to_3x3().normalized()
        turn = local @ Quaternion(saved).to_matrix() @ local.inverted()
        result = (turn @ matrix.to_3x3()).to_4x4()
        result.translation = matrix.translation
        return result

    def skeleton_extra(self, display_lists):
        data = bytearray(b"XBN1" + struct.pack("<I", len(self.names)))
        for (code, position, rotation), name in zip(self.rest_values(), self.names):
            data += struct.pack("<h3h3h", code, *position, *rotation)
            data += _string(display_lists.get(name, ""))
        return bytes(data)

    def frame_rotations(self, world):
        """Game rotations of the new bones for one frame of armature-space world matrices."""
        result = []
        for k, parent in enumerate(self.parents):
            angles = matrix_euler(
                self.game_rotation(world[parent], world[len(self.game_names) + k]), self.order
            )
            result.append(tuple(to_binary_angle(angle) for angle in angles))
        return result


def _int16(value, what):
    value = int(round(value))
    if not -32768 <= value <= 32767:
        raise ValueError(f"{what} is outside the game's range")
    return value


def animation_extra(bone_count, frames):
    """``<animation>_extra`` blob payload from per-frame new-bone rotations."""
    data = bytearray(b"XBA1" + struct.pack("<HH", bone_count, len(frames)))
    for rotations in frames:
        for rotation in rotations:
            data += struct.pack("<3h", *rotation)
    return bytes(data)


def _parse_lighting(parse, display_list):
    """Whether the list's last face is pre-lit (new materials follow it)."""
    last = None
    for face, (source, offset, *_rest) in zip(parse["faces"], parse["face_src"]):
        if source == display_list and (last is None or offset >= last[0]):
            last = (offset, bool(parse["materials"][face[3]].get("uses_vertex_colors", True)))
    return last[1] if last else False


def _template(archive, scene, parts, wanted_textures, needs_own_textures):
    """The game part list to rebuild new meshes from, with its parse.

    Prefers the list that draws the most of the game textures used, and one
    that loads its own textures when new images are used.
    """
    from ..core.character_writer import _state_restore

    best = None
    seen = set()
    for obj in parts:
        for display_list in obj.get("ship_root_dls", []):
            if display_list in seen:
                continue
            seen.add(display_list)
            data = archive.read_entry(display_list)
            if data is None:
                continue
            parse = parse_scene(archive, scene, resource_folder="objects", display_lists=[display_list])
            textures = {material.get("texture_path") for material in parse["materials"]}
            own = _state_restore(data)[0] is not None
            if needs_own_textures and not own:
                continue
            score = (len(wanted_textures & textures), own)
            if best is None or score > best[0]:
                best = (score, display_list, data, parse)
    if best is None:
        raise ValueError("No part of this character can serve as a template for the new bones' meshes")
    return best[1], best[2], best[3]


def moving_bone_modifications(context, archive, scene, skeleton, armature, collection,
                              pose_matrices, slot_of, new_textures, material_info):
    """``(modifications, report lines, new textures used, object names used)``."""
    order = armature.get("ship_tpose_euler_order", "XYZ")
    moving = MovingBones(armature, pose_matrices, order)
    if not moving:
        return {}, [], set(), set(), {}
    game_count = len(moving.game_names)
    # Flexible skeletons: one slot per limb that draws; rigid ones: one per limb (the
    # engine's own table). The new bones' slots follow.
    if skeleton.skeleton_type == 1:
        display_list_count = max(skeleton.display_list_count, len(slot_of))
    else:
        display_list_count = len(skeleton.limbs)

    def slot(index):
        if moving.is_moving(index):
            return display_list_count + index - game_count
        return slot_of.get(index)

    rest_inverse = [matrix.inverted() for matrix in moving.rest]
    parts = []
    meshes = {}  # new bone name -> [(obj, bones per vertex)]
    second_bones = {}  # object name -> [(second bone or None, weight out of 255) per vertex]
    blends = {}
    fallback_vertices = 0
    for obj in collection.all_objects:
        if obj.type != "MESH":
            continue
        groups = {group.index: moving.bone_index.get(group.name) for group in obj.vertex_groups}
        if "ship_own_limb" in obj:
            parts.append(obj)
            for vertex in obj.data.vertices:
                for element in vertex.groups:
                    index = groups.get(element.group)
                    if element.weight > 0 and index is not None and moving.is_moving(index):
                        raise ValueError(
                            f"{obj.name} is part of the game's model but has vertices weighted to "
                            f"the new bone {moving.names[index - game_count]}. Put what the new "
                            "bone moves in its own object, and weight only that to it."
                        )
            continue
        bones = []
        seconds = []
        for vertex in obj.data.vertices:
            totals = {}
            for element in vertex.groups:
                index = groups.get(element.group)
                if index is not None and element.weight > 0:
                    totals[index] = totals.get(index, 0.0) + element.weight
            first, second, weight = two_strongest(
                totals, usable=lambda other: slot(other) is not None
            )
            bones.append(first)
            seconds.append((second, weight))
        counts = {}
        for index in bones:
            if index is not None and moving.is_moving(index):
                counts[index] = counts.get(index, 0) + 1
        if not counts:
            continue
        owner = max(counts, key=counts.get)
        resolved = []
        for position, index in enumerate(bones):
            if index is None or slot(index) is None:
                # Unweighted, or a game bone that draws no mesh (no matrix slot).
                fallback_vertices += 1
                index = owner
            if seconds[position][0] == index:
                seconds[position] = (None, 0)
            resolved.append(index)
        second_bones[obj.name] = seconds
        meshes.setdefault(moving.names[owner - game_count], []).append((obj, resolved))

    # Bones that move vertices, whichever bone draws the mesh.
    moving_vertices = {
        moving.names[index - game_count]
        for objects in meshes.values()
        for _obj, bones in objects
        for index in bones
        if moving.is_moving(index)
    }
    modifications = {}
    used_textures = set()
    report = [ENGINE_NOTE]
    display_lists = {}
    vertex_header = None
    for name in archive.names:
        if name.startswith(f"objects/{scene}/"):
            data = archive.read_entry(name) or b""
            if data[4:8] == b"RRAO":
                vertex_header = data[:0x40]
                break
    for bone_name, objects in meshes.items():
        materials = []
        for obj, _bones in objects:
            for material_slot in obj.material_slots:
                if material_slot.material is not None:
                    materials.append(material_slot.material)
        wanted = {material.get("ship_texture_path") for material in materials} - {None, ""}
        needs_own = any("ship_uv_mode" not in material for material in materials)
        template, template_data, template_parse = _template(archive, scene, parts, wanted, needs_own)
        pre_lit = _parse_lighting(template_parse, template)

        triangles = []
        for obj, bones in objects:
            triangles.extend(_object_triangles(
                obj, bones, armature, rest_inverse, slot, material_info, new_textures, pre_lit,
                second_bones[obj.name],
            ))
        path = f"objects/{scene}/shipDL_{crc64(f'{skeleton.resource_path}/{bone_name}'):016X}"
        vertex_path = vertex_resource_path(path)
        result = rebuild_display_list(
            template, template_data, template_parse, triangles, vertex_path, vertex_header, None,
            new_textures.sizes(), new_texture_looks=new_textures.looks(),
        )
        modifications[path] = result.display_list
        modifications[vertex_path] = result.vertices
        if result.blends:
            blends[vertex_path] = result.blends
        display_lists[bone_name] = path
        report.append(
            f"{', '.join(obj.name for obj, _bones in objects)} ({len(triangles)} triangles) "
            f"drawn with the new bone {bone_name}"
        )
        used_textures.update(
            triangle.material[0] for triangle in triangles if is_new_material(triangle.material)
        )

    modifications[skeleton.resource_path + "_extra"] = blob_resource(
        moving.skeleton_extra(display_lists)
    )
    unused = [name for name in moving.names if name not in moving_vertices]
    report.append(
        f"{len(moving.names)} new moving bones"
        + (f" ({', '.join(unused[:3])} moves no vertices)" if unused else "")
    )
    if fallback_vertices:
        report.append(
            f"{fallback_vertices} vertices of new meshes had no usable bone and follow their "
            "mesh's new bone"
        )
    used_objects = {obj.name for objects in meshes.values() for obj, _bones in objects}
    return modifications, report, used_textures, used_objects, blends


def _object_triangles(obj, bones, armature, rest_inverse, slot, material_info, new_textures,
                      pre_lit, seconds=None):
    mesh = obj.data
    mesh.calc_loop_triangles()
    to_armature = armature.matrix_world.inverted() @ obj.matrix_world
    normal_to_armature = to_armature.to_3x3()
    colors = mesh.color_attributes.get("Color")
    uv_layer = mesh.uv_layers.active
    corners = {}

    def vertex(index):
        if index not in corners:
            bone = bones[index]
            local = rest_inverse[bone] @ (to_armature @ mesh.vertices[index].co)
            position = tuple(
                _int16(value / GAME_SCALE, f"A vertex of {obj.name}")
                for value in (local.x, local.z, -local.y)
            )
            normal = rest_inverse[bone].to_3x3() @ (normal_to_armature @ mesh.vertices[index].normal)
            normal = Vector((normal.x, normal.z, -normal.y)).normalized()
            rgba = (255, 255, 255, 255)
            if colors is not None and colors.domain == "POINT":
                rgba = tuple(
                    max(0, min(255, round(channel * 255)))
                    for channel in colors.data[index].color_srgb
                )
            blend = None
            second, weight = seconds[index] if seconds else (None, 0)
            if second is not None:
                other = rest_inverse[second] @ (to_armature @ mesh.vertices[index].co)
                blend = (slot(second), weight, tuple(
                    _int16(value / GAME_SCALE, f"A vertex of {obj.name}")
                    for value in (other.x, other.z, -other.y)
                ))
            corners[index] = (position, normal, rgba, limb_matrix_ref(slot(bone)), blend)
        return corners[index]

    triangles = []
    for triangle in mesh.loop_triangles:
        polygon = mesh.polygons[triangle.polygon_index]
        material = (
            obj.material_slots[polygon.material_index].material if obj.material_slots else None
        )
        key, mode, width, height = material_info(material, new_textures)
        if is_new_material(key):
            key = new_material_key(key[0], pre_lit)
        lit = not key[3]
        result = []
        for loop_index, vertex_index in zip(triangle.loops, triangle.vertices):
            position, normal, rgba, matrix, blend = vertex(vertex_index)
            if lit:
                rgba = (
                    round(normal.x * 120) & 0xFF,
                    round(normal.y * 120) & 0xFF,
                    round(normal.z * 120) & 0xFF,
                    rgba[3],
                )
            st = (0, 0)
            if width and height:
                if uv_layer is None:
                    raise ValueError(f"{obj.name} has a textured material but no UV map")
                u, v = uv_layer.data[loop_index].uv
                st = uv_to_raw(mode, width, height, u, v)
            result.append(Corner(position, (int(st[0]), int(st[1])), rgba, matrix, blend))
        triangles.append(Triangle(tuple(result), key, None))
    return triangles


def draw_bone_toggle(panel_layout, context):
    bone = context.active_bone
    armature = context.object
    if bone is None or armature is None or armature.type != "ARMATURE":
        return
    if bone.name in set(armature.get("ship_bone_names", [])):
        panel_layout.label(text=f"{bone.name} is one of the game's bones", icon="BONE_DATA")
        return
    panel_layout.prop(bone, "ship_moves", text=f"{bone.name} moves in the game")
    if getattr(bone, "ship_moves", False):
        panel_layout.label(text="Needs the Casper's Artist Hub engine", icon="INFO")
    else:
        panel_layout.label(text="Helper bone: not exported", icon="INFO")


def _moving_pose_bones(context):
    armature = context.object
    if armature is None or armature.type != "ARMATURE" or "ship_bone_names" not in armature:
        return None, []
    names = moving_bone_names(armature)
    return armature, [armature.pose.bones[name] for name in names]


class SHIP_OT_save_resting_pose(Operator):
    bl_idname = "ship_scene_modder.save_resting_pose"
    bl_label = "Save Resting Pose"
    bl_description = (
        "Save the new moving bones' current pose as their resting pose: the pose they hold "
        "in every game animation you have not animated them for"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return bool(_moving_pose_bones(context)[1])

    def execute(self, context):
        _armature, bones = _moving_pose_bones(context)
        for bone in bones:
            bone.bone[RESTING_KEY] = list(bone.matrix_basis.to_quaternion().normalized())
        self.report({"INFO"}, f"Saved the resting pose of {len(bones)} new bone(s)")
        return {"FINISHED"}


class SHIP_OT_show_resting_pose(Operator):
    bl_idname = "ship_scene_modder.show_resting_pose"
    bl_label = "Show Resting Pose"
    bl_description = "Pose the new moving bones in their saved resting pose"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return any(RESTING_KEY in bone.bone for bone in _moving_pose_bones(context)[1])

    def execute(self, context):
        for bone in _moving_pose_bones(context)[1]:
            saved = bone.bone.get(RESTING_KEY)
            rotation = Quaternion(saved) if saved is not None else Quaternion()
            translation, _rotation, scale = bone.matrix_basis.decompose()
            bone.matrix_basis = Matrix.LocRotScale(translation, rotation, scale)
        return {"FINISHED"}


class SHIP_OT_clear_resting_pose(Operator):
    bl_idname = "ship_scene_modder.clear_resting_pose"
    bl_label = "Clear Resting Pose"
    bl_description = "Forget the saved resting pose: new bones rest in their modelled shape"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return any(RESTING_KEY in bone.bone for bone in _moving_pose_bones(context)[1])

    def execute(self, context):
        for bone in _moving_pose_bones(context)[1]:
            if RESTING_KEY in bone.bone:
                del bone.bone[RESTING_KEY]
        return {"FINISHED"}


CLASSES = (SHIP_OT_save_resting_pose, SHIP_OT_show_resting_pose, SHIP_OT_clear_resting_pose)


def draw_resting_pose(panel_layout, context):
    armature, bones = _moving_pose_bones(context)
    if not bones:
        return
    saved = any(RESTING_KEY in bone.bone for bone in bones)
    panel_layout.label(
        text="Resting pose: saved" if saved else "Resting pose: modelled shape",
        icon="POSE_HLT",
    )
    row = panel_layout.row(align=True)
    row.operator(SHIP_OT_save_resting_pose.bl_idname, text="Save Current")
    row.operator(SHIP_OT_show_resting_pose.bl_idname, text="Show")
    row.operator(SHIP_OT_clear_resting_pose.bl_idname, text="Clear")


def register_properties():
    for owner in (bpy.types.Bone, bpy.types.EditBone):
        owner.ship_moves = BoolProperty(
            name="Moves in the game",
            description=(
                "Export this bone as a new moving bone (needs the Casper's Artist Hub engine). "
                "Unticked, it is a helper bone for rigging and is not exported"
            ),
            default=False,
        )


def unregister_properties():
    for owner in (bpy.types.Bone, bpy.types.EditBone):
        if hasattr(owner, "ship_moves"):
            del owner.ship_moves


__all__ = [
    "CLASSES",
    "MovingBones",
    "draw_resting_pose",
    "animation_extra",
    "blob_resource",
    "draw_bone_toggle",
    "moving_bone_modifications",
    "moving_bone_names",
    "register_properties",
    "unregister_properties",
]
