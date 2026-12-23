"""Collect an imported character's edits and build its mod resources.

Rules (see core/character_writer.py for the display-list side):

* The game's bones can't be removed or renamed, and each must stay under the
  same game bone (animations store one rotation per bone, by number). Joints
  can be moved (longer or shorter bones): each moved joint is written as a new
  translation from its parent. The root itself stays, because its position
  comes from the animation. Mesh, UV, vertex colour and material edits are free.
* Any other bone is a helper (controls, IK targets, extra deform bones). Helpers
  are not exported; their vertex weights go to the nearest game bone above them
  (the root if none), and animations are read from the game bones' final pose,
  so helpers that drive game bones through constraints still count.
* Each vertex follows one bone: its strongest game bone after merging helpers.
  Only limbs that draw a mesh have a matrix slot (all slots are filled before
  the GPU runs the list); a vertex weighted to any other bone follows its
  part's own bone.
* Edited vertices are un-posed from the Blender T-pose into the rest space of
  their bone, using the pose matrices stored on the armature at import.
* Only display lists whose triangles changed are written, each with a new
  vertex resource. The skeleton is marked custom so 2Ship2Harkinian treats a
  player skeleton as a custom model (always the high-detail mesh).
"""

import json

import bpy
from mathutils import Color, Matrix, Vector

from ..core.character_writer import (
    Corner,
    MaterialLook,
    Triangle,
    is_new_material,
    limb_matrix_ref,
    new_material_key,
    new_material_mode,
    virtual_texture_size,
    mark_custom,
    original_triangles,
    blend_data,
    rebuild_display_list,
    triangles_equal,
    vertex_resource_path,
)
from ..core.bone_helpers import game_parent_indices, helper_bone_map, two_strongest
from .op_moving_bones import blob_resource, moving_bone_modifications, moving_bone_names
from .op_export_skin import SkinPartExport
from ..core.crc64 import crc64
from ..core.f3d_parser import parse_scene
from ..core.material_map import output_node
from .op_import_scene import SHARED_FOLDERS
from ..core.skeleton_parser import limb_with_translation
from ..core.tex_codec import encode_new_texture, has_meaningful_alpha, has_soft_alpha
from ..core.uv_mapping import mode_key, uv_to_raw

GAME_SCALE = 0.01
JOINT_TOLERANCE = 0.5 * GAME_SCALE  # half a game unit
MOVED_TOLERANCE = 1.0  # game units; moved lit vertices get recomputed normals
_OWN_CONTEXT_SOURCES = {"limb", "name", "far_lod", "mask", "held"}


def _collection_objects(collection):
    yield from collection.objects
    for child in collection.children:
        yield from _collection_objects(child)


def _armature(collection):
    armatures = [
        obj for obj in _collection_objects(collection)
        if obj.type == "ARMATURE" and "ship_pose_matrices" in obj
    ]
    if len(armatures) != 1:
        raise ValueError(
            f"{collection.name!r} must contain exactly one imported character armature; "
            "re-import the character with this version of the extension"
        )
    return armatures[0]


def _pose_matrices(armature):
    values = list(armature["ship_pose_matrices"])
    if len(values) % 16:
        raise ValueError("Stored pose matrices are damaged; re-import the character")
    return [
        Matrix([values[index + row * 4:index + row * 4 + 4] for row in range(4)])
        for index in range(0, len(values), 16)
    ]


def helper_bones(armature):
    """``{helper bone name: game bone index it merges into}`` (the root if none above it)."""
    from .op_moving_bones import moving_bone_names

    moving = set(moving_bone_names(armature))
    helpers = helper_bone_map(armature.data.bones, list(armature["ship_bone_names"]))
    return {name: index for name, index in helpers.items() if name not in moving}


def game_parents(armature, names):
    """Each game bone's game parent index (skipping helpers between), or None."""
    return game_parent_indices(armature.data.bones, names)


def check_skeleton_lock(armature, skeleton, pose_matrices):
    """Check the bones still match the game's and return the edited joints.

    Raises ValueError if game bones were removed or renamed, or moved under a different
    game bone. Other bones are helpers and are ignored. Returns ``(pose matrices with
    moved joints, {limb index: new game translation}, moved bone names)``. A joint within
    half a game unit of where it was imported counts as unmoved and keeps its exact
    original values.

    The animations say where the root is, so its matrix stays the imported one wherever
    its bone went: what hangs from it, and its own mesh, are placed relative to that. Hips
    moved up together with their root are that much higher in every animation, and lean
    with the body.
    """
    names = list(armature["ship_bone_names"])
    if len(names) != len(skeleton.limbs) or len(pose_matrices) != len(skeleton.limbs):
        raise ValueError("The imported skeleton no longer matches the game's skeleton")
    missing = [name for name in names if name not in armature.data.bones]
    if missing:
        raise ValueError(
            f"The game bone {missing[0]} was removed or renamed. The game's animations "
            "address its bones by number, so they must all stay; added bones are fine."
        )
    bones = [armature.data.bones[name] for name in names]
    for index, parent in enumerate(game_parents(armature, names)):
        if parent != skeleton.parents[index]:
            expected = skeleton.parents[index]
            raise ValueError(
                f"{names[index]} is no longer under "
                f"{'no other game bone' if expected is None else names[expected]}. "
                "Game bones must keep their parents (helper bones in between are fine)."
            )
    moved = [
        (bone.head_local - matrix.translation).length > JOINT_TOLERANCE
        for bone, matrix in zip(bones, pose_matrices)
    ]
    edited = []
    for index, (bone, matrix) in enumerate(zip(bones, pose_matrices)):
        if moved[index] and skeleton.parents[index] is not None:
            matrix = matrix.copy()
            matrix.translation = bone.head_local
        edited.append(matrix)
    translations = {}
    for index, parent in enumerate(skeleton.parents):
        if parent is None or not (moved[index] or moved[parent]):
            continue
        offset = edited[parent].to_3x3().inverted() @ (
            edited[index].translation - edited[parent].translation
        )
        translation = tuple(int(round(value / GAME_SCALE)) for value in _game_direction(offset))
        if translation != tuple(skeleton.limbs[index].translation):
            translations[index] = translation
    return edited, translations, [bone.name for bone, flag in zip(bones, moved) if flag]


def _blender_to_game(vector):
    return (
        round(vector.x / GAME_SCALE),
        round(vector.z / GAME_SCALE),
        round(-vector.y / GAME_SCALE),
    )


def _game_direction(vector):
    return Vector((vector.x, vector.z, -vector.y))


def _images_towards(tree, socket):
    """Image nodes feeding a socket, nearest first, with the input each one is connected to."""
    pending = [socket]
    seen = set()
    while pending:
        target = pending.pop(0)
        for link in target.links:
            node = link.from_node
            if node.type == "TEX_IMAGE" and node.image is not None:
                yield node.image, target
            if node.as_pointer() not in seen:
                seen.add(node.as_pointer())
                pending.extend(node.inputs)


def material_image(material):
    """The image that shows a material's colours, if any: what its Base Color uses, or for a
    material built from other nodes, the likeliest one."""
    if material is None or not material.use_nodes or material.node_tree is None:
        return None
    tree = material.node_tree
    shader = next((node for node in tree.nodes if node.type == "BSDF_PRINCIPLED"), None)
    if shader is not None:
        return next((image for image, _socket in _images_towards(tree, shader.inputs["Base Color"])), None)
    output = output_node(tree)
    best, best_score = None, 0
    for image, socket in _images_towards(tree, output.inputs["Surface"]) if output is not None else ():
        if image.colorspace_settings.name != "sRGB" or image.get("ship_normal_for"):
            continue
        name = socket.name.lower()
        score = 1 + (socket.type == "RGBA") + 2 * any(word in name for word in ("base", "albedo", "diffuse"))
        if score > best_score:
            best, best_score = image, score
    return best


def is_new_image_material(material):
    """True for a brand-new material: it wasn't imported from the game."""
    return material is not None and "ship_uv_mode" not in material and "ship_texture_path" not in material


def new_texture_path(folder, material):
    """Resource path of a new material's texture. Its maps and nodes are named after it, so every
    material has its own, even when two of them use the same image."""
    return f"{folder}/shipTex_{crc64(material.name):016X}"


def material_texture_path(material, folder):
    """Resource path of a material's texture in the game, or "" if it has none."""
    if is_new_image_material(material):
        return new_texture_path(folder, material)
    return material.get("ship_texture_path") or ""


def _flat_color(material):
    """(r, g, b) bytes for a new material without an image."""
    shader = next(
        (node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED"), None
    ) if material.use_nodes and material.node_tree is not None else None
    if shader is None:
        return 255, 255, 255
    color = Color(shader.inputs["Base Color"].default_value[:3]).from_scene_linear_to_srgb()
    return tuple(max(0, min(255, round(channel * 255))) for channel in color)


def material_look(material, image):
    """How a new material is drawn. A picture with see-through pixels makes it cut-out (hair cards,
    leaves), with softly faded edges where its alpha fades; a cut-out material shows both sides unless
    its Backface Culling box is ticked."""
    from .op_paint import image_rgba

    if image is None:
        return MaterialLook()
    rgba = image_rgba(image)[2]
    if not has_meaningful_alpha(rgba):
        return MaterialLook()
    return MaterialLook(
        cutout=True, two_sided=not material.use_backface_culling, soft_edges=has_soft_alpha(rgba)
    )


class NewTextures:
    """Textures of new (non-game) materials: their image, or a plain colour, and their look."""

    def __init__(self, scene, folder=None):
        self.folder = folder or f"objects/{scene}"
        self.images = {}
        self.material_looks = {}

    def add(self, material):
        image = material_image(material)
        if image is None:
            source, size = _flat_color(material), (32, 32)
        else:
            source, size = image, (int(image.size[0]), int(image.size[1]))
        if min(size) <= 0:
            raise ValueError(f"Image {image.name!r} of material {material.name!r} has no pixels; is its file missing?")
        path = new_texture_path(self.folder, material)
        if path not in self.images:
            self.images[path] = (source, virtual_texture_size(*size))
            self.material_looks[path] = material_look(material, image)
        return path, self.images[path][1]

    def sizes(self):
        return {path: size for path, (_source, size) in self.images.items()}

    def looks(self):
        return dict(self.material_looks)

    def resources(self, used):
        from .op_paint import image_rgba

        result = {}
        for path in sorted(used):
            source, (load_width, load_height) = self.images[path]
            if isinstance(source, tuple):
                width, height, rgba = 32, 32, bytes((*source, 255)) * (32 * 32)
            else:
                width, height, rgba = image_rgba(source)
            result[path] = encode_new_texture(load_width, load_height, width, height, rgba)
        return result


def _material_info(material, new_textures=None):
    if material is None:
        raise ValueError("A face has no material; give it one of the part's materials")
    if "ship_uv_mode" not in material:
        if new_textures is None:
            raise ValueError(
                f"Material {material.name!r} did not come from the game; "
                "use one of the part's imported materials"
            )
        path, (width, height) = new_textures.add(material)
        return new_material_key(path, False), new_material_mode(width, height), width, height
    mode_text = material["ship_uv_mode"]
    mode = json.loads(mode_text) if mode_text else None
    segment = int(material.get("ship_segment", -1))
    width, height = (list(material.get("ship_texture_size", [0, 0])) + [0, 0])[:2]
    key = (
        (material.get("ship_texture_path") or None) if segment < 0 else None,
        material.get("ship_palette_path") or None,
        int(material.get("ship_palette_index", 0)),
        bool(material.get("ship_uses_vertex_colors", True)),
        None if segment < 0 else segment,
        mode_key(mode) if mode is not None else None,
    )
    return key, mode, int(width), int(height)


class _PartExport:
    """One imported object's triangles, grouped by source display list."""

    def __init__(self, obj, armature, pose_inverse, slot_of, bone_index, archive, scene,
                 new_textures, helpers=(), imported_inverse=None):
        self.obj = obj
        self.helpers = set(helpers)
        self.helper_vertices = 0
        self.blended_vertices = 0
        self.second_bones = []
        self.new_textures = new_textures
        self.own = int(obj["ship_own_limb"])
        source = obj.get("ship_attach_source", "limb")
        self.own_matrix = (
            limb_matrix_ref(slot_of[self.own])
            if source in _OWN_CONTEXT_SOURCES and self.own in slot_of
            else None
        )
        self.root_lists = list(obj.get("ship_root_dls", []))
        if not self.root_lists:
            raise ValueError(f"{obj.name}: missing source data; re-import the character")
        self.parse = parse_scene(
            archive, scene, resource_folder="objects", display_lists=self.root_lists,
            # Lists kept in another object's folder (masks) are followed there.
            follow_folders=SHARED_FOLDERS + tuple(sorted({
                path.rsplit("/", 1)[0] + "/" for path in self.root_lists
                if not path.startswith(f"objects/{scene}/")
            })),
        )
        self.weight_fixes = 0
        self.list_vertex_colors = self._list_lighting()
        placement = obj.get("ship_part_placement")
        if placement is not None:
            # Items the game places in code (a stick in the hand): undo that placement.
            matrix = Matrix([list(placement[row * 4:row * 4 + 4]) for row in range(4)])
            pose_inverse = list(pose_inverse)
            pose_inverse[self.own] = matrix.inverted() @ pose_inverse[self.own]
            if imported_inverse is not None:
                imported_inverse = list(imported_inverse)
                imported_inverse[self.own] = matrix.inverted() @ imported_inverse[self.own]
        if imported_inverse is not None and self._as_imported(armature, imported_inverse[self.own]):
            pose_inverse = imported_inverse
        self.triangles = self._triangles(armature, pose_inverse, slot_of, bone_index)

    def _as_imported(self, armature, own_inverse):
        """Whether every vertex is where the import put it."""
        mesh = self.obj.data
        index = mesh.attributes.get("orig_index")
        if index is None:
            return False
        vertices = self.parse["vertices"]
        place = own_inverse @ armature.matrix_world.inverted() @ self.obj.matrix_world
        for vertex, stored in zip(mesh.vertices, index.data):
            if not 0 <= stored.value < len(vertices):
                return False
            position, original = _blender_to_game(place @ vertex.co), vertices[stored.value]
            if any(abs(position[axis] - original[axis]) > MOVED_TOLERANCE for axis in range(3)):
                return False
        return True

    def _list_lighting(self):
        """Whether each list ends with pre-lit (vertex colour) faces; new materials follow it."""
        last = {}
        for face, (display_list, offset, *_rest) in zip(self.parse["faces"], self.parse["face_src"]):
            if display_list not in last or offset >= last[display_list][0]:
                material = self.parse["materials"][face[3]]
                last[display_list] = (offset, bool(material.get("uses_vertex_colors", True)))
        return {display_list: value for display_list, (_offset, value) in last.items()}

    def _vertex_bones(self, mesh, slot_of, bone_index):
        group_bones = {
            group.index: bone_index.get(group.name) for group in self.obj.vertex_groups
        }
        group_names = {group.index: group.name for group in self.obj.vertex_groups}
        bones = []
        for vertex in mesh.vertices:
            # Helper groups map to their game bone, so their weights add up there.
            totals = {}
            for element in vertex.groups:
                bone = group_bones.get(element.group)
                if bone is None or element.weight <= 0.0:
                    continue
                totals[bone] = totals.get(bone, 0.0) + element.weight
            if any(group_names[e.group] in self.helpers for e in vertex.groups if e.weight > 0.0):
                self.helper_vertices += 1
            bone, second, weight = two_strongest(totals, usable=lambda other: other in slot_of)
            if bone is None:
                bone = self.own
            if bone != self.own and bone not in slot_of:
                # Only limbs that draw a mesh get a matrix slot the list can load.
                self.weight_fixes += 1
                bone = self.own
            if second == bone:
                second, weight = None, 0
            if second is not None:
                self.blended_vertices += 1
            bones.append(bone)
            self.second_bones.append((second, weight))
        return bones

    def _triangles(self, armature, pose_inverse, slot_of, bone_index):
        obj = self.obj
        mesh = obj.data
        mesh.calc_loop_triangles()
        to_armature = armature.matrix_world.inverted() @ obj.matrix_world
        normal_to_armature = to_armature.to_3x3()
        bones = self._vertex_bones(mesh, slot_of, bone_index)

        explicit = mesh.attributes.get("ship_explicit_matrix")
        original_index = mesh.attributes.get("orig_index")
        source_attribute = mesh.attributes.get("ship_src_dl")
        offset_attribute = mesh.attributes.get("ship_src_offset")
        colors = mesh.color_attributes.get("Color")
        uv_layer = mesh.uv_layers.active
        if None in (source_attribute, offset_attribute, colors, uv_layer):
            raise ValueError(f"{obj.name}: missing imported attributes; re-import the character")
        source_lists = list(obj["ship_source_dls"])
        parsed_vertices = self.parse["vertices"]

        corners_by_vertex = {}

        def vertex_data(index):
            if index in corners_by_vertex:
                return corners_by_vertex[index]
            bone = bones[index]
            world = to_armature @ mesh.vertices[index].co
            local = pose_inverse[bone] @ world
            position = _blender_to_game(local)
            rgba = tuple(
                max(0, min(255, round(channel * 255)))
                for channel in colors.data[index].color_srgb
            )
            original = None
            if original_index is not None:
                stored = original_index.data[index].value
                if 0 <= stored < len(parsed_vertices):
                    original = parsed_vertices[stored]
            moved = original is None or any(
                abs(position[axis] - original[axis]) > MOVED_TOLERANCE for axis in range(3)
            )
            is_explicit = bool(explicit.data[index].value) if explicit is not None else False
            if bone == self.own and (self.own_matrix is not None or not is_explicit):
                matrix = None
            else:
                matrix = limb_matrix_ref(slot_of[bone])
            normal = None
            if moved:
                rest_normal = pose_inverse[bone].to_3x3() @ (
                    normal_to_armature @ mesh.vertices[index].normal
                )
                normal = _game_direction(rest_normal).normalized()
            blend = None
            second, weight = self.second_bones[index]
            if second is not None:
                # Drawn at the mix of both bones' placements (Artist Hub engine).
                blend = (slot_of[second], weight, _blender_to_game(pose_inverse[second] @ world))
            corners_by_vertex[index] = (position, rgba, matrix, normal, original, blend)
            return corners_by_vertex[index]

        result = {}
        for triangle in mesh.loop_triangles:
            polygon = mesh.polygons[triangle.polygon_index]
            material = (
                obj.material_slots[polygon.material_index].material
                if obj.material_slots else None
            )
            key, mode, width, height = _material_info(material, self.new_textures)
            source_index = source_attribute.data[polygon.index].value
            if not 0 <= source_index < len(source_lists):
                source_index = 0
            display_list = source_lists[source_index]
            if is_new_material(key):
                key = new_material_key(key[0], self.list_vertex_colors.get(display_list, False))
            lit = not key[3]
            corners = []
            for loop_index, vertex_index in zip(triangle.loops, triangle.vertices):
                position, rgba, matrix, normal, original, blend = vertex_data(vertex_index)
                if lit and normal is not None:
                    # Lit surfaces keep their normal in the colour bytes.
                    rgba = (
                        round(normal.x * 120) & 0xFF,
                        round(normal.y * 120) & 0xFF,
                        round(normal.z * 120) & 0xFF,
                        rgba[3],
                    )
                if width and height:
                    u, v = uv_layer.data[loop_index].uv
                    st = uv_to_raw(mode, width, height, u, v)
                elif original is not None:
                    st = (original[3], original[4])
                else:
                    st = (0, 0)
                corners.append(Corner(position, (int(st[0]), int(st[1])), rgba, matrix, blend))
            result.setdefault(display_list, []).append(Triangle(
                tuple(corners), key, offset_attribute.data[polygon.index].value
            ))
        return result


def character_modifications(context, archive, scene, skeleton, collection_name):
    """Return (modifications, report lines) for an edited character."""
    collection = bpy.data.collections.get(collection_name)
    if collection is None:
        raise ValueError(f"Collection {collection_name!r} not found; import the character first")
    armature = _armature(collection)
    imported = _pose_matrices(armature)
    pose_matrices, joint_translations, moved_joints = check_skeleton_lock(armature, skeleton, imported)
    # The mesh is un-posed relative to the moved joints, so the game shows it where it
    # sits in Blender.
    pose_inverse = [matrix.inverted() for matrix in pose_matrices]
    # Swappable parts are drawn at their bone by the game's code, so they're measured from
    # wherever it is now, the root too. Ones nobody touched (often hidden: masks, swords)
    # follow their bone by themselves.
    imported_inverse = [matrix.inverted() for matrix in imported]
    part_inverse = list(pose_inverse)
    for index, parent in enumerate(skeleton.parents):
        if parent is None and armature["ship_bone_names"][index] in moved_joints:
            matrix = imported[index].copy()
            matrix.translation = armature.data.bones[armature["ship_bone_names"][index]].head_local
            part_inverse[index] = matrix.inverted()
    if skeleton.skeleton_type == 1:
        slot_of = {
            limb: slot for slot, limb in enumerate(armature["ship_matrix_limb_order"])
        }
    elif moving_bone_names(armature):
        # Rigid skeletons have no limb-matrix table in the game. With new moving bones the
        # Artist Hub engine makes one: a slot per limb, by limb number, then the new bones.
        slot_of = {limb: limb for limb in range(len(skeleton.limbs))}
    else:
        # Without one, every vertex follows its own part's bone.
        slot_of = {}
    bone_index = {name: index for index, name in enumerate(armature["ship_bone_names"])}
    helpers = helper_bones(armature)
    bone_index.update(helpers)

    vertex_header = None
    prefix = f"objects/{scene}/"
    for name in archive.names:
        if name.startswith(prefix):
            data = archive.read_entry(name) or b""
            if data[4:8] == b"RRAO":
                vertex_header = data[:0x40]
                break
    if vertex_header is None:
        raise ValueError(f"No vertex resource found in {scene} to copy a header from")

    new_textures = NewTextures(scene)
    if any(limb.skin is not None for limb in skeleton.limbs) and moving_bone_names(armature):
        raise ValueError(
            "New moving bones aren't supported on skin characters (such as Epona) yet; "
            "untick \"Moves in the game\" on the new bones"
        )
    # New moving bones first: it refuses game parts weighted to them.
    moving_changes, moving_report, moving_textures, moving_objects, blends = moving_bone_modifications(
        context, archive, scene, skeleton, armature, collection, pose_matrices, slot_of,
        new_textures, _material_info,
    )
    parts = []
    skin_parts = []
    ignored = []
    for obj in _collection_objects(collection):
        if obj.type != "MESH":
            continue
        if obj.get("ship_skin"):
            skin_parts.append(SkinPartExport(
                obj, armature, skeleton, pose_matrices, pose_inverse, bone_index, archive,
                scene, new_textures, _material_info,
            ))
            continue
        if "ship_own_limb" not in obj:
            if obj.name not in moving_objects:
                ignored.append(obj.name)
            continue
        swappable = "ship_attach_source" in obj
        parts.append(_PartExport(
            obj, armature, part_inverse if swappable else pose_inverse, slot_of, bone_index, archive, scene,
            new_textures, helpers, imported_inverse if swappable and moved_joints else None,
        ))

    # A display list can appear in several parts (a sub-list called by two
    # variants). Write it once; refuse if two parts changed it differently.
    changed = {}
    for part in parts:
        for display_list, triangles in part.triangles.items():
            before = original_triangles(part.parse, display_list, part.own_matrix)
            if triangles_equal(triangles, before):
                continue
            previous = changed.get(display_list)
            if previous is not None and not triangles_equal(previous[1], triangles):
                raise ValueError(
                    f"{display_list.rsplit('/', 1)[-1]} is shared by {previous[0].obj.name} and "
                    f"{part.obj.name}, which were edited differently; edit only one of them"
                )
            changed[display_list] = (part, triangles)

    # Parts whose faces were all deleted still need their lists emptied.
    for part in parts:
        for display_list in {source[0] for source in part.parse["face_src"]}:
            if display_list not in part.triangles and display_list not in changed:
                changed[display_list] = (part, [])

    modifications = {}
    report = []
    used_textures = set()
    kept_combiner = []
    for display_list, (part, triangles) in sorted(changed.items()):
        data = archive.read_entry(display_list)
        if data is None:
            raise ValueError(f"Missing display list {display_list}")
        vertex_path = vertex_resource_path(display_list)
        result = rebuild_display_list(
            display_list,
            data,
            part.parse,
            triangles,
            vertex_path,
            vertex_header,
            part.own_matrix,
            new_textures.sizes(),
            new_texture_looks=new_textures.looks(),
        )
        used_textures.update(
            triangle.material[0] for triangle in triangles if is_new_material(triangle.material)
        )
        if result.kept_combiner:
            kept_combiner.append(display_list.rsplit("/", 1)[-1])
        modifications[display_list] = result.display_list
        modifications[vertex_path] = result.vertices
        if result.blends:
            blends[vertex_path] = result.blends
        report.append(
            f"{display_list.rsplit('/', 1)[-1]}: {len(triangles)} triangles, "
            f"{result.vertex_count} vertices"
        )

    for skin_part in skin_parts:
        if not skin_part.changed():
            continue
        skin_changes, skin_result = skin_part.modifications(
            archive, vertex_header, new_textures.sizes(), new_textures.looks()
        )
        modifications.update(skin_changes)
        used_textures.update(
            triangle.material[0] for triangle in skin_part.triangles
            if is_new_material(triangle.material)
        )
        report.append(
            f"{skin_part.display_list.rsplit('/', 1)[-1]} (skin mesh): {len(skin_part.triangles)} "
            f"triangles, {skin_result.vertex_count} vertices, {skin_part.moved} moved or reweighted"
        )
    modifications.update(moving_changes)
    report.extend(moving_report)
    if blends:
        modifications[skeleton.resource_path + "_blend"] = blob_resource(blend_data(blends))
        report.append(
            f"{sum(len(entries) for entries in blends.values())} vertices blended between two "
            "bones (needs the Casper's Artist Hub engine; other 2S2H builds use the stronger bone)"
        )
    used_textures |= moving_textures
    if used_textures:
        modifications.update(new_textures.resources(used_textures))
        report.append(f"{len(used_textures)} new textures")
    if kept_combiner:
        report.append(
            "New materials on " + ", ".join(kept_combiner[:3])
            + " are coloured the way that part mixes its textures (it may tint them)"
        )
    for index, translation in sorted(joint_translations.items()):
        limb = skeleton.limbs[index]
        limb_data = archive.read_entry(limb.resource_path)
        if limb_data is None:
            raise ValueError(f"Missing skeleton limb {limb.resource_path}")
        modifications[limb.resource_path] = limb_with_translation(limb_data, limb, translation)
    if joint_translations:
        report.append(
            f"{len(joint_translations)} joints moved ({', '.join(moved_joints[:4])}"
            f"{', ...' if len(moved_joints) > 4 else ''}). The game's animations "
            "weren't made for these proportions, so feet can sink into or float above the ground; "
            "load an animation to see it, and edit it to fix it."
        )
    if modifications:
        skeleton_data = archive.read_entry(skeleton.resource_path)
        modifications[skeleton.resource_path] = mark_custom(skeleton_data)
    helper_vertices = sum(part.helper_vertices for part in parts)
    if helpers:
        line = f"{len(helpers)} helper bones were not exported"
        if helper_vertices:
            line += (
                f"; {helper_vertices} vertices weighted to them follow the game bone above "
                "each helper"
            )
        report.append(line)
    fixes = sum(part.weight_fixes for part in parts)
    if fixes:
        report.append(
            f"{fixes} vertices were weighted to a bone without a mesh (no matrix slot) "
            "and now follow their part's own bone"
        )
    if ignored:
        report.append(f"Ignored objects that were not imported from the game: {', '.join(ignored[:5])}")
    return modifications, report


__all__ = [
    "character_modifications",
    "check_skeleton_lock",
    "game_parents",
    "helper_bones",
]
