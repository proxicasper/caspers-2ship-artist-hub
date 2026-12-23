"""Export a character's skin mesh (Epona's body): the game places each of its vertices
at the weighted mix of several bones, every frame.

Each Blender vertex becomes one skin position: its offset in the rest space of every
bone it is weighted to (helpers merged into their game bone), with whole-percent
weights. A vertex that was neither moved nor reweighted keeps the game's own numbers,
so an untouched mesh writes nothing. The mesh's display list is rebuilt to load its
vertices from the skin buffer (segment 8), and the limb resource gets the new buffer
size and positions.
"""

from mathutils import Vector

from ..core.character_writer import (
    Corner,
    Triangle,
    is_new_material,
    material_key,
    new_material_key,
    rebuild_display_list,
)
from ..core.skeleton_parser import SkinModification
from ..core.skin import (
    SKIN_VERTEX_SEGMENT,
    parse_skin_limb,
    percent_weights,
    skin_limb_resource,
)
from ..core.uv_mapping import uv_to_raw

GAME_SCALE = 0.01
MOVED_TOLERANCE = 1.0  # game units
WEIGHT_TOLERANCE = 0.01


def _blender_to_game(vector):
    return (
        round(vector.x / GAME_SCALE),
        round(vector.z / GAME_SCALE),
        round(-vector.y / GAME_SCALE),
    )


def _game_to_blender(position):
    x, y, z = position
    return Vector((x * GAME_SCALE, -z * GAME_SCALE, y * GAME_SCALE))


def _signed(byte):
    return byte - 256 if byte > 127 else byte


def _canonical(corners, material):
    rotations = [corners[i:] + corners[:i] for i in range(3)]
    return repr((min(rotations, key=repr), material))


class SkinPartExport:
    """One imported skin mesh and what it should write."""

    def __init__(self, obj, armature, skeleton, pose_matrices, pose_inverse, bone_index,
                 archive, scene, new_textures, material_info):
        self.obj = obj
        self.limb_index = int(obj["ship_own_limb"])
        self.limb = skeleton.limbs[self.limb_index]
        if self.limb.skin is None:
            raise ValueError(f"{obj.name}: its bone has no skin mesh; re-import the character")
        self.display_list = self.limb.skin.display_list
        self.parse = parse_skin_limb(archive, scene, self.limb)
        self.moved = 0
        self.positions = {}

        # Buffer index -> the game's own modification, to keep unedited vertices exact.
        original_modification = {}
        for modification in self.limb.skin.modifications:
            for vertex in modification.vertices:
                original_modification[vertex[0]] = modification
        base = self.parse["skin_base"]

        mesh = obj.data
        mesh.calc_loop_triangles()
        to_armature = armature.matrix_world.inverted() @ obj.matrix_world
        normal_to_armature = to_armature.to_3x3()
        group_bones = {group.index: bone_index.get(group.name) for group in obj.vertex_groups}
        original_index = mesh.attributes.get("orig_index")
        colors = mesh.color_attributes.get("Color")
        uv_layer = mesh.uv_layers.active
        source_attribute = mesh.attributes.get("ship_src_offset")
        if None in (original_index, colors, uv_layer, source_attribute):
            raise ValueError(f"{obj.name}: missing imported attributes; re-import the character")

        vertex_info = {}
        for vertex in mesh.vertices:
            totals = {}
            for element in vertex.groups:
                bone = group_bones.get(element.group)
                if bone is not None and element.weight > 0.0:
                    totals[bone] = totals.get(bone, 0.0) + element.weight
            world = to_armature @ vertex.co
            rgba = tuple(
                max(0, min(255, round(channel * 255)))
                for channel in colors.data[vertex.index].color_srgb
            )
            stored = original_index.data[vertex.index].value - base
            modification = original_modification.get(stored)
            if modification is not None and self._unchanged(modification, totals, world, pose_matrices):
                vertex_info[vertex.index] = (modification.transforms, modification.main, rgba)
                continue
            weights = percent_weights(sorted(totals.items()))
            if not weights:
                raise ValueError(
                    f"{obj.name}: vertex {vertex.index} has no weight on the character's bones"
                )
            if len(weights) == 1:
                weights = [(weights[0][0], 100)]
            transforms = tuple(
                (bone, _blender_to_game(pose_inverse[bone] @ world), weight)
                for bone, weight in weights
            )
            main_bone = weights[0][0]
            normal = pose_inverse[main_bone].to_3x3() @ (normal_to_armature @ vertex.normal)
            normal = Vector((normal.x, normal.z, -normal.y)).normalized()
            rgba = (
                round(normal.x * 120) & 0xFF,
                round(normal.y * 120) & 0xFF,
                round(normal.z * 120) & 0xFF,
                rgba[3],
            )
            vertex_info[vertex.index] = (transforms, 0, rgba)
            self.moved += 1
        self.vertex_info = vertex_info

        triangles = []
        for triangle in mesh.loop_triangles:
            polygon = mesh.polygons[triangle.polygon_index]
            material = (
                obj.material_slots[polygon.material_index].material
                if obj.material_slots else None
            )
            key, mode, width, height = material_info(material, new_textures)
            if is_new_material(key):
                key = new_material_key(key[0], False)
            corners = []
            for loop_index, vertex_index in zip(triangle.loops, triangle.vertices):
                _transforms, _main, rgba = vertex_info[vertex_index]
                if width and height:
                    u, v = uv_layer.data[loop_index].uv
                    st = uv_to_raw(mode, width, height, u, v)
                else:
                    st = (0, 0)
                corners.append(Corner(
                    (0, 0, 0), (int(st[0]), int(st[1])), rgba, None, None, vertex_index
                ))
            triangles.append(Triangle(
                tuple(corners), key, source_attribute.data[polygon.index].value
            ))
        self.triangles = triangles

    def _unchanged(self, modification, totals, world, pose_matrices):
        transforms = modification.transforms
        if len(transforms) == 1:
            original = {transforms[0][0]: 1.0}
        else:
            original = {limb: weight / 100.0 for limb, _offset, weight in transforms}
        total = sum(totals.values())
        if total <= 0.0 or set(original) != {bone for bone, w in totals.items() if w / total >= WEIGHT_TOLERANCE}:
            return False
        if any(abs(totals.get(bone, 0.0) / total - weight) > WEIGHT_TOLERANCE
               for bone, weight in original.items()):
            return False
        placed = Vector((0.0, 0.0, 0.0))
        for limb, offset, _weight in transforms:
            placed += original[limb] * (pose_matrices[limb] @ _game_to_blender(offset))
        return (placed - world).length <= MOVED_TOLERANCE * GAME_SCALE

    def changed(self):
        """True when the mesh draws anything other than the game's own skin mesh."""
        parse = self.parse
        base = parse["skin_base"]
        original_modification = {}
        for modification in self.limb.skin.modifications:
            for vertex in modification.vertices:
                original_modification[vertex[0]] = modification
        uv_modes = parse.get("uv_modes") or []
        face_uv_modes = parse.get("face_uv_modes") or [None] * len(parse["faces"])
        before = []
        for face, mode_index in zip(parse["faces"], face_uv_modes):
            corners = []
            for vertex_index in face[:3]:
                record = parse["vertices"][vertex_index]
                modification = original_modification.get(vertex_index - base)
                if modification is None:
                    return True
                corners.append((modification.transforms, modification.main,
                                (record[3], record[4]), tuple(record[5:9])))
            mode = uv_modes[mode_index] if mode_index is not None else None
            before.append(_canonical(corners, material_key(parse["materials"][face[3]], mode)))
        after = []
        for triangle in self.triangles:
            corners = []
            for corner in triangle.corners:
                transforms, main, _rgba = self.vertex_info[corner.tag]
                corners.append((transforms, main, corner.st, corner.rgba))
            after.append(_canonical(corners, triangle.material))
        return sorted(before) != sorted(after)

    def modifications(self, archive, vertex_header, new_texture_sizes, new_texture_looks=None):
        """The rebuilt display list and limb resource."""
        data = archive.read_entry(self.display_list)
        if data is None:
            raise ValueError(f"Missing display list {self.display_list}")
        result = rebuild_display_list(
            self.display_list,
            data,
            self.parse,
            self.triangles,
            self.display_list + "#skin",
            vertex_header,
            None,
            new_texture_sizes,
            vertex_segment=SKIN_VERTEX_SEGMENT,
            new_texture_looks=new_texture_looks,
        )
        records = {}
        order = []
        for record_index, corner in enumerate(result.record_corners):
            if corner.tag not in records:
                records[corner.tag] = []
                order.append(corner.tag)
            nx, ny, nz, alpha = corner.rgba
            records[corner.tag].append(
                (record_index, corner.st[0], corner.st[1], _signed(nx), _signed(ny), _signed(nz), alpha)
            )
        modifications = []
        for tag in order:
            transforms, main, _rgba = self.vertex_info[tag]
            modifications.append(SkinModification(main, tuple(records[tag]), tuple(transforms)))
        limb_data = archive.read_entry(self.limb.resource_path)
        if limb_data is None:
            raise ValueError(f"Missing skeleton limb {self.limb.resource_path}")
        return {
            self.display_list: result.display_list,
            self.limb.resource_path: skin_limb_resource(
                limb_data, self.limb.resource_path, len(result.record_corners), modifications
            ),
        }, result


__all__ = ["SkinPartExport"]
