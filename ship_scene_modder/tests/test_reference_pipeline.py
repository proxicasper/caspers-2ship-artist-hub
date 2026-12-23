import math
import struct
import tempfile
import types
import unittest
from collections import Counter
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile

import numpy

from ship_scene_modder.core import (
    MeshInput,
    MeshPolygon,
    MeshVertex,
    Skeleton,
    SkeletonLimb,
    build_collision_from_mesh_with_stats,
    decode_ia4,
    decode_texture,
    decode_palette,
    encode_rgba32_resource,
    encode_replacement_texture,
    encode_new_texture,
    parse_texture_resource,
    replacement_scales,
    texture_resource_header,
    has_meaningful_alpha,
    has_soft_alpha,
    open_o2r,
    parse_object_skeleton,
    parse_collision_header,
    parse_scene,
    parse_player_animation_frame,
    parse_skeleton_rest_pose,
    write_back_scene,
)
from ship_scene_modder.core import f3d_writer
from ship_scene_modder.core.col_codec import CollisionPolygon, SurfaceType, build_collision_from_mesh_with_stats
from ship_scene_modder.core.collision_match import _slivers, match_collision
from ship_scene_modder.core.surface_names import PLAIN, SPECIAL, WAYS_OUT, describe, scene_exits, surface_names
from ship_scene_modder.core.asset_catalog import scan_archive_assets
from ship_scene_modder.core.character_writer import (
    Corner,
    Triangle,
    display_list_sections,
    MaterialLook,
    is_new_material,
    material_key,
    new_material_key,
    virtual_texture_size,
    limb_matrix_ref,
    original_triangles,
    blend_data,
    rebuild_display_list,
    triangles_equal,
    vertex_resource_path,
)
from ship_scene_modder.core.bone_helpers import two_strongest
from ship_scene_modder.core.crc64 import crc64
from ship_scene_modder.core.material_map import pack_emission, pack_material_map, scale_normals
from ship_scene_modder.core.f3d_parser import (
    VERTEX_DATA_OFFSET,
    VERTEX_RECORD,
    segment_texture_candidates,
)
from ship_scene_modder.core.animation_pose import frame_pose
from ship_scene_modder.core.skeleton_parser import Skeleton, SkeletonLimb, parse_animation
from ship_scene_modder.core.character_parts import (
    attachment_display_lists,
    bone_from_matrix_refs,
    bone_from_name,
    folder_of,
    held_items,
    limb_part_names,
    placement_matrix,
    player_masks,
)
from ship_scene_modder.core.tpose_retarget import (
    Limb,
    choose_order,
    lateral_axis_hints,
    mv,
    pose,
    tpose,
)


def _vertex_record(index, point):
    return struct.pack(
        "<hhhHhhBBBB", *point, 0, point[0], point[2], 10 + index, 20, 30, 255
    )


def _texture_file(texture_type, width, height):
    # Tagged like real archive textures, so suffix-named (object) textures resolve too.
    return (
        bytes(4) + b"XETO" + bytes(0x38)
        + struct.pack("<IIII", texture_type, width, height, width * height * 2)
        + bytes(0x10)
        + bytes(width * height * 2)
    )


def _resource_file(magic, payload):
    return bytes(4) + magic + bytes(0x40 - 8) + payload


def _write_resource_string(value):
    encoded = value.encode()
    return struct.pack("<i", len(encoded)) + encoded


def _skeleton_fixture(limb_type=2):
    object_name = "TEST_SKELETON"
    prefix = f"objects/{object_name}/"
    root_path = prefix + "rootLimb"
    child_path = prefix + "childLimb"
    display_list = prefix + "childDL"
    secondary_display_list = prefix + "childDL2"

    def limb_resource(
        translation, child, sibling, limb_display_list, limb_display_list_2=""
    ):
        payload = (
            struct.pack("<BB", limb_type, 0)
            + _write_resource_string("")
            + struct.pack("<HI", 0, 0)
            + _write_resource_string("")
            + bytes(12 + 6)
            + _write_resource_string("")
            + _write_resource_string("")
            + _write_resource_string(limb_display_list)
            + _write_resource_string(limb_display_list_2)
            + struct.pack("<hhhBB", *translation, child, sibling)
        )
        return _resource_file(b"BLSO", payload)

    skeleton_payload = (
        struct.pack("<BBIIBI", 1, limb_type, 2, 1, limb_type, 2)
        + _write_resource_string(root_path)
        + _write_resource_string(child_path)
    )
    return {
        prefix + "skeleton": _resource_file(b"LKSO", skeleton_payload),
        root_path: limb_resource((0, 10, 0), 1, 0xFF, ""),
        child_path: limb_resource(
            (0, 20, 0), 0xFF, 0xFF, display_list, secondary_display_list
        ),
    }


def _make_display_list_fixture(object_names=False):
    if object_names:
        # Object folders mostly name resources by suffix (gFooDL, gFooTex) instead of DL_/Tex_.
        scene = "object_test"
        prefix = f"objects/{scene}/"
        vertex_name = prefix + "object_testVtx_000000"
        texture1 = prefix + "gTestFloorTex"
        texture2 = prefix + "gTestWallTex"
        root_name = prefix + "gTestBuildingDL"
        sub_name = prefix + "gTestWallDL"
    else:
        scene = "Z2_TEST"
        prefix = f"scenes/nonmq/{scene}/"
        vertex_name = prefix + "Z2_TEST_room_00Vtx_000000"
        texture1 = prefix + "Z2_TEST_room_00Tex_000010"
        texture2 = prefix + "Z2_TEST_room_00Tex_000020"
        root_name = prefix + "Z2_TEST_room_00DL_000100"
        sub_name = prefix + "Z2_TEST_room_00DL_000200"
    vertices = [
        (0, 0, 0), (100, 0, 0), (0, 0, 100), (100, 0, 100), (0, 0, 200),
        (100, 0, 200), (300, 0, 0), (400, 0, 0), (300, 0, 100),
    ]

    def path_hash(name):
        from ship_scene_modder.core.crc64 import crc64
        return crc64(name)

    def big(opcode, low_word, word1, name):
        hashed = path_hash(name)
        return struct.pack(
            "<IIII", (opcode << 24) | low_word, word1, hashed >> 32, hashed & 0xFFFFFFFF
        )

    def op8(opcode, word1=0):
        return struct.pack("<II", opcode << 24, word1)

    def tri1(a, b, c):
        return struct.pack("<II", 0x05000000 | (a * 2 << 16) | (b * 2 << 8) | c * 2, 0)

    def tri2(first, second):
        word0 = 0x06000000 | (first[0] * 2 << 16) | (first[1] * 2 << 8) | first[2] * 2
        word1 = (second[0] * 2 << 16) | (second[1] * 2 << 8) | second[2] * 2
        return struct.pack("<II", word0, word1)

    def setup(texture):
        return (
            op8(0xE7) + big(0x20, 0, 0, texture) + op8(0xF5, 0x07054150)
            + op8(0xE6) + op8(0xF3, 0x073FF100) + op8(0xE7)
            + op8(0xF5, 0x00054150) + op8(0xF2, 0x0007C07C)
            + op8(0xFA, 0xFFFFFFFF) + op8(0xD9, 0x00230405)
        )

    end = op8(0xDF)
    root_commands = (
        setup(texture1)
        + op8(0xDA, 0x0D0001C1)
        + big(0x32, (3 << 12) | (3 << 1), 0, vertex_name)
        + op8(0xDA, 0x0D000201)
        + big(0x32, (3 << 12) | (6 << 1), 3 * 16, vertex_name)
        + op8(0xDE, 0x09000001)
        + op8(0x2A, 0x23FBDE64)
        + tri1(0, 1, 2)
        + tri1(1, 3, 2)
        + tri2((2, 3, 4), (3, 5, 4))
        + big(0x31, 0, 0, sub_name)
        + end
    )
    sub_commands = (
        setup(texture2)
        + big(0x32, (3 << 12) | (3 << 1), 6 * 16, vertex_name)
        + tri1(0, 1, 2)
        + end
    )
    archive = {
        vertex_name: (
            bytes(0x40) + struct.pack("<II", 0x19, len(vertices))
            + b"".join(_vertex_record(i, point) for i, point in enumerate(vertices))
        ),
        texture1: _texture_file(2, 8, 8),
        texture2: _texture_file(2, 8, 8),
        root_name: bytes(0x48) + root_commands,
        sub_name: bytes(0x48) + sub_commands,
    }
    return scene, archive


def _make_shared_palette_fixture():
    scene = "Z2_SHARED_PALETTE"
    prefix = f"scenes/nonmq/{scene}/"
    vertex_name = prefix + "Z2_SHARED_PALETTEVtx_000000"
    display_list = prefix + "Z2_SHARED_PALETTEDL_000000"
    texture = "misc/scene_texture_08/scene_texture_08_Tex_000010"
    palette = "misc/scene_texture_08/gLinkHumanSkinTLUT"

    def big(opcode, low_word, word1, name):
        from ship_scene_modder.core.crc64 import crc64
        hashed = crc64(name)
        return struct.pack(
            "<IIII", (opcode << 24) | low_word, word1, hashed >> 32, hashed & 0xFFFFFFFF
        )

    def op8(opcode, word1=0):
        return struct.pack("<II", opcode << 24, word1)

    palette_words = [(31 << 11) | 1] * 16 + [(31 << 1) | 1] * 16
    palette_data = b"".join(struct.pack(">H", value) for value in palette_words)
    texture_data = bytes((0x10,))
    commands = (
        big(0x20, 0, 0, palette)
        + op8(0xF5, 7 << 24)
        + op8(0xF0, (7 << 24) | (31 << 14))
        + big(0x20, 0, 0, texture)
        + op8(0xF5, 1 << 20)
        + big(0x32, (3 << 12) | (3 << 1), 0, vertex_name)
        + struct.pack("<II", 0x05000000 | (2 << 8) | 4, 0)
        + op8(0xDF)
    )
    archive = {
        vertex_name: (
            bytes(0x40) + struct.pack("<II", 0x19, 3)
            + b"".join(
                _vertex_record(index, point)
                for index, point in enumerate(((0, 0, 0), (100, 0, 0), (0, 0, 100)))
            )
        ),
        display_list: bytes(0x48) + commands,
        texture: (
            bytes(0x40) + struct.pack("<IIII", 3, 2, 1, len(texture_data))
            + bytes(0x10) + texture_data
        ),
        palette: (
            bytes(0x40) + struct.pack("<IIII", 2, 32, 1, len(palette_data))
            + bytes(0x10) + palette_data
        ),
    }
    return scene, archive, texture, palette, palette_data


def _make_geometry_mode_fixture():
    scene = "Z2_GEOMETRY_MODE"
    prefix = f"scenes/nonmq/{scene}/"
    vertex_name = prefix + "Z2_GEOMETRY_MODEVtx_000000"
    display_list = prefix + "Z2_GEOMETRY_MODEDL_000000"
    vertices = ((0, 0, 0), (100, 0, 0), (0, 0, 100))

    def op8(opcode, word1=0):
        return struct.pack("<II", opcode << 24, word1)

    def geometry_mode(clear_mask, set_mask):
        return struct.pack(
            "<II",
            (0xD9 << 24) | (~clear_mask & 0x00FFFFFF),
            set_mask,
        )

    def tri1():
        return struct.pack("<II", 0x05000204, 0)

    from ship_scene_modder.core.crc64 import crc64

    digest = crc64(vertex_name)
    commands = (
        geometry_mode(0, 0x00020000)
        + struct.pack(
            "<IIII",
            (0x32 << 24) | (3 << 12) | (3 << 1),
            0,
            digest >> 32,
            digest & 0xFFFFFFFF,
        )
        + tri1()
        + op8(0xB6, 0x00020000)
        + tri1()
        + op8(0xDF)
    )
    archive = {
        vertex_name: (
            bytes(0x40) + struct.pack("<II", 0x19, len(vertices))
            + b"".join(
                _vertex_record(index, point)
                for index, point in enumerate(vertices)
            )
        ),
        display_list: bytes(0x48) + commands,
    }
    return scene, archive


def _make_uv_mode_fixture():
    scene, archive = _make_geometry_mode_fixture()
    display_list = next(name for name in archive if name.endswith("DL_000000"))
    data = archive[display_list]
    commands = data[0x48:]
    vertex_load = commands[8:24]

    def set_tile(cms, masks, shifts, cmt, maskt, shiftt):
        word1 = (cmt << 18) | (maskt << 14) | (shiftt << 10) | (cms << 8) | (masks << 4) | shifts
        return struct.pack("<II", 0xF5 << 24, word1)

    tile_size = struct.pack("<II", (0xF2 << 24) | (4 << 12) | 8, (31 * 4 + 4 << 12) | (15 * 4 + 8))
    texture = struct.pack("<II", 0xD7000002, 0x8000FFFF)
    tri1 = struct.pack("<II", 0x05000204, 0)
    archive[display_list] = data[:0x48] + (
        vertex_load
        + texture
        + set_tile(2, 5, 1, 1, 4, 0)
        + tile_size
        + tri1
        + set_tile(0, 5, 0, 0, 5, 0)
        + tri1
        + struct.pack("<II", 0xDF << 24, 0)
    )
    return scene, archive


def _blender_position(game_position):
    x, y, z = game_position
    return (x * 0.01, -z * 0.01, y * 0.01)


def _make_mesh(scene_data, vertex_specs, polygon_specs, name="Z2_TEST_room_00DL_000100"):
    vertices = [
        MeshVertex(_blender_position(position), orig_index)
        for orig_index, position in vertex_specs
    ]
    polygons = []
    for face_vertices, material_index, raw_uvs in polygon_specs:
        material = scene_data["materials"][material_index]
        width, height = material["w"], material["h"]
        uvs = tuple(
            (s / 32.0 / width, 1.0 - t / 32.0 / height)
            for s, t in raw_uvs
        )
        polygons.append(MeshPolygon(tuple(face_vertices), material_index, uvs))
    return MeshInput(
        name,
        vertices,
        polygons,
        tuple(f"Z2_TEST_mat{index:02d}_x" for index in range(len(scene_data["materials"]))),
        (
            (1.0, 0.0, 0.0, 0.0),
            (0.0, 1.0, 0.0, 0.0),
            (0.0, 0.0, 1.0, 0.0),
            (0.0, 0.0, 0.0, 1.0),
        ),
    )


def _original_mesh(scene_data):
    vertices = [
        (index, tuple(vertex[:3]))
        for index, vertex in enumerate(scene_data["vertices"])
    ]
    polygons = [
        (
            tuple(face[:3]),
            face[3],
            [tuple(scene_data["vertices"][index][3:5]) for index in face[:3]],
        )
        for face in scene_data["faces"]
    ]
    return _make_mesh(scene_data, vertices, polygons)


def _merge(archive, modifications):
    return {**archive, **modifications}


def _canonical_points(points):
    start = min(range(3), key=lambda index: points[index])
    return tuple(points[start:] + points[:start])


def _plane(a, b, c):
    u = tuple(b[i] - a[i] for i in range(3))
    v = tuple(c[i] - a[i] for i in range(3))
    cross = (
        u[1] * v[2] - u[2] * v[1],
        u[2] * v[0] - u[0] * v[2],
        u[0] * v[1] - u[1] * v[0],
    )
    length = math.sqrt(sum(value * value for value in cross))
    normal = tuple(value / length for value in cross)
    quantized = tuple(int(round(value * 32767)) for value in normal)
    distance = int(round(-sum(normal[i] * a[i] for i in range(3))))
    return quantized, distance


class ReferencePipelineTests(unittest.TestCase):
    def setUp(self):
        self.scene, self.archive = _make_display_list_fixture()
        self.parsed = parse_scene(self.archive, self.scene)

    def test_harness_parser_handles_da_and_provenance(self):
        self.assertEqual(len(self.parsed["faces"]), 5)
        self.assertEqual(
            self.parsed["face_vertex_matrix_refs"],
            [
                [0x0D0001C1] * 3,
                [0x0D0001C1, 0x0D000201, 0x0D0001C1],
                [0x0D0001C1, 0x0D000201, 0x0D000201],
                [0x0D000201] * 3,
                [0x0D000201] * 3,
            ],
        )
        self.assertEqual(self.parsed["diagnostics"]["problems"], {})
        self.assertEqual(self.parsed["diagnostics"]["unknown_ops"], {})
        root = next(name for name in self.archive if name.endswith("DL_000100"))
        first_triangle = self.parsed["face_src"][0]
        da_offset = self.archive[root].index(struct.pack("<II", 0xDA000000, 0x0D0001C1))
        self.assertEqual(first_triangle, [root, da_offset + 64, 0])
        self.assertEqual(len(self.parsed["face_src"]), len(self.parsed["faces"]))
        self.assertIn(root, self.parsed["root_final"])

    def test_o2r_archive_api_and_mod_output(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            base_path = Path(temporary_directory) / "mm.o2r"
            mod_path = Path(temporary_directory) / "mod.o2r"
            with ZipFile(base_path, "w", ZIP_STORED) as archive_file:
                for name, data in self.archive.items():
                    archive_file.writestr(name, data)
            with open_o2r(base_path) as archive:
                parsed = parse_scene(archive, self.scene)
                self.assertEqual(parsed["faces"], self.parsed["faces"])
                mesh = _original_mesh(parsed)
                changed_vertices = list(mesh.vertices)
                changed = changed_vertices[0]
                changed_vertices[0] = MeshVertex(
                    (changed.position[0] + 0.5, changed.position[1], changed.position[2]),
                    changed.orig_index,
                    changed.normal,
                )
                changed_mesh = MeshInput(
                    mesh.name, changed_vertices, mesh.polygons, mesh.materials, mesh.matrix_world
                )
                result = write_back_scene(
                    archive, parsed, [changed_mesh], dry_run=False, output_path=mod_path
                )
                self.assertTrue(result.written)
                self.assertEqual(result.stats["vertices_moved"], 1)
            with ZipFile(mod_path, "r") as mod_archive:
                self.assertEqual(set(mod_archive.namelist()), {self.parsed["vertex_files"][0][0]})

    def test_material_map_packs_channels_and_skips_unchanged(self):
        self.assertIsNone(pack_material_map())
        self.assertIsNone(pack_material_map(occlusion=numpy.ones((4, 4)), roughness=2.0, metal=-1.0))
        self.assertEqual(pack_material_map(1.0, 0.2, 1.0), (1, 1, bytes((255, 51, 255, 255))))
        # Rows run from the top down; smaller images are scaled up to the largest.
        width, height, data = pack_material_map(
            roughness=numpy.array([[0.0, 1.0, 1.0, 1.0], [1.0] * 4]), metal=numpy.array([[0.0, 1.0]])
        )
        self.assertEqual((width, height, len(data)), (4, 2, 32))
        self.assertEqual(list(data[1:16:4]), [0, 255, 255, 255])
        self.assertEqual(list(data[2:16:4]), [0, 64, 191, 255])
        self.assertEqual(data[2:16:4], data[18::4])

    def test_far_uvs_of_new_materials_move_by_whole_repeats(self):
        move = f3d_writer._repeating_uvs_in_range
        near = [(0, 0), (32767, 10), (5, -32767)]
        self.assertEqual(move(near, 32, 32), near)
        far = [(40000, 0), (41000, 32), (40500, 64)]
        moved = move(far, 32, 32)
        self.assertTrue(all(abs(u) <= 32767 for u, _v in moved))
        self.assertEqual([(a[0] - b[0]) % 1024 for a, b in zip(far, moved)], [0, 0, 0])
        self.assertIsNone(move([(-40000, 0), (40000, 0), (0, 0)], 32, 32))

    def test_emission_map_is_srgb_and_skips_black(self):
        self.assertIsNone(pack_emission((0.0, 0.0, 0.0), 5.0))
        self.assertIsNone(pack_emission((1.0, 1.0, 1.0), 0.0))
        self.assertEqual(pack_emission((1.0, 0.5, 0.0), 1.0), (1, 1, bytes((255, 188, 0, 255))))
        # Brighter than white stays white; a grey strength image dims the colour where it's dark.
        width, height, data = pack_emission((1.0, 0.0, 0.0), numpy.array([[0.0, 4.0]]))
        self.assertEqual((width, height, data), (2, 1, bytes((0, 0, 0, 255, 255, 0, 0, 255))))

    def test_normal_map_strength(self):
        tilted = bytes((218, 128, 218, 7))
        self.assertEqual(scale_normals(tilted, 1.0), tilted)
        self.assertEqual(scale_normals(tilted, 0.0), bytes((128, 128, 255, 7)))
        stronger, weaker = scale_normals(tilted, 2.0), scale_normals(tilted, 0.5)
        self.assertGreater(stronger[0], tilted[0])
        self.assertLess(weaker[0], tilted[0])
        self.assertEqual(stronger[3], 7)

    def test_stage3_rgba32_resource_layout(self):
        pixels = bytes((0, 64, 128, 255, 255, 192, 32, 255))
        resource = encode_rgba32_resource(2, 1, pixels)
        self.assertEqual(resource[4:8], b"XETO")
        self.assertEqual(struct.unpack_from("<I", resource, 8)[0], 0)
        self.assertEqual(struct.unpack_from("<IIII", resource, 0x40), (1, 2, 1, len(pixels)))
        self.assertEqual(resource[0x50:], pixels)

    def test_replacement_texture_is_raw_rgba32_scaled_to_the_original(self):
        original = (
            texture_resource_header(0)
            + struct.pack("<IIII", 3, 32, 16, 256)  # CI4 32x16
            + bytes(256)
        )
        pixels = bytes(range(256)) * (128 * 64 * 4 // 256)
        resource = encode_replacement_texture(original, 128, 64, pixels)
        self.assertEqual(resource[:8], original[:8])
        self.assertEqual(struct.unpack_from("<I", resource, 8)[0], 1)
        info = parse_texture_resource(resource)
        self.assertEqual((info["type"], info["width"], info["height"], info["flags"]), (1, 128, 64, 1))
        # 128 RGBA32 pixels per row against 32 CI4 pixels (16 bytes): 32x the bytes.
        self.assertEqual((info["h_byte_scale"], info["v_pixel_scale"]), (32.0, 4.0))
        self.assertEqual(info["data"], pixels)
        self.assertEqual(replacement_scales(2, 32, 32, 32, 32), (2.0, 1.0))
        with self.assertRaises(ValueError):
            encode_replacement_texture(original, 128, 64, pixels[:-4])

    def test_texture_alpha_detection_ignores_opaque_and_fully_transparent_images(self):
        opaque = bytes((10, 20, 30, 255, 40, 50, 60, 255))
        transparent = bytes((10, 20, 30, 0, 40, 50, 60, 255))
        fully_transparent = bytes((10, 20, 30, 0, 40, 50, 60, 0))
        partial = bytes((10, 20, 30, 128))

        self.assertFalse(has_meaningful_alpha(opaque))
        self.assertTrue(has_meaningful_alpha(transparent))
        self.assertFalse(has_meaningful_alpha(fully_transparent))
        self.assertTrue(has_meaningful_alpha(partial))
        with self.assertRaises(ValueError):
            has_meaningful_alpha(b"\x00\x00\x00")

    def test_ia4_decodes_packed_intensity_and_alpha_nibbles(self):
        rgba = decode_texture(7, 3, 1, bytes((0xD3, 0xE0)))
        self.assertEqual(
            rgba,
            bytes((
                216, 216, 216, 255,
                36, 36, 36, 255,
                252, 252, 252, 0,
            )),
        )
        with self.assertRaisesRegex(ValueError, "IA4 data too short"):
            decode_ia4(b"", 1, 1)

    def test_ci4_decodes_selected_palette_bank(self):
        palette = decode_palette(
            b"".join(
                struct.pack(">H", value)
                for value in ([(31 << 11) | 1] * 16 + [(31 << 1) | 1] * 16)
            )
        )
        rgba = decode_texture(3, 2, 1, bytes((0x10,)), palette, palette_index=1)
        self.assertEqual(
            rgba,
            bytes((0, 0, 255, 255, 0, 0, 255, 255)),
        )

    def test_parser_resolves_shared_texture_and_loads_tlut_for_ci4(self):
        scene, archive, texture, palette, palette_data = _make_shared_palette_fixture()
        parsed = parse_scene(archive, scene)
        material = parsed["materials"][parsed["faces"][0][3]]

        self.assertEqual(material["texture_path"], texture)
        self.assertEqual(material["palette_path"], palette)
        self.assertEqual(material["palette_index"], 1)
        self.assertEqual(
            parsed["root_final_palette_indices"],
            {next(name for name in archive if "DL_" in name): 1},
        )
        self.assertNotIn(
            "texture or palette outside this scene",
            parsed["diagnostics"]["problems"],
        )
        rgba = decode_texture(
            material["type"],
            material["w"],
            material["h"],
            archive[texture][0x50:],
            decode_palette(palette_data),
            palette_index=material["palette_index"],
        )
        self.assertEqual(rgba[:4], bytes((0, 0, 255, 255)))

    def test_uv_mapping_round_trips_scale_shift_and_tile_origin(self):
        from ship_scene_modder.core.uv_mapping import (
            IDENTITY_MODE, axis_addressing, is_plain_repeat, make_mode, raw_to_uv, uv_to_raw,
        )
        self.assertEqual(raw_to_uv(None, 32, 16, 512, 256), (0.5, 0.5))
        self.assertEqual(raw_to_uv(IDENTITY_MODE, 32, 16, 512, 256), (0.5, 0.5))
        tile = {"cms": 1, "cmt": 2, "masks": 5, "maskt": 4, "shifts": 1, "shiftt": 15,
                "uls": 8, "ult": 4, "lrs": 132, "lrt": 64}
        mode = make_mode((0x8000, 0xFFFF), tile)
        for s_value, t_value in ((0, 0), (1000, -320), (-4096, 2048), (31, 17)):
            u, v = raw_to_uv(mode, 32, 16, s_value * 4, t_value)
            self.assertEqual(uv_to_raw(mode, 32, 16, u, v), (s_value * 4, t_value))
        # s: 4096 * 0.5 / 32 = 64 texels, >> 1 = 32, minus uls 8/4 = 2 -> 30 texels of 32.
        u, _v = raw_to_uv(mode, 32, 16, 4096, 0)
        self.assertAlmostEqual(u, 30 / 32)
        # t: shift 15 doubles; 32/32 = 1 texel -> 2, minus ult 4/4 = 1 -> 1 texel of 16.
        _u, v = raw_to_uv(mode, 32, 16, 0, 32)
        self.assertAlmostEqual(v, 1.0 - 1 / 16)
        self.assertEqual(axis_addressing(mode, 0, 32), (None, 32, True))
        self.assertEqual(axis_addressing(mode, 1, 16), (16, 16, False))
        self.assertFalse(is_plain_repeat(mode, 32, 16))
        plain = make_mode((0xFFFF, 0xFFFF), dict(tile, cms=0, cmt=0, masks=5, maskt=4))
        self.assertTrue(is_plain_repeat(plain, 32, 16))
        no_mask = make_mode((0xFFFF, 0xFFFF), dict(tile, cms=0, masks=0))
        self.assertEqual(no_mask["wrap"][0], 2)

    def test_parser_records_per_face_uv_modes(self):
        scene, archive = _make_uv_mode_fixture()
        parsed = parse_scene(archive, scene)

        self.assertEqual(len(parsed["faces"]), 2)
        self.assertEqual(parsed["faces"][0][3], parsed["faces"][1][3])
        first, second = (parsed["uv_modes"][index] for index in parsed["face_uv_modes"])
        self.assertEqual(first["scale"], (0x8000, 0xFFFF))
        self.assertEqual(first["wrap"], (2, 1))
        self.assertEqual(first["shift"], (1, 0))
        self.assertEqual(first["origin"], (4, 8))
        self.assertEqual(first["tile_size"], (32, 16))
        self.assertEqual(second["wrap"], (0, 0))
        self.assertEqual(second["texgen"], 0)
        self.assertNotEqual(parsed["face_uv_modes"][0], parsed["face_uv_modes"][1])

    def test_parser_tracks_lighting_mode_per_triangle(self):
        scene, archive = _make_geometry_mode_fixture()
        parsed = parse_scene(archive, scene)

        self.assertEqual(len(parsed["faces"]), 2)
        lit, pre_lit = (
            parsed["materials"][face[3]]
            for face in parsed["faces"]
        )
        self.assertFalse(lit["uses_vertex_colors"])
        self.assertTrue(pre_lit["uses_vertex_colors"])
        self.assertNotEqual(parsed["faces"][0][3], parsed["faces"][1][3])

    def test_parser_parses_multiple_selected_root_display_lists(self):
        scene, archive = _make_display_list_fixture()
        prefix = f"scenes/nonmq/{scene}/"
        root = next(name for name in archive if name.endswith("DL_000100"))
        secondary = prefix + "Z2_TEST_room_00DL_000300"
        archive[secondary] = archive[
            next(name for name in archive if name.endswith("DL_000200"))
        ]

        parsed = parse_scene(
            archive, scene, display_lists=(root, secondary)
        )

        self.assertEqual(len(parsed["faces"]), 6)

    def test_skeleton_parser_reads_limb_hierarchy_and_bind_offsets(self):
        skeleton = parse_object_skeleton(_skeleton_fixture(), "TEST_SKELETON")
        self.assertIsNotNone(skeleton)
        self.assertEqual(skeleton.limb_type, 2)
        self.assertEqual(skeleton.parents, (None, 0))
        self.assertEqual(skeleton.draw_order, (0, 1))
        self.assertEqual(skeleton.display_list_count, 1)
        self.assertEqual(skeleton.limbs[1].translation, (0, 20, 0))
        self.assertEqual(
            skeleton.limbs[1].display_lists,
            (
                "objects/TEST_SKELETON/childDL",
                "objects/TEST_SKELETON/childDL2",
            ),
        )

    def test_helper_bones_merge_into_the_game_bone_above(self):
        from types import SimpleNamespace

        from ship_scene_modder.core.bone_helpers import game_parent_indices, helper_bone_map

        def bone(name, parent=None):
            return SimpleNamespace(name=name, parent=parent)

        master = bone("master")
        root = bone("root", master)
        head = bone("head", root)
        pivot = bone("pivot", head)
        hat = bone("hat", pivot)
        target = bone("ik_target")
        bones = [master, root, head, pivot, hat, target]
        names = ["root", "head", "hat"]
        self.assertEqual(
            helper_bone_map(bones, names), {"master": 0, "pivot": 1, "ik_target": 0}
        )
        by_name = {b.name: b for b in bones}
        self.assertEqual(game_parent_indices(by_name, names), [None, 0, 1])

    def test_euler_solutions_rebuild_the_rotation(self):
        from ship_scene_modder.core.animation_writer import matrix_euler
        from ship_scene_modder.core.tpose_retarget import euler_matrix

        cases = [(0.3, -1.2, 2.5), (-2.9, 0.4, -0.1), (1.0, math.pi / 2, 0.7), (0.2, -math.pi / 2, -1.4)]
        for order in ("XYZ", "ZYX"):
            for angles in cases:
                matrix = euler_matrix(*angles, order)
                for previous in (None, angles):
                    rebuilt = euler_matrix(*matrix_euler(matrix, order, previous), order)
                    for row, expected in zip(rebuilt, matrix):
                        for value, want in zip(row, expected):
                            self.assertAlmostEqual(value, want, places=9)
                # With the original as a hint, the original angles come back.
                got = matrix_euler(matrix, order, angles)
                for value, want in zip(got, angles):
                    self.assertAlmostEqual(math.remainder(value - want, math.tau), 0.0, places=9)

    def test_animations_pack_and_parse_back(self):
        from ship_scene_modder.core.animation_writer import (
            pack_normal_animation,
            pack_player_animation,
        )

        header = bytearray(0x40)
        header[4:8] = b"MNAO"
        frames = [
            ((10, 20 + f, 30), ((0, 100 * f, -5), (7, 7, 7)))
            for f in range(4)
        ]
        normal = pack_normal_animation(bytes(header), frames, 2)
        archive = {"objects/x/gAnim": normal}
        self.assertEqual(parse_animation(archive, "objects/x/gAnim", 2).frames, tuple(frames))

        # Player animation: header names a MAPO resource; face values follow the frames.
        data_path = "misc/link_animetion/gAnim_Data"
        player_header = bytes(header) + struct.pack("<Ih", 1, 2)
        player_header += struct.pack("<I", len("__OTR__" + data_path)) + ("__OTR__" + data_path).encode()
        data_header = bytearray(0x40)
        data_header[4:8] = b"MAPO"
        old = []
        for face in (11, 22):
            old += [0] * 9 + [face]
        data = bytes(data_header) + struct.pack("<I", len(old)) + struct.pack(f"<{len(old)}h", *old)
        new_header, new_data = pack_player_animation(player_header, data, frames, 2)
        archive = {"objects/gameplay_keep/gAnim": new_header, data_path: new_data}
        self.assertEqual(
            parse_animation(archive, "objects/gameplay_keep/gAnim", 2).frames, tuple(frames)
        )
        values = struct.unpack_from("<40h", new_data, 0x44)
        self.assertEqual([values[i * 10 + 9] for i in range(4)], [11, 11, 22, 22])

    def test_limb_translation_can_be_rewritten(self):
        from ship_scene_modder.core.skeleton_parser import limb_with_translation

        archive = _skeleton_fixture()
        skeleton = parse_object_skeleton(archive, "TEST_SKELETON")
        child = skeleton.limbs[1]
        patched = dict(archive)
        patched[child.resource_path] = limb_with_translation(
            archive[child.resource_path], child, (-5, 120, 7)
        )
        reparsed = parse_object_skeleton(patched, "TEST_SKELETON")
        self.assertEqual(reparsed.limbs[1].translation, (-5, 120, 7))
        self.assertEqual(reparsed.limbs[1].display_lists, child.display_lists)
        self.assertEqual(reparsed.parents, skeleton.parents)
        self.assertEqual(len(patched[child.resource_path]), len(archive[child.resource_path]))
        with self.assertRaises(ValueError):
            limb_with_translation(archive[child.resource_path], child, (0, 40000, 0))

    def test_skeleton_parser_accepts_standard_limbs(self):
        skeleton = parse_object_skeleton(
            _skeleton_fixture(limb_type=1), "TEST_SKELETON"
        )
        self.assertIsNotNone(skeleton)
        self.assertEqual(skeleton.limb_type, 1)
        self.assertTrue(all(limb.limb_type == 1 for limb in skeleton.limbs))

    def test_player_animation_parser_reads_linked_frame_vectors(self):
        animation_path = "objects/TEST_SKELETON/idle"
        data_path = "misc/link_animetion/idle_Data"
        frame_values = tuple(range(20))
        archive = {
            animation_path: _resource_file(
                b"MNAO",
                struct.pack("<Ih", 1, 2)
                + _write_resource_string(f"__OTR__{data_path}"),
            ),
            data_path: _resource_file(
                b"MAPO",
                struct.pack("<I20h", len(frame_values), *frame_values),
            ),
        }

        frame = parse_player_animation_frame(
            archive, animation_path, limb_count=2, frame_index=1
        )

        self.assertEqual(frame.root_translation, (10, 11, 12))
        self.assertEqual(frame.rotations, ((13, 14, 15), (16, 17, 18)))
        self.assertEqual(frame.frame_count, 2)
        self.assertEqual(frame.data_path, data_path)

    def test_player_skeleton_uses_shared_idle_animation(self):
        animation_path = "objects/gameplay_keep/gPlayerAnim_Link_m_wait"
        data_path = "misc/link_animetion/test_idle_Data"
        # Root position, 21 rotations, then the face.
        frame_values = (10, 20, 30, 0, 0, 0, 16384, 0, 0, 0) + (0,) * 57
        archive = {
            animation_path: _resource_file(
                b"MNAO",
                struct.pack("<Ih", 1, 1)
                + _write_resource_string(f"__OTR__{data_path}"),
            ),
            data_path: _resource_file(
                b"MAPO",
                struct.pack("<I67h", len(frame_values), *frame_values),
            ),
        }
        skeleton = Skeleton(
            resource_path="objects/object_link_child/test_skeleton",
            skeleton_type=1,
            limb_type=2,
            limbs=(
                SkeletonLimb("root", 2, (0, 0, 0), 1, 0xFF, ()),
                SkeletonLimb("arm", 2, (0, 10, 0), 0xFF, 0xFF, ()),
            ) + (SkeletonLimb("other", 2, (0, 0, 0), 0xFF, 0xFF, ()),) * 19,
            parents=(None,) + (0,) * 20,
        )

        for form in ("child", "nuts", "boy", "goron", "zora"):
            rest_pose = parse_skeleton_rest_pose(
                archive, skeleton, f"objects/object_link_{form}/"
            )

            self.assertEqual(rest_pose[0], (10.0, 20.0, 30.0))
            self.assertEqual(rest_pose[1], (0.0, 0.0, 0.0))
            self.assertAlmostEqual(rest_pose[2][0], math.pi / 2)

    def test_segment_textures_come_from_the_table_when_names_do_not_tell(self):
        folder = "objects/object_ah/object_ah_Tex_00"
        names = [folder + suffix for suffix in ("0000", "8570", "7570", "6D70", "7D70")]
        self.assertEqual(
            segment_texture_candidates(names, 0x08),
            [folder + suffix for suffix in ("6D70", "7570", "7D70", "8570")],
        )
        # An expression is only a preview, so it never counts as an edit.
        open_eyes = {"texture_path": "a", "segment": 8}
        self.assertEqual(material_key(open_eyes, None), material_key({"segment": 8}, None))

    def test_tpose_retargets_limbs_using_parent_links(self):
        limbs = [
            Limb("Root", -1, (0, 0, 0)),
            Limb("UpperRoot", 0, (0, 10, 0)),
            Limb("LeftShoulder", 1, (0, 0, 5)),
            Limb("LeftForearm", 2, (5, 0, 0)),
            Limb("RightShoulder", 1, (0, 0, -5)),
            Limb("RightForearm", 4, (5, 0, 0)),
            Limb("LeftThigh", 0, (0, 0, 2)),
            Limb("LeftShin", 6, (5, 0, 0)),
        ]

        order, scores = choose_order(limbs)
        rotations, positions, info = tpose(limbs, order)

        self.assertEqual(order, "XYZ")
        self.assertIn("XYZ", scores)
        self.assertIn(2, info["retargeted"])
        self.assertIn(6, info["retargeted"])
        self.assertAlmostEqual(positions[7][1] - positions[6][1], -5.0)
        self.assertAlmostEqual(positions[3][1] - positions[2][1], 0.0)
        self.assertEqual(len(rotations), len(limbs))

    def _assert_forward_kinematics(self, limbs, rotations, positions):
        for index, limb in enumerate(limbs):
            if limb.parent < 0:
                continue
            expected = mv(rotations[limb.parent], limb.trans)
            for axis in range(3):
                self.assertAlmostEqual(
                    positions[index][axis],
                    positions[limb.parent][axis] + expected[axis],
                    places=7,
                )

    def test_tpose_aligns_arm_chains_and_squares_feet(self):
        limbs = [
            Limb("Root", -1, (0, 0, 0)),
            Limb("Pelvis", 0, (0, 0, 0), euler=(0, -0.3, 0)),
            Limb("UpperRoot", 1, (0, 10, 0), euler=(0, 0.2, 0)),
            Limb("Neck", 2, (0, 5, 0), euler=(0, -0.4, 0)),
            Limb("Head", 3, (0, 4, 0), euler=(0.1, 0.8, 0.05)),
            Limb("LeftShoulder", 2, (0, 0, 5), euler=(0, 0.3, 0)),
            Limb("LeftForearm", 5, (5, 0, 0), euler=(0, -0.2, 0)),
            Limb("LeftHand", 6, (5, 0, 0)),
            Limb("RightShoulder", 2, (0, 0, -5), euler=(0, -0.3, 0)),
            Limb("RightForearm", 8, (5, 0, 0), euler=(0, 0.2, 0)),
            Limb("RightHand", 9, (5, 0, 0)),
            Limb("LeftFoot", 0, (0, -2, 1), euler=(0.2, 0.7, -0.1)),
            Limb("RightFoot", 0, (0, -2, -1), euler=(-0.2, -0.6, 0.1)),
        ]
        idle_rotations, _positions = pose(limbs)

        rotations, positions, info = tpose(limbs)

        self._assert_forward_kinematics(limbs, rotations, positions)
        self.assertIn(2, info["yaw_aligned"])
        self.assertIn(4, info["yaw_aligned"])
        # Feet are squared on their own axes, so differently tilted idle feet end up identical and level.
        for row in range(3):
            for column in range(3):
                self.assertAlmostEqual(rotations[11][row][column], rotations[12][row][column], places=7)
        for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
            world = mv(rotations[11], axis)
            self.assertAlmostEqual(max(abs(component) for component in world), 1.0, places=7)
        self.assertNotEqual(rotations[11], idle_rotations[11])

        for parent, child, side in (
            (5, 6, 1.0),
            (6, 7, 1.0),
            (8, 9, -1.0),
            (9, 10, -1.0),
        ):
            direction = [
                positions[child][axis] - positions[parent][axis]
                for axis in range(3)
            ]
            self.assertAlmostEqual(direction[0] / 5.0, side, places=7)
            self.assertAlmostEqual(direction[1], 0.0, places=7)
            self.assertAlmostEqual(direction[2], 0.0, places=7)

        # Shoulders are level and square: same height, same depth, mirrored across the midline.
        self.assertAlmostEqual(positions[5][1], positions[8][1], places=7)
        self.assertAlmostEqual(positions[5][2], positions[8][2], places=7)
        # The head ends up square to the body: every local axis maps onto a world axis.
        for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
            world = mv(rotations[4], axis)
            self.assertAlmostEqual(max(abs(component) for component in world), 1.0, places=7)

    def test_tpose_uses_lateral_anatomy_hints_and_moves_children_with_parents(self):
        limbs = [
            Limb("Root", -1, (0, 0, 0)),
            Limb("Pelvis", 0, (0, 0, 0), euler=(0, 0.4, 0)),
            Limb("RightThigh", 1, (0, 0, -2)),
            Limb("LeftThigh", 1, (0, 0, 2)),
            Limb("Torso", 1, (0, 10, 0), euler=(0, -0.2, 0)),
            Limb("RightShoulder", 4, (0, 0, -3)),
            Limb("LeftShoulder", 4, (0, 0, 3)),
            Limb("Neck", 4, (0, 5, 0), euler=(0, 0.3, 0)),
            Limb("Head", 7, (0, 3, 0), euler=(0, -0.6, 0)),
            Limb("RightForearm", 5, (2, 0, 0)),
            Limb("LeftForearm", 6, (2, 0, 0)),
            Limb("LeftFoot", 0, (0, -2, 1)),
            Limb("RightFoot", 0, (0, -2, -1)),
        ]
        foot_toe_hints = {11: (0, 0, 1), 12: (0, 0, 1)}
        axis_hints = lateral_axis_hints(limbs)
        self.assertEqual(axis_hints, {1: (3, 2), 4: (6, 5)})

        rotations, positions, info = tpose(
            limbs,
            foot_toe_hints=foot_toe_hints,
            body_axis_hints=axis_hints,
        )

        self._assert_forward_kinematics(limbs, rotations, positions)
        for left_child, right_child in axis_hints.values():
            axis = [
                positions[left_child][component] - positions[right_child][component]
                for component in range(3)
            ]
            self.assertGreater(axis[0], 0.0)
            self.assertAlmostEqual(axis[1], 0.0, places=7)
            self.assertAlmostEqual(axis[2], 0.0, places=7)
        # The whole body is first turned by the averaged thigh and shoulder axes (pelvis Ry(0.4),
        # torso Ry(0.4 - 0.2)); the pelvis then only needs the remaining 0.1 rad.
        self.assertAlmostEqual(abs(info["body_yaw_degrees"][1]), math.degrees(0.1), places=5)
        self.assertIn(8, info["body_yaw_degrees"])

    def test_tpose_facing_prefers_left_right_limbs_over_heel_heavy_feet(self):
        # Facing +Z (left limbs at +X), but the feet's vertex centroids sit behind the ankles.
        limbs = [
            Limb("Root", -1, (0, 0, 0)),
            Limb("Body", 0, (0, 10, 0)),
            Limb("LeftUpperArm", 1, (3, 0, 0)),
            Limb("RightUpperArm", 1, (-3, 0, 0)),
            Limb("LeftThigh", 0, (1, 0, 0)),
            Limb("LeftFoot", 4, (0, -5, 0)),
            Limb("RightThigh", 0, (-1, 0, 0)),
            Limb("RightFoot", 6, (0, -5, 0)),
        ]
        heel_heavy = {5: (0, -1, -2), 7: (0, -1, -2)}
        rotations, positions, info = tpose(limbs, foot_toe_hints=heel_heavy)
        self._assert_forward_kinematics(limbs, rotations, positions)
        self.assertAlmostEqual(info["yaw_degrees"], 0.0, places=5)
        self.assertGreater(positions[2][0], positions[3][0])
        # Feet keep facing forward instead of being turned round to the heels.
        for foot in (5, 7):
            forward = mv(rotations[foot], (0, 0, 1))
            self.assertGreater(forward[2], 0.99)

    def test_tpose_straightens_waist_and_untwists_legs(self):
        limbs = [
            Limb("Root", -1, (0, 0, 0)),
            Limb("Waist", 0, (0, 0, 0), euler=(0, 0.3, -1.5)),
            Limb("LowerRoot", 1, (10, 0, 0)),
            Limb("RightThigh", 2, (-8, 0, -3), euler=(0, 0.4, 0)),
            Limb("RightShin", 3, (5, 0, 0)),
            Limb("LeftThigh", 2, (-8, 0, 3), euler=(0, -0.2, 0.1)),
            Limb("LeftShin", 5, (5, 0, 0)),
        ]
        self.assertEqual(lateral_axis_hints(limbs), {1: (5, 3), 2: (5, 3)})

        rotations, positions, _info = tpose(limbs)

        self._assert_forward_kinematics(limbs, rotations, positions)
        self.assertAlmostEqual(positions[2][1], -10.0, places=7)
        self.assertAlmostEqual(positions[3][1], positions[5][1], places=7)
        self.assertAlmostEqual(positions[3][2], positions[5][2], places=7)
        for thigh, shin in ((3, 4), (5, 6)):
            self.assertAlmostEqual(positions[shin][1] - positions[thigh][1], -5.0, places=7)
            # No twist left: both thighs share one world frame.
            for row in range(3):
                for column in range(3):
                    self.assertAlmostEqual(
                        rotations[thigh][row][column], rotations[3][row][column], places=7
                    )

    def test_tpose_aligns_to_foot_toes_and_centers_body_yaw(self):
        limbs = [
            Limb("Root", -1, (0, 0, 0)),
            Limb("Pelvis", 0, (0, 10, 0), euler=(0, 0.4, 0)),
            Limb("Torso", 1, (0, 10, 0), euler=(0, -0.3, 0)),
            Limb("Neck", 2, (0, 5, 0), euler=(0, 0.2, 0)),
            Limb("Head", 3, (0, 4, 0), euler=(0, -0.5, 0)),
            Limb("LeftFoot", 0, (0, -2, 1)),
            Limb("RightFoot", 0, (0, -2, -1)),
        ]

        rotations, _positions, info = tpose(
            limbs,
            foot_toe_hints={5: (1, 0, 0), 6: (1, 0, 0)},
        )

        self.assertAlmostEqual(info["yaw_degrees"], -90.0, places=7)
        self.assertEqual(set(info["feet_yaw_aligned"]), {5, 6})
        for index in (5, 6):
            toe = mv(rotations[index], (1, 0, 0))
            self.assertAlmostEqual(toe[0], 0.0, places=7)
            self.assertGreater(toe[2], 0.0)
            self.assertAlmostEqual(toe[1], 0.0, places=7)

    def test_asset_catalog_finds_scenes_rooms_meshes_and_objects(self):
        object_prefix = "objects/TEST_OBJECT/"
        object_entries = {
            object_prefix + "TEST_OBJECTVtx_000000": next(
                data for name, data in self.archive.items() if "Vtx_" in name
            ),
            object_prefix + "TEST_OBJECT_DL_000000": next(
                data for name, data in self.archive.items() if "DL_000100" in name
            ),
        }
        with tempfile.TemporaryDirectory() as temporary_directory:
            archive_path = Path(temporary_directory) / "assets.o2r"
            with ZipFile(archive_path, "w", ZIP_STORED) as archive_file:
                for name, data in {**self.archive, **object_entries}.items():
                    archive_file.writestr(name, data)
            records = scan_archive_assets(archive_path)

        scene_record = next(
            record for record in records
            if record["kind"] == "scene" and record["group"] == self.scene
        )
        room_record = next(
            record for record in records
            if record["kind"] == "room" and record["group"] == self.scene
        )
        mesh_record = next(
            record for record in records
            if record["kind"] == "mesh" and record["group"] == self.scene
        )
        object_record = next(
            record for record in records
            if record["kind"] == "object" and record["group"] == "TEST_OBJECT"
        )
        root_name = next(name for name in self.archive if name.endswith("DL_000100"))
        self.assertEqual(scene_record["display_lists"], [root_name])
        self.assertEqual(room_record["display_lists"], [root_name])
        self.assertEqual(mesh_record["display_lists"], [root_name])
        self.assertEqual(object_record["scope"], "objects")

    def test_asset_catalog_lists_each_skeleton_as_a_character(self):
        skeleton_entries = _skeleton_fixture()
        object_prefix = "objects/TEST_SKELETON/"
        vertex_data = next(
            data for name, data in self.archive.items() if "Vtx_" in name
        )
        display_list = next(
            data for name, data in self.archive.items() if "DL_000100" in name
        )
        entries = {
            **skeleton_entries,
            object_prefix + "TEST_SKELETONVtx_000000": vertex_data,
            # Tagged like a real archive, with no "DL_" in the name.
            object_prefix + "childDL": display_list[:4] + b"TLDO" + display_list[8:],
            object_prefix + "otherSkel": next(
                data for name, data in skeleton_entries.items() if name.endswith("skeleton")
            ),
        }
        with tempfile.TemporaryDirectory() as temporary_directory:
            archive_path = Path(temporary_directory) / "assets.o2r"
            with ZipFile(archive_path, "w", ZIP_STORED) as archive_file:
                for name, data in entries.items():
                    archive_file.writestr(name, data)
            records = scan_archive_assets(archive_path)

        characters = [record for record in records if record["kind"] == "character"]
        self.assertEqual(
            sorted(record["target_label"] for record in characters),
            [object_prefix + "otherSkel", object_prefix + "skeleton"],
        )
        self.assertTrue(all("/ " in record["label"] for record in characters))
        # A rigged object is offered as a character only, never as a static object;
        # its meshes can still be imported one by one.
        self.assertFalse(any(record["kind"] == "object" for record in records))
        meshes = [record for record in records if record["kind"] == "mesh"]
        self.assertEqual([record["display_lists"] for record in meshes], [[object_prefix + "childDL"]])

    def test_character_parts_attach_to_bones_by_name_and_matrix(self):
        limb_paths = [
            f"objects/obj/gHero{part}Limb"
            for part in ("Root", "Torso", "LeftHand", "RightHand", "Sheath", "Left")
        ]
        prefix, parts = limb_part_names(limb_paths)
        self.assertEqual(prefix, "gHero")
        self.assertEqual(parts[2], "LeftHand")
        self.assertEqual(
            bone_from_name("objects/obj/gHeroLeftHandHoldingSwordDL", limb_paths), 2
        )
        self.assertEqual(
            bone_from_name("objects/obj/gHeroRightHandHoldingShieldDL", limb_paths), 3
        )
        self.assertEqual(bone_from_name("objects/obj/gHeroSwordScabbardDL", limb_paths), 4)
        self.assertEqual(bone_from_name("objects/obj/gHeroMirrorShieldDL", limb_paths), 4)
        self.assertIsNone(bone_from_name("objects/obj/obj_DL_001234", limb_paths))

        # Slot 1 of the 0x0D matrix table is the second drawn limb.
        refs = [[0x0D000041, 0x0D000041, 0x0D000001], [None, None, None]]
        self.assertEqual(bone_from_matrix_refs(refs, (0, 3, 4)), 3)
        self.assertIsNone(bone_from_matrix_refs([[None, None, None]], (0, 3)))

    def test_attachment_lists_skip_limb_and_called_display_lists(self):
        def display_list(*called):
            data = bytes(0x48)
            for name in called:
                hashed = crc64(name)
                data += struct.pack("<IIII", 0x31000000, 0, hashed >> 32, hashed & 0xFFFFFFFF)
            return data + struct.pack("<II", 0xDF000000, 0)

        prefix = "objects/obj/"
        lists = {
            prefix + "gHeroLeftHandDL": display_list(),
            prefix + "gHeroLeftHandHoldingSwordDL": display_list(prefix + "gHeroBladeDL"),
            prefix + "gHeroBladeDL": display_list(),
            prefix + "gVillainHatDL": display_list(),
        }
        limb_paths = [prefix + "gHeroRootLimb", prefix + "gHeroLeftHandLimb"]
        limb_lists = [prefix + "gHeroLeftHandDL"]
        single = attachment_display_lists(
            lists, lists.get, limb_paths, limb_lists, single_skeleton=True
        )
        self.assertEqual(
            single, [prefix + "gHeroLeftHandHoldingSwordDL", prefix + "gVillainHatDL"]
        )
        shared = attachment_display_lists(
            lists, lists.get, limb_paths, limb_lists, single_skeleton=False
        )
        self.assertEqual(shared, [prefix + "gHeroLeftHandHoldingSwordDL"])

    def _rebuild_root(self, edit, own_matrix=None):
        root = next(name for name in self.archive if name.endswith("DL_000100"))
        triangles = original_triangles(self.parsed, root, own_matrix)
        edited = edit(list(triangles))
        vertex_path = vertex_resource_path(root)
        result = rebuild_display_list(
            root, self.archive[root], self.parsed, edited, vertex_path, bytes(0x40), own_matrix
        )
        modified = {**self.archive, root: result.display_list, vertex_path: result.vertices}
        reparsed = parse_scene(modified, self.scene)
        return root, triangles, edited, result, reparsed

    def test_character_writer_round_trips_unedited_list(self):
        root, triangles, _edited, result, reparsed = self._rebuild_root(lambda tris: tris)
        self.assertEqual(len(display_list_sections(self.archive[root])), 2)
        self.assertTrue(triangles_equal(original_triangles(reparsed, root, None), triangles))
        # The called sub-list is untouched and still drawn.
        self.assertEqual(len(reparsed["faces"]), len(self.parsed["faces"]))
        self.assertEqual(result.display_list[1], 1)  # IsCustom
        self.assertEqual(reparsed["diagnostics"]["problems"], {})

    def test_character_writer_applies_moves_deletes_and_bone_changes(self):
        def edit(triangles):
            first = triangles[0]
            moved = Corner((5, 6, 7), first.corners[0].st, first.corners[0].rgba,
                           limb_matrix_ref(9))
            triangles[0] = Triangle((moved,) + first.corners[1:], first.material,
                                    first.source_offset)
            del triangles[-1]
            return triangles

        root, _triangles, edited, _result, reparsed = self._rebuild_root(edit)
        again = original_triangles(reparsed, root, None)
        self.assertEqual(len(again), len(edited))
        self.assertTrue(triangles_equal(again, edited))
        refs = [ref for face_refs in reparsed["face_vertex_matrix_refs"] for ref in face_refs]
        self.assertIn(limb_matrix_ref(9), refs)

    def test_character_writer_lists_blended_vertices(self):
        blend = (12, 64, (1, -2, 3))

        def edit(triangles):
            first = triangles[0]
            corner = first.corners[0]
            blended = Corner(corner.position, corner.st, corner.rgba, corner.matrix, blend)
            triangles[0] = Triangle((blended,) + first.corners[1:], first.material,
                                    first.source_offset)
            return triangles

        _root, _triangles, _edited, result, reparsed = self._rebuild_root(edit)
        self.assertEqual(len(result.blends), 1)
        index, slot, weight, position = result.blends[0]
        self.assertEqual((slot, weight, position), blend)
        # The listed record is the blended corner's own vertex.
        record = VERTEX_RECORD.unpack_from(result.vertices, VERTEX_DATA_OFFSET + index * VERTEX_RECORD.size)
        self.assertEqual(tuple(record[:3]), _triangles[0].corners[0].position)
        self.assertEqual(reparsed["diagnostics"]["problems"], {})

        data = blend_data({"objects/obj/shipVtx_1": result.blends})
        self.assertEqual(data[:4], b"XBL1")
        count, length = struct.unpack_from("<II", data, 4)
        self.assertEqual(count, 1)
        offset = 12 + length
        (entries,) = struct.unpack_from("<I", data, offset)
        self.assertEqual(entries, 1)
        self.assertEqual(
            struct.unpack_from("<HHBx3h", data, offset + 4), (index, 12, 64, 1, -2, 3)
        )

    def test_skin_mesh_vertices_and_weights(self):
        from ship_scene_modder.core.skeleton_parser import SkinData, SkinModification
        from ship_scene_modder.core.skin import skin_vertex_records, skin_vertex_weights

        skin = SkinData(3, (
            SkinModification(0, ((0, 32, 64, -1, 2, 127, 255),), ((4, (10, 20, 30), 100),)),
            SkinModification(1, ((1, 0, 0, 0, 0, 0, 200), (2, 5, 6, 0, 0, 0, 255)),
                             ((4, (1, 2, 3), 60), (7, (4, 5, 6), 40))),
        ), "objects/obj/obj_DL_0")
        records = skin_vertex_records(skin)
        self.assertEqual(records[0], (0, 0, 0, 0, 32, 64, 0xFF, 2, 127, 255))
        self.assertEqual(records[2][4:6], (5, 6))
        weights = skin_vertex_weights(skin)
        self.assertEqual(weights[0], ((4, (10, 20, 30), 1.0),))
        self.assertEqual(weights[1], weights[2])
        self.assertEqual(weights[1], ((4, (1, 2, 3), 0.6), (7, (4, 5, 6), 0.4)))

        # A skin display list loads those records from segment 8.
        header = bytearray(0x40)
        header[4:8] = b"TLDO"
        commands = struct.pack(
            "<IIIIII",
            (0x01 << 24) | (3 << 12) | (3 << 1), 0x08000001,
            (0x05 << 24) | (0 << 16) | (2 << 8) | 4, 0,
            0xDF000000, 0,
        )
        archive = {"objects/obj/obj_DL_0": bytes(header) + bytes(8) + commands}
        parsed = parse_scene(
            archive, "obj", resource_folder="objects", display_lists=["objects/obj/obj_DL_0"],
            segment_vertices={8: ("skin", records)},
        )
        self.assertEqual(parsed["diagnostics"]["problems"], {})
        self.assertEqual(parsed["vertex_files"], [["skin", 0, 3]])
        self.assertEqual(parsed["faces"][0][:3], [0, 1, 2])

    def test_skin_percent_weights_and_limb_rewrite(self):
        from ship_scene_modder.core.skeleton_parser import SkinModification
        from ship_scene_modder.core.skin import percent_weights, skin_limb_resource

        self.assertEqual(percent_weights([(1, 1.0), (2, 1.0), (3, 1.0)]), [(1, 34), (2, 33), (3, 33)])
        self.assertEqual(percent_weights([(4, 0.995), (5, 0.005)]), [(4, 100)])
        self.assertEqual(percent_weights([]), [])

        def string(text):
            return struct.pack("<i", len(text)) + text.encode()

        def limb(modifications_bytes, count):
            header = bytearray(0x40)
            header[4:8] = b"BLSO"
            return (bytes(header) + bytes((3, 4)) + string("") + struct.pack("<HI", 1, count)
                    + modifications_bytes + string("objects/o/o_DL_0") + b"TAIL")

        old = limb(struct.pack("<Hi", 0, 1) + struct.pack("<hhhbbbB", 0, 1, 2, 3, 4, 5, 6)
                   + struct.pack("<i", 1) + struct.pack("<BhhhB", 2, 7, 8, 9, 100), 1)
        new = skin_limb_resource(old, "objects/o/limb", 2, [
            SkinModification(1, ((0, 1, 2, 3, 4, 5, 6), (1, 0, 0, 0, 0, 127, 255)),
                             ((2, (1, 2, 3), 60), (3, (-4, 5, -6), 40))),
        ])
        self.assertEqual(new[1], 1)
        self.assertTrue(new.endswith(string("objects/o/o_DL_0") + b"TAIL"))
        expected = (struct.pack("<HI", 2, 1) + struct.pack("<Hi", 1, 2)
                    + struct.pack("<hhhbbbB", 0, 1, 2, 3, 4, 5, 6)
                    + struct.pack("<hhhbbbB", 1, 0, 0, 0, 0, 127, 255)
                    + struct.pack("<i", 2) + struct.pack("<BhhhB", 2, 1, 2, 3, 60)
                    + struct.pack("<BhhhB", 3, -4, 5, -6, 40))
        self.assertIn(expected, new)

    def test_player_masks_only_for_human_link(self):
        masks = player_masks("object_link_child")
        self.assertEqual(len(masks), 24)
        self.assertEqual(len({label for label, _path in masks}), 24)
        self.assertTrue(all(path.startswith("objects/") for _label, path in masks))
        self.assertEqual(player_masks("object_link_nuts"), ())
        self.assertEqual(folder_of("objects/gameplay_keep/gDekuMaskDL"), "objects/gameplay_keep/")

    def test_held_item_placement_matches_game_matrix_order(self):
        # Matrix_Translate then Matrix_RotateZYX(x, y, z): T * Rz * Ry * Rx, column vectors.
        matrix = placement_matrix((10.0, 20.0, 30.0), (0x4000, 0, 0), (1.0, 1.0, 2.0))
        def apply(point):
            return [round(sum(matrix[row][k] * value for k, value in enumerate(point + [1.0])), 6)
                    for row in range(3)]
        self.assertEqual(apply([0.0, 0.0, 1.0]), [10.0, 18.0, 30.0])  # +Z (x2) turns to -Y
        stick = placement_matrix((0.0, 0.0, 0.0), (-0x8000, 0, 0x4000), (1.0, 1.0, 1.0))
        tip = [round(sum(stick[row][k] * v for k, v in enumerate([0.0, 1.0, 0.0, 1.0])), 6)
               for row in range(3)]
        self.assertEqual(tip, [1.0, 0.0, 0.0])  # the stick's +Y length runs along the hand's +X
        self.assertEqual(len(held_items("object_link_child")), 11)
        self.assertEqual(held_items("object_link_goron"), ())

    def test_parser_follows_calls_into_shared_folders(self):
        def resource(tag, payload_offset, payload):
            header = bytearray(0x40)
            header[4:8] = tag
            return bytes(header) + bytes(payload_offset - 0x40) + payload

        vertex_path = "objects/keep/keep_Vtx_0"
        shared_list = "objects/keep/gSwordDL"
        own_list = "objects/obj/gHandDL"
        vertices = struct.pack("<II", 0x19, 3)[0:0] + b"".join(
            struct.pack("<hhhHhhBBBB", x, 0, 0, 0, 0, 0, 0, 0, 0, 255) for x in (0, 10, 20)
        )
        archive = {
            vertex_path: bytes(bytearray(0x40)[:4]) + b"RRAO" + bytes(0x38)
            + struct.pack("<II", 0x19, 3) + vertices,
            shared_list: resource(b"TLDO", 0x48, struct.pack(
                "<IIIIIIII",
                (0x32 << 24) | (3 << 12) | (3 << 1), 0, crc64(vertex_path) >> 32,
                crc64(vertex_path) & 0xFFFFFFFF,
                (0x05 << 24) | (0 << 16) | (2 << 8) | 4, 0, 0xDF000000, 0,
            )),
            own_list: resource(b"TLDO", 0x48, struct.pack(
                "<IIIIII",
                0x31000000, 0, crc64(shared_list) >> 32, crc64(shared_list) & 0xFFFFFFFF,
                0xDF000000, 0,
            )),
        }
        alone = parse_scene(archive, "obj", resource_folder="objects", display_lists=[own_list])
        self.assertEqual(alone["faces"], [])
        followed = parse_scene(
            archive, "obj", resource_folder="objects", display_lists=[own_list],
            follow_folders=("objects/keep/",),
        )
        self.assertEqual(followed["diagnostics"]["problems"], {})
        self.assertEqual(len(followed["faces"]), 1)
        self.assertEqual(followed["face_src"][0][0], shared_list)
        self.assertEqual(followed["vertex_files"], [[vertex_path, 0, 3]])

    def test_two_strongest_bones(self):
        self.assertEqual(two_strongest({}), (None, None, 0))
        self.assertEqual(two_strongest({3: 1.0}), (3, None, 0))
        self.assertEqual(two_strongest({3: 0.6, 5: 0.4}), (3, 5, 102))
        # A third bone is dropped; the second's share is of the two kept.
        self.assertEqual(two_strongest({3: 0.5, 5: 0.25, 7: 0.25}), (3, 5, 85))
        # Bones without a matrix slot can't be the second bone.
        self.assertEqual(two_strongest({3: 0.6, 5: 0.3, 7: 0.1}, usable=lambda b: b != 5), (3, 7, 36))
        # Tiny shares are ignored.
        self.assertEqual(two_strongest({3: 0.99, 5: 0.01}), (3, None, 0))

    def test_character_writer_folds_own_matrix_into_the_implicit_one(self):
        # The fixture's first matrix load is slot 7; as the list's own matrix it
        # is already loaded by the game, so the writer drops that reload.
        own = limb_matrix_ref(7)

        def edit(triangles):
            # Corners on the implicit (own) matrix after bone-weighted corners.
            plain = [
                Triangle(tuple(Corner(c.position, c.st, c.rgba, None) for c in t.corners),
                         t.material, t.source_offset)
                for t in triangles
            ]
            return triangles + plain

        root, _triangles, edited, result, reparsed = self._rebuild_root(edit, own)
        self.assertNotIn(struct.pack("<II", 0xDA380003, own), result.display_list)
        self.assertIn(struct.pack("<II", 0xDA380003, limb_matrix_ref(8)), result.display_list)
        self.assertTrue(triangles_equal(original_triangles(reparsed, root, own), edited))

    def test_character_writer_refuses_materials_the_list_does_not_draw(self):
        def edit(triangles):
            first = triangles[0]
            return [Triangle(first.corners, ("objects/x/otherTex",) + first.material[1:])]

        with self.assertRaisesRegex(ValueError, "not drawn by this part"):
            self._rebuild_root(edit)

    def test_character_writer_draws_new_materials_and_restores_state(self):
        root = next(name for name in self.archive if name.endswith("DL_000100"))
        texture_path = root.rsplit("/", 1)[0] + "/shipTex_TEST"
        width, height = virtual_texture_size(256, 128)
        self.assertEqual((width, height), (32, 16))
        image = bytes((10, 20, 30, 255)) * (256 * 128)
        archive = {**self.archive, texture_path: encode_new_texture(width, height, 256, 128, image)}
        triangles = original_triangles(self.parsed, root, None)
        key = new_material_key(texture_path, triangles[0].material[3])
        self.assertTrue(is_new_material(key))
        self.assertFalse(is_new_material(triangles[0].material))
        new = Triangle(triangles[0].corners, key)
        vertex_path = vertex_resource_path(root)
        result = rebuild_display_list(
            root, archive[root], self.parsed, triangles + [new], vertex_path, bytes(0x40), None,
            new_textures={texture_path: (width, height)},
        )
        modified = {**archive, root: result.display_list, vertex_path: result.vertices}
        reparsed = parse_scene(modified, self.scene)
        textures = [reparsed["materials"][face[3]]["texture_path"] for face in reparsed["faces"]]
        self.assertIn(texture_path, textures)
        self.assertEqual(len(reparsed["faces"]), len(self.parsed["faces"]) + 1)
        # Original faces keep their materials; the list's last texture is loaded again after.
        again = [t for t in original_triangles(reparsed, root, None) if not t.material[0] == texture_path]
        self.assertTrue(triangles_equal(again, triangles))
        body = result.display_list
        self.assertGreater(body.rfind(struct.pack("<I", crc64(self.parsed["materials"][0]["texture_path"]) >> 32)),
                           body.rfind(struct.pack("<I", crc64(texture_path) >> 32)))
        info = parse_texture_resource(archive[texture_path])
        self.assertEqual((info["h_byte_scale"], info["v_pixel_scale"]), (256 * 4 / (32 * 2), 128 / 16))

    def test_character_writer_cuts_out_and_shows_both_sides_of_hair_cards(self):
        root = next(name for name in self.archive if name.endswith("DL_000100"))
        texture_path = root.rsplit("/", 1)[0] + "/shipTex_CARD"
        triangles = original_triangles(self.parsed, root, None)
        card = Triangle(triangles[0].corners, new_material_key(texture_path, triangles[0].material[3]))

        def rebuilt(look):
            return rebuild_display_list(
                root, self.archive[root], self.parsed, triangles + [card], vertex_resource_path(root),
                bytes(0x40), None, new_textures={texture_path: (32, 32)},
                new_texture_looks={texture_path: look},
            ).display_list

        cut_on, cut_off = struct.pack("<II", 0xE2001300, 0x1000), struct.pack("<II", 0xE2001300, 0)
        cull_off, cull_on = struct.pack("<II", 0xD9FFFBFF, 0), struct.pack("<II", 0xD9FFFFFF, 0x400)
        blend_on = struct.pack("<II", 0xE2000E01, 0) + struct.pack("<II", 0xE2001A00, 0)
        blend_off = struct.pack("<II", 0xE2000E01, 0x10000) + struct.pack("<II", 0xE2001A00, 0x20)
        plain = rebuilt(MaterialLook())
        for command in (cut_on, cut_off, cull_off, cull_on, blend_on, blend_off):
            self.assertNotIn(command, plain)
        hard = rebuilt(MaterialLook(cutout=True, two_sided=True))
        # Turned on just before the card's triangles and back off right after them.
        self.assertLess(hard.index(cut_on + cull_off), hard.index(cut_off + cull_on))
        self.assertEqual(len(hard) - len(plain), 4 * 8)
        self.assertNotIn(blend_on, hard)
        soft = rebuilt(MaterialLook(cutout=True, two_sided=True, soft_edges=True))
        # The blended pass draws the card again after the cut-out pass, then puts the opaque mode back.
        self.assertLess(soft.index(cut_off + cull_on), soft.index(blend_on + cull_off))
        self.assertLess(soft.index(blend_on + cull_off), soft.index(blend_off + cull_on))
        self.assertGreater(len(soft) - len(hard), len(hard) - len(plain))

    def test_soft_alpha_is_told_from_hard_alpha(self):
        self.assertFalse(has_soft_alpha(bytes((9, 9, 9, 0, 9, 9, 9, 255))))
        self.assertTrue(has_soft_alpha(bytes((9, 9, 9, 0, 9, 9, 9, 128))))

    def test_normal_animation_decodes_static_and_animated_values(self):
        # Two limbs: indices point at a static value (< limit) or a per-frame run.
        values = [0, 100, 0, 0x4000, 10, 20, 30]  # static: 0..3; animated run starts at 4
        indices = [(0, 1, 2), (0, 3, 0), (4, 0, 0)]
        payload = (
            struct.pack("<I", 0) + struct.pack("<h", 3)
            + struct.pack("<I", len(values)) + struct.pack(f"<{len(values)}h", *values)
            + struct.pack("<I", len(indices)) + b"".join(struct.pack("<HHH", *t) for t in indices)
            + struct.pack("<H", 4)
        )
        header = bytearray(0x40)
        header[4:8] = b"MNAO"
        archive = {"objects/obj/gThingAnim": bytes(header) + payload}
        animation = parse_animation(archive, "objects/obj/gThingAnim", 2)
        self.assertEqual(len(animation.frames), 3)
        self.assertEqual(animation.frames[0][0], (0, 100, 0))
        self.assertEqual(animation.frames[2][1][0], (0, 0x4000, 0))
        self.assertEqual([frame[1][1][0] for frame in animation.frames], [10, 20, 30])
        with self.assertRaisesRegex(ValueError, "animates 2 limbs"):
            parse_animation(archive, "objects/obj/gThingAnim", 3)

        skeleton = Skeleton(
            "objects/obj/gThingSkel", 0, 1,
            (
                SkeletonLimb("objects/obj/gRootLimb", 1, (0, 0, 0), 1, 0xFF, ()),
                SkeletonLimb("objects/obj/gArmLimb", 1, (100, 0, 0), 0xFF, 0xFF, ()),
            ),
            (None, 0),
        )
        # Root turned 90 degrees about Y carries the child from +X to -Z.
        frame = ((0, 100, 0), ((0, 0x4000, 0), (0, 0, 0)))
        _rotations, positions = frame_pose(skeleton, frame, "ZYX")
        self.assertEqual([round(v, 6) for v in positions[0]], [0, 100, 0])
        self.assertEqual([round(v, 6) + 0.0 for v in positions[1]], [0.0, 100.0, -100.0])

    def test_parser_resolves_runtime_eye_and_mouth_segments(self):
        prefix = "objects/TEST_FACE/"
        vertex_name = prefix + "TEST_FACEVtx_000000"
        display_list = prefix + "gFaceHeadDL"

        def texture(width, height):
            data = bytearray(_texture_file(2, width, height))
            data[4:8] = b"XETO"
            return bytes(data)

        vertex_hash = crc64(vertex_name)
        commands = (
            struct.pack("<II", 0xFD100000, 0x08000001)
            + struct.pack("<IIII", 0x32000000 | (3 << 12) | (3 << 1), 0,
                          vertex_hash >> 32, vertex_hash & 0xFFFFFFFF)
            + struct.pack("<II", 0x05000000 | (0 << 16) | (2 << 8) | 4, 0)
            + struct.pack("<II", 0xDF000000, 0)
        )
        archive = {
            vertex_name: bytes(0x40) + struct.pack("<II", 0x19, 3) + b"".join(
                _vertex_record(i, point)
                for i, point in enumerate([(0, 0, 0), (10, 0, 0), (0, 10, 0)])
            ),
            prefix + "gFaceEyesClosedTex": texture(16, 8),
            prefix + "gFaceEyesOpenTex": texture(16, 8),
            prefix + "gFaceMouthClosedTex": texture(8, 8),
            display_list: bytes(0x48) + commands,
        }
        parsed = parse_scene(
            archive, "TEST_FACE", resource_folder="objects", display_lists=[display_list]
        )
        material = parsed["materials"][parsed["faces"][0][3]]
        self.assertEqual(material["segment"], 8)
        self.assertEqual(material["texture_path"], prefix + "gFaceEyesOpenTex")
        self.assertEqual((material["w"], material["h"]), (16, 8))

    def test_test2_untouched_and_patch_rebuild_scenarios(self):
        untouched = write_back_scene(
            self.archive, self.parsed, [_original_mesh(self.parsed)], dry_run=True
        )
        self.assertEqual(untouched.stats["triangles_deleted"], 0)
        self.assertEqual(untouched.stats["vertices_moved"], 0)
        self.assertEqual(untouched.stats["triangles_added"], 0)
        self.assertFalse(untouched.modifications)

        vertex_values = self.parsed["vertices"]
        positions = [tuple(vertex[:3]) for vertex in vertex_values]
        raw_uv = [tuple(vertex[3:5]) for vertex in vertex_values]
        specs = [(index, position) for index, position in enumerate(positions) if index != 5]
        specs = [
            (index, (position[0] + 50, position[1], position[2]) if index == 3 else position)
            for index, position in specs
        ]
        remap = {orig_index: index for index, (orig_index, _position) in enumerate(specs)}
        first_new = len(specs)
        specs.extend([(5, (50, 0, 50)), (0, (50, 30, 50))])
        polygons = [
            ([remap[0], remap[1], remap[2]], 0, [raw_uv[i] for i in (0, 1, 2)]),
            ([remap[2], remap[3], remap[4]], 0, [raw_uv[i] for i in (2, 3, 4)]),
            ([remap[6], remap[8], remap[7]], 1, [raw_uv[i] for i in (6, 8, 7)]),
            ([remap[0], remap[1], first_new], 1, [raw_uv[0], raw_uv[1], (25, 25)]),
            ([remap[1], first_new + 1, first_new], 1, [(999, 999), (40, 40), (25, 25)]),
            ([remap[0], remap[1], first_new + 1], 0, [raw_uv[0], raw_uv[1], (40, 40)]),
            ([remap[0], remap[1], remap[3], remap[2]], 1, [raw_uv[i] for i in (0, 1, 3, 2)]),
        ]
        edited_mesh = _make_mesh(self.parsed, specs, polygons)
        edited = write_back_scene(
            self.archive, self.parsed, [edited_mesh], dry_run=False, force=True
        )
        self.assertEqual(edited.stats["triangles_deleted"], 3)
        self.assertEqual(edited.stats["triangles_added"], 4)
        self.assertEqual(edited.stats["vertices_moved"], 1)
        self.assertEqual(edited.stats["vertices_added"], 3)
        self.assertGreaterEqual(edited.stats["texture_switches_copied"], 1)
        reparsed = parse_scene(_merge(self.archive, edited.modifications), self.scene)
        actual = Counter()
        for a, b, c, material_index in reparsed["faces"]:
            if a == b or b == c or a == c:
                continue
            points = [tuple(reparsed["vertices"][index][:3]) for index in (a, b, c)]
            actual[(_canonical_points(points), material_index)] += 1
        expected = Counter({
            (_canonical_points([positions[0], positions[1], positions[2]]), 0): 1,
            (_canonical_points([positions[2], (positions[3][0] + 50, positions[3][1], positions[3][2]), positions[4]]), 0): 1,
            (_canonical_points([positions[6], positions[8], positions[7]]), 1): 1,
            (_canonical_points([positions[0], positions[1], (50, 0, 50)]), 1): 1,
            (_canonical_points([positions[1], (50, 30, 50), (50, 0, 50)]), 1): 1,
            (_canonical_points([positions[0], positions[1], (50, 30, 50)]), 0): 1,
        })
        self.assertEqual(actual, expected)

        rebuilt = write_back_scene(
            self.archive, self.parsed, [edited_mesh], rebuild=True, dry_run=True
        )
        self.assertEqual(rebuilt.stats["triangles_deleted"], 5)
        self.assertGreaterEqual(rebuilt.stats["triangles_added"], 4)

    def test_scene_writer_draws_new_image_materials_and_restores_state(self):
        from dataclasses import replace as dc_replace
        from ship_scene_modder.core.character_writer import _texture_load_commands
        from ship_scene_modder.core.f3d_writer import _texture_restore
        from ship_scene_modder.core.tex_codec import encode_new_texture

        original = _original_mesh(self.parsed)
        new_slot = len(original.materials)
        texture_path = f"scenes/nonmq/{self.scene}/shipTex_0000000000000001"
        polygons = list(original.polygons)
        # Give the first original triangle the new image and add a brand-new triangle.
        polygons[0] = dc_replace(polygons[0], material_index=new_slot,
                                 loop_uvs=((0.0, 0.0), (1.0, 0.0), (0.0, 1.0)))
        vertices = list(original.vertices) + [
            MeshVertex((0.5, 0.0, 0.5), -1), MeshVertex((0.6, 0.0, 0.5), -1),
            MeshVertex((0.5, 0.0, 0.6), -1),
        ]
        first = len(original.vertices)
        polygons.append(MeshPolygon((first, first + 1, first + 2), new_slot,
                                    ((0.0, 0.0), (2.0, 0.0), (0.0, 2.0))))
        mesh = dc_replace(original, vertices=vertices, polygons=polygons,
                          materials=original.materials + ("MyImage",))
        result = write_back_scene(
            self.archive, self.parsed, [mesh], dry_run=False,
            new_materials={"MyImage": (texture_path, 32, 32)},
        )
        self.assertEqual(result.stats["new_material_triangles"], 2)
        self.assertEqual(result.stats["triangles_deleted"], 1)
        self.assertEqual(result.new_textures_used, {texture_path})

        changed_lists = [
            name for name in result.modifications
            if "DL_" in name and _texture_load_commands(texture_path, 32, 32) in result.modifications[name]
        ]
        self.assertEqual(len(changed_lists), 1)
        data = result.modifications[changed_lists[0]]
        restore, combiner, enable = _texture_restore(self.archive[changed_lists[0]])
        self.assertIsNotNone(restore)
        # The list ends by restoring its own texture (and combiner/G_TEXTURE when it sets them).
        tail = restore + (combiner or b"") + (enable or b"") + struct.pack("<II", 0xDF000000, 0)
        self.assertTrue(data.endswith(tail))

        resources = {texture_path: encode_new_texture(32, 32, 64, 64, bytes(64 * 64 * 4))}
        reparsed = parse_scene(
            _merge(_merge(self.archive, result.modifications), resources), self.scene
        )
        live = [face for face in reparsed["faces"] if len(set(face[:3])) == 3]
        self.assertEqual(len(live), len(self.parsed["faces"]) + 1)
        new_faces = [
            face for face in live
            if reparsed["materials"][face[3]]["texture"] == texture_path.rsplit("/", 1)[-1]
        ]
        self.assertEqual(len(new_faces), 2)

        # Moving an original face to another of the scene's own materials redraws it too.
        other = next(index for index in range(len(self.parsed["materials"]))
                     if index != original.polygons[0].material_index)
        polygons = list(original.polygons)
        polygons[0] = dc_replace(polygons[0], material_index=other)
        moved = write_back_scene(self.archive, self.parsed,
                                 [dc_replace(original, polygons=polygons)], dry_run=True)
        self.assertEqual(moved.stats["triangles_deleted"], 1)

    def _add_new_triangle(self, parsed, material_index, new_material=None, offset=(0.5, 0.5)):
        from dataclasses import replace as dc_replace

        original = _original_mesh(parsed)
        x, z = offset
        vertices = list(original.vertices) + [
            MeshVertex((x, 0.0, z), -1), MeshVertex((x + 0.1, 0.0, z), -1),
            MeshVertex((x, 0.0, z + 0.1), -1),
        ]
        first = len(original.vertices)
        materials = original.materials
        if new_material is not None:
            material_index = len(materials)
            materials = materials + (new_material,)
        polygons = list(original.polygons) + [
            MeshPolygon((first, first + 1, first + 2), material_index,
                        ((0.0, 0.0), (1.0, 0.0), (0.0, 1.0)))
        ]
        return dc_replace(original, vertices=vertices, polygons=polygons, materials=materials)

    def test_object_writer_handles_suffix_names_and_new_images(self):
        from ship_scene_modder.core.tex_codec import encode_new_texture

        scene, archive = _make_display_list_fixture(object_names=True)
        parsed = parse_scene(archive, scene, resource_folder="objects")
        self.assertEqual(parsed["resource_folder"], "objects")
        self.assertEqual(len(parsed["faces"]), len(self.parsed["faces"]))
        texture_path = f"objects/{scene}/shipTex_0000000000000001"
        root_material = parsed["faces"][0][3]

        unedited = write_back_scene(archive, parsed, [_original_mesh(parsed)], dry_run=True)
        self.assertEqual(unedited.modifications, {})

        for mesh, new_materials in (
            (self._add_new_triangle(parsed, root_material), None),
            (self._add_new_triangle(parsed, -1, "MyImage"),
             {"MyImage": (texture_path, 32, 32)}),
        ):
            result = write_back_scene(archive, parsed, [mesh], dry_run=False,
                                      new_materials=new_materials)
            self.assertFalse(result.blocked)
            self.assertTrue(result.modifications)
            self.assertTrue(all(name.startswith(f"objects/{scene}/")
                                for name in result.modifications))
            resources = (
                {texture_path: encode_new_texture(32, 32, 32, 32, bytes(32 * 32 * 4))}
                if new_materials else {}
            )
            reparsed = parse_scene(_merge(_merge(archive, result.modifications), resources),
                                   scene, resource_folder="objects")
            live = [face for face in reparsed["faces"] if len(set(face[:3])) == 3]
            self.assertEqual(len(live), len(parsed["faces"]) + 1)

    def test_room_export_never_places_triangles_in_another_room(self):
        prefix = f"scenes/nonmq/{self.scene}/"
        archive = dict(self.archive)
        root = prefix + "Z2_TEST_room_00DL_000100"
        other_room = prefix + "Z2_TEST_room_01DL_000300"
        texture1 = prefix + "Z2_TEST_room_00Tex_000010"
        texture2 = prefix + "Z2_TEST_room_00Tex_000020"
        # Room 1's list ends on texture 1, which room 0's lists draw with but never end on.
        from ship_scene_modder.core.crc64 import crc64
        sub = bytearray(archive[prefix + "Z2_TEST_room_00DL_000200"])
        old, new = crc64(texture2), crc64(texture1)
        sub = bytes(sub).replace(struct.pack("<II", old >> 32, old & 0xFFFFFFFF),
                                 struct.pack("<II", new >> 32, new & 0xFFFFFFFF))
        archive[other_room] = sub

        parsed = parse_scene(archive, self.scene, display_lists=(root,))
        self.assertTrue(parsed["partial"])
        texture1_material = next(
            index for index, material in enumerate(parsed["materials"])
            if material["texture"] == texture1.rsplit("/", 1)[-1]
        )
        mesh = self._add_new_triangle(parsed, texture1_material)
        result = write_back_scene(archive, parsed, [mesh], dry_run=False)
        self.assertNotIn(other_room, result.modifications)
        self.assertIn(root, result.modifications)

        # A full-scene parse may still use room 1's list.
        full = parse_scene(archive, self.scene)
        self.assertFalse(full["partial"])

    def test_identical_root_copies_are_imported_once_and_edited_together(self):
        from ship_scene_modder.core.tex_codec import encode_new_texture

        scene, archive = _make_display_list_fixture(object_names=True)
        prefix = f"objects/{scene}/"
        day, night = prefix + "gTestBuildingDL", prefix + "gTestBuildingNightDL"
        archive[night] = archive[day]
        merged = parse_scene(archive, scene, resource_folder="objects",
                             merge_identical_roots=True)
        both = parse_scene(archive, scene, resource_folder="objects")
        self.assertEqual(merged["twin_lists"], {day: [night]})
        # The copy's own triangles are no longer imported a second time.
        root_faces = sum(source[0] == day for source in merged["face_src"])
        self.assertEqual(len(both["faces"]), len(merged["faces"]) + root_faces)

        texture_path = prefix + "shipTex_0000000000000001"
        mesh = self._add_new_triangle(merged, -1, "MyImage")
        # Also give an original face the new image (it is removed from its old material).
        from dataclasses import replace as dc_replace
        polygons = list(mesh.polygons)
        polygons[0] = dc_replace(polygons[0], material_index=len(mesh.materials) - 1,
                                 loop_uvs=((0.0, 0.0), (1.0, 0.0), (0.0, 1.0)))
        mesh = dc_replace(mesh, polygons=polygons)
        result = write_back_scene(archive, merged, [mesh], dry_run=False,
                                  new_materials={"MyImage": (texture_path, 32, 32)})
        self.assertEqual(result.stats["identical_copies_updated"], 1)
        self.assertEqual(result.modifications[night], result.modifications[day])

        resources = {texture_path: encode_new_texture(32, 32, 32, 32, bytes(32 * 32 * 4))}
        after = parse_scene(_merge(_merge(archive, result.modifications), resources),
                            scene, resource_folder="objects")
        new_image = texture_path.rsplit("/", 1)[-1]
        counts = {
            root: sum(
                1 for face, source in zip(after["faces"], after["face_src"])
                if source[0] == root and len(set(face[:3])) == 3
                and after["materials"][face[3]]["texture"] == new_image
            )
            for root in (day, night)
        }
        self.assertEqual(counts[day], 2)
        self.assertEqual(counts[night], 2)

    def test_day_and_night_vertex_copies_keep_faces_in_their_own_lists(self):
        from dataclasses import replace as dc_replace
        from ship_scene_modder.core.crc64 import crc64
        from ship_scene_modder.core.tex_codec import encode_new_texture

        scene, archive = _make_display_list_fixture(object_names=True)
        prefix = f"objects/{scene}/"
        day, night = prefix + "gTestBuildingDL", prefix + "gTestBuildingNightDL"
        day_vertices = prefix + "object_testVtx_000000"
        night_vertices = prefix + "object_testVtx_001000"
        # Like West Clock Town: the night list draws its own vertex copy at the same places.
        archive[night_vertices] = archive[day_vertices]
        old, new = crc64(day_vertices), crc64(night_vertices)
        archive[night] = archive[day].replace(
            struct.pack("<II", old >> 32, old & 0xFFFFFFFF),
            struct.pack("<II", new >> 32, new & 0xFFFFFFFF),
        )
        parsed = parse_scene(archive, scene, resource_folder="objects",
                             merge_identical_roots=True)
        self.assertEqual(parsed["twin_lists"], {})
        original = _original_mesh(parsed)
        new_slot = len(original.materials)
        root_faces = {
            index for index, source in enumerate(parsed["face_src"])
            if source[0] in (day, night)
        }
        polygons = [
            dc_replace(polygon, material_index=new_slot,
                       loop_uvs=((0.0, 0.0), (1.0, 0.0), (0.0, 1.0)))
            if index in root_faces else polygon
            for index, polygon in enumerate(original.polygons)
        ]
        mesh = dc_replace(original, polygons=polygons,
                          materials=original.materials + ("MyImage",))
        texture_path = prefix + "shipTex_0000000000000001"
        result = write_back_scene(archive, parsed, [mesh], dry_run=False, force=True,
                                  new_materials={"MyImage": (texture_path, 32, 32)})
        resources = {texture_path: encode_new_texture(32, 32, 32, 32, bytes(32 * 32 * 4))}
        after = parse_scene(_merge(_merge(archive, result.modifications), resources),
                            scene, resource_folder="objects")
        new_image = texture_path.rsplit("/", 1)[-1]
        counts = {
            root: sum(
                1 for face, source in zip(after["faces"], after["face_src"])
                if source[0] == root and len(set(face[:3])) == 3
                and after["materials"][face[3]]["texture"] == new_image
            )
            for root in (day, night)
        }
        per_root = len(root_faces) // 2
        self.assertEqual(counts, {day: per_root, night: per_root})

    def test_test2_blocks_rebuild_that_would_leave_holes(self):
        values = self.parsed["vertices"]
        specs = [(0, tuple(values[index][:3])) for index in (6, 7, 8)]
        specs.append((0, (350, 20, 50)))
        polygons = [
            ([0, 1, 2], 1, [tuple(values[index][3:5]) for index in (6, 7, 8)]),
            ([0, 1, 3, 2], 1, [tuple(values[index][3:5]) for index in (6, 7, 8, 6)]),
            ([1, 2, 3, 0], 1, [tuple(values[index][3:5]) for index in (7, 8, 6, 7)]),
        ]
        mesh = _make_mesh(self.parsed, specs, polygons)
        result = write_back_scene(
            self.archive, self.parsed, [mesh], rebuild=True, dry_run=False
        )
        self.assertTrue(result.blocked)
        self.assertTrue(any("WOULD LEAVE HOLES" in line for line in result.lines))
        self.assertFalse(result.written)

    def test_test2_called_list_rebuild_and_texture_switch(self):
        values = self.parsed["vertices"]
        positions = [tuple(vertex[:3]) for vertex in values]
        uvs = [tuple(vertex[3:5]) for vertex in values]

        root_specs = [(index, positions[index]) for index in range(6)]
        root_polygons = [
            (
                tuple(face[:3]),
                face[3],
                [uvs[index] for index in face[:3]],
            )
            for face in self.parsed["faces"][:4]
        ]
        root_mesh = _make_mesh(self.parsed, root_specs, root_polygons)
        sub_specs = [
            (6, positions[6]), (7, positions[7]), (8, positions[8]), (7, (350, 20, 50))
        ]
        sub_polygons = [
            ([0, 1, 2], 1, [uvs[6], uvs[7], uvs[8]]),
            ([0, 1, 3], 1, [uvs[6], uvs[7], (30, 30)]),
            ([1, 2, 3], 1, [uvs[7], uvs[8], (30, 30)]),
            ([0, 2, 3], 0, [uvs[6], uvs[8], (30, 30)]),
        ]
        sub_mesh = _make_mesh(
            self.parsed, sub_specs, sub_polygons, name="Z2_TEST_room_00DL_000200.001"
        )
        called_list = write_back_scene(
            self.archive, self.parsed, [root_mesh, sub_mesh], dry_run=False, force=True
        )
        self.assertEqual(called_list.stats["triangles_deleted"], 0)
        self.assertEqual(called_list.stats["triangles_added"], 3)
        self.assertEqual(called_list.stats["vertices_added"], 1)
        reparsed = parse_scene(_merge(self.archive, called_list.modifications), self.scene)
        self.assertEqual(len([face for face in reparsed["faces"] if len(set(face[:3])) > 1]), 8)

        rebuild_specs = [
            (0, positions[6]), (0, positions[7]), (0, positions[8]), (0, (350, 20, 50))
        ]
        rebuild_polygons = [
            ([0, 1, 2], 1, [uvs[6], uvs[7], uvs[8]]),
            ([0, 1, 3], 1, [uvs[6], uvs[7], (30, 30)]),
        ]
        rebuilt = write_back_scene(
            self.archive,
            self.parsed,
            [_make_mesh(self.parsed, rebuild_specs, rebuild_polygons)],
            rebuild=True,
            dry_run=False,
        )
        self.assertEqual(rebuilt.stats["triangles_deleted"], 5)
        self.assertEqual(rebuilt.stats["triangles_added"], 2)
        self.assertEqual(rebuilt.stats["vertices_added"], 4)
        self.assertFalse(rebuilt.stats["holes"])

        switch_specs = [
            (0, positions[0]), (0, positions[1]), (0, positions[2]),
            (0, positions[6]), (0, positions[7]), (0, positions[8]),
        ]
        switch_polygons = [
            ([0, 1, 2], 0, [uvs[0], uvs[1], uvs[2]]),
            ([3, 4, 5], 1, [uvs[6], uvs[7], uvs[8]]),
            ([0, 2, 1], 0, [uvs[0], uvs[2], uvs[1]]),
        ]
        switched = write_back_scene(
            self.archive,
            self.parsed,
            [_make_mesh(self.parsed, switch_specs, switch_polygons)],
            rebuild=True,
            dry_run=False,
        )
        self.assertEqual(switched.stats["texture_switches_copied"], 2)
        self.assertEqual(switched.stats["triangles_added"], 3)
        reparsed = parse_scene(_merge(self.archive, switched.modifications), self.scene)
        live_faces = [
            face for face in reparsed["faces"]
            if len(set(face[:3])) > 1
        ]
        self.assertEqual(len(live_faces), 3)

    def test_test_col_roundtrip_and_collision_edits(self):
        original_vertices = [
            (0, 0, 0), (100, 0, 0), (100, 0, 100), (0, 0, 100),
            (0, 50, 0), (100, 50, 0), (100, 50, 100), (0, 50, 100),
        ]
        quads = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
        polygons = []
        for quad_index, quad in enumerate(quads):
            for triangle in ((quad[0], quad[1], quad[2]), (quad[0], quad[2], quad[3])):
                normal, distance = _plane(*(original_vertices[index] for index in triangle))
                index = len(polygons)
                a = triangle[0] | ((1 if index == 3 else 0) << 13)
                b = triangle[1] | ((4 if index == 5 else 0) << 13)
                polygons.append((quad_index % 2, a, b, triangle[2], *normal, distance))
        tail = (
            struct.pack("<I", 2) + struct.pack("<2I", 0x1234, 0x5678)
            + struct.pack("<2I", 0x9ABC, 0xDEF0) + struct.pack("<I", 1)
            + struct.pack("<HhI", 1, 2, 0) + struct.pack("<I", 0)
            + struct.pack("<I", 2)
            + struct.pack("<5hI", 1, 2, 3, 4, 5, 6)
            + struct.pack("<5hI", 7, 8, 9, 10, 11, 12)
            + b"TAIL"
        )
        binary = (
            b"HDR_" * 16 + struct.pack("<6h", 0, 0, 0, 100, 50, 100)
            + struct.pack("<I", len(original_vertices))
            + b"".join(struct.pack("<3h", *point) for point in original_vertices)
            + struct.pack("<I", len(polygons))
            + b"".join(struct.pack("<4H3hh", *polygon) for polygon in polygons)
            + tail
        )
        with self.assertRaisesRegex(ValueError, "water boxes"):
            parse_collision_header(binary[:-18])
        original = parse_collision_header(binary)
        triangles = [polygon.vertex_indices() for polygon in original.polygons]
        surface_types = [polygon.surface_type for polygon in original.polygons]
        flags = [
            polygon.flags()[0] | (polygon.flags()[1] << 3) | (polygon.flags()[2] << 6)
            for polygon in original.polygons
        ]
        round_trip, round_stats = build_collision_from_mesh_with_stats(
            original_vertices, triangles, surface_types, flags, original
        )
        self.assertEqual(round_stats["used_fallback"], 0)
        self.assertEqual(
            round_trip.surface_types, original.surface_types
        )
        self.assertEqual(round_trip.camera_data, original.camera_data)
        self.assertEqual(round_trip.camera_positions, original.camera_positions)
        self.assertEqual(round_trip.water_boxes, original.water_boxes)
        self.assertEqual(len(original.water_boxes), 2)
        self.assertEqual(original.tail_bytes, b"TAIL")
        self.assertEqual(round_trip.tail_bytes, original.tail_bytes)
        self.assertEqual(len(round_trip.vertices), 8)
        self.assertEqual(round_trip.bounds_min, (-50, -50, -50))
        self.assertEqual(round_trip.bounds_max, (150, 100, 150))

        edited_vertices = original_vertices + [(50, 25, 50), (150, 25, 50), (100, 25, 0), (100, 25, 100)]
        edited_triangles = triangles[1:] + [(8, 9, 10), (8, 9, 11), (8, 9, 10, 11), (8, 8, 9)]
        edited_types = surface_types[1:] + [None, 1, 0, 0]
        edited_flags = flags[1:] + [0, 0, 0, 0]
        edited, stats = build_collision_from_mesh_with_stats(
            edited_vertices, edited_triangles, edited_types, edited_flags, original
        )
        self.assertEqual(len(edited.polygons), len(polygons) - 1 + 2)
        self.assertEqual(stats["used_fallback"], 1)
        self.assertEqual(stats["nontri"], 1)
        self.assertEqual(stats["dropped_degenerate"], 1)
        self.assertEqual(edited.tail_bytes, original.tail_bytes)
        self.assertLessEqual(edited.bounds_min[0], 0)
        self.assertGreaterEqual(edited.bounds_max[0], 150)
        for polygon in edited.polygons:
            points = [edited.vertices[index].to_tuple() for index in polygon.vertex_indices()]
            normal, distance = _plane(*points)
            self.assertEqual((polygon.nx, polygon.ny, polygon.nz), normal)
            self.assertEqual(polygon.dist, distance)


class ActorTests(unittest.TestCase):
    def test_rooms_list_their_actors_and_patches_grow_plants(self):
        from ..core.actors import parse_room, single_things

        other = b"scenes/x/x_room_00Set_000570"
        room = bytes(0x40) + struct.pack("<I", 5)
        room += struct.pack("<iI", 0x18, 1) + struct.pack("<I", len(other)) + other
        room += struct.pack("<iI2H", 0x0B, 2, 7, 8)
        room += struct.pack("<ibbB", 0x0A, 0, 0, 1) + struct.pack("<bII", 0, 0, 0)
        room += struct.pack("<iI", 0x01, 1) + struct.pack("<H6hH", 0x10D, 100, 5, -200, 0, 90 << 7, 0, 0x0A00)
        room += struct.pack("<i", 0x14)
        actors, others = parse_room(room)
        self.assertEqual(others, [other.decode()])
        self.assertEqual((actors[0]["position"], actors[0]["turn"]), ((100, 5, -200), 90))
        plants = single_things(actors + actors, lambda x, y, z: 7.0)
        self.assertEqual(len(plants), 9)
        self.assertEqual(plants[0]["position"], (100.0, 7.0, -200.0))
        x, _y, z = plants[1]["position"]
        self.assertAlmostEqual(x, 100.0)
        self.assertAlmostEqual(z, -120.0)

    def test_moving_an_actor_changes_only_its_place(self):
        from ..core.actors import actor_key, animals, move_actors, parse_room, single_things

        entries = [(0x4F, 10, -9, 30, 0, 0x007F, 0, 0x5322), (0x201D, 1, 2, 3, 0, 0, 0, 5), (0x201D, 1, 2, 3, 0, 0, 0, 6)]
        room = bytes(0x40) + struct.pack("<IiI", 2, 0x01, 3)
        room += b"".join(struct.pack("<H6hH", *entry) for entry in entries) + struct.pack("<i", 0x14)
        actors = parse_room(room)[0]
        self.assertEqual([animals(actor) for actor in actors], ["Fish (5)", None, None])
        self.assertEqual(len(single_things(actors)), 2)
        self.assertTrue(all(thing["key"] for thing in single_things(actors)))
        moved, found = move_actors(room, {actor_key(actors[1]): (-7, 8, 9), "1 2 3 4": (0, 0, 0)})
        self.assertEqual(found, {actor_key(actors[1])})
        self.assertEqual([actor["position"] for actor in parse_room(moved)[0]], [(10, -9, 30), (-7, 8, 9), (-7, 8, 9)])
        back = move_actors(moved, {actor_key(parse_room(moved)[0][1]): (1, 2, 3)})[0]
        self.assertEqual(back, room)


class PaintedGrassTests(unittest.TestCase):
    def test_sounds_start_at_once_and_pack_in_plant_order(self):
        import numpy as np
        from ..core.grass import SOUND_RATE, pack_sounds, ready_sound

        step = ready_sound(np.concatenate([np.zeros(5000), np.full(100, 0.5)]))
        self.assertEqual(len(step), 100 + SOUND_RATE // 500)
        self.assertEqual(step[-1], 16384)
        data = pack_sounds([([], []), ([], [step])])
        self.assertEqual(data[:4], b"GSND")
        self.assertEqual(struct.unpack_from("<7I", data, 4), (2, 2, 0, 0, 0, 1, len(step)))
        self.assertEqual(len(data), 32 + 2 * len(step))
        with self.assertRaises(ValueError):
            ready_sound(np.zeros(100))
        with self.assertRaises(ValueError):
            ready_sound(np.ones(SOUND_RATE * 61))

    GROUND = [((0, 0, 0), (0, 0, 1000), (1000, 0, 0))]

    def test_paint_decides_where_plants_grow(self):
        from ..core.grass import paint_field, scatter

        field = paint_field(self.GROUND, [[1.0] * 3])
        plants = scatter(field, 5.0, (0.8, 1.2), 1, 0.1)
        self.assertAlmostEqual(len(plants["rank"]), 250, delta=40)
        again = scatter(field, 5.0, (0.8, 1.2), 1, 0.1)
        self.assertTrue(all((plants[name] == again[name]).all() for name in plants))
        x, y, z = plants["position"].T
        self.assertTrue((x >= 0).all() and (z >= 0).all() and (x + z <= 1000.01).all() and (y == 0).all())
        self.assertTrue((plants["size"] >= 0.8).all() and (plants["size"] <= 1.2).all())
        # The engine makes the same random numbers: changing them here would move its plants away from Blender's.
        self.assertEqual([round(float(v), 4) for v in (x[0], z[0], plants["turn"][0])], [90.7714, 68.3243, 1.6932])
        painted = scatter(paint_field(self.GROUND, [[1.0] * 3], tint=(2.0, 1.0, 0.0), height=1.0), 5.0, (1, 1), 1, 0.0)
        self.assertEqual(painted["tint"][0].round(3).tolist(), [2.0, 1.0, 0.0])
        self.assertTrue((painted["size"] == 1.0).all())
        for height, low, high in ((0.0, 0.5, 0.65), (1.0, 1.35, 1.5)):  # blue: the smallest, red: the largest
            sizes = scatter(paint_field(self.GROUND, [[1.0] * 3], height=height), 5.0, (0.5, 1.5), 1)["size"]
            self.assertTrue((sizes >= low).all() and (sizes <= high + 1e-9).all())
        even, any_size = (
            scatter(paint_field(self.GROUND, [[1.0] * 3], height=1.0), 5.0, (0.5, 1.5), 1, height_variation=part)["size"]
            for part in (0.0, 1.0)
        )
        self.assertTrue((even == 1.5).all())
        self.assertLess(any_size.min(), 0.7)
        # Bare ground and walls stay bare.
        self.assertEqual(len(paint_field(self.GROUND, [[0.0] * 3])), 0)
        self.assertEqual(len(paint_field([((0, 0, 0), (0, 1000, 0), (1000, 0, 0))], [[1.0] * 3])), 0)

    def test_light_follows_the_games_ground(self):
        from ..core.grass import game_normals

        tilted, up = (0.6, 0.8, 0.0), (0.0, 1.0, 0.0)
        points = [(100, 3, 100), (100, 50, 100), (900, 0, 900)]
        found = game_normals(points, self.GROUND, [[tilted] * 3], [up] * 3)
        for got, wanted in zip(found, (tilted, up, up)):  # on it, too far above it, beside it
            numpy.testing.assert_allclose(got, wanted)

    def test_resource_layout(self):
        import struct
        from ..core.grass import pack_grass, paint_field

        data = pack_grass([{
            "vertices": [((0, 0, 0), (1, 2, 3, 0), (0.25, 0.5))] * 3, "texture": (2, 1, bytes(range(8))),
            "field": paint_field(self.GROUND, [[1.0] * 3], ground=(1.0, 0.0, 0.0), lit=False),
            "density": 5.0, "size": (0.5, 1.5), "variation": 0.25, "seed": 7, "root_blend": 0.5,
            "height_variation": 0.75,
        }])
        self.assertEqual(len(data), 12 + 40 + 8 + 4 + 3 * 24 + 4 + 4 + 76)
        self.assertEqual(
            struct.unpack_from("<4sII7f3I8sI", data),
            (b"GRAS", 8, 1, 1.0, 0.5, 5.0, 0.5, 1.5, 0.25, 0.75, 7, 2, 1, bytes(range(8)), 3),
        )
        self.assertEqual(struct.unpack_from("<3f4B2f", data, 64), (0, 0, 0, 1, 2, 3, 0, 0.25, 0.5))
        self.assertEqual(
            struct.unpack_from("<II3f8B3bB", data, 140),
            (1, 0, 0, 0, 0, 64, 64, 64, 128, 255, 0, 0, 0, 0, 127, 0, 255),
        )
        # With a simpler plant for far away.
        plant = {
            "vertices": [((0, 0, 0), (1, 2, 3, 0), (0.25, 0.5))] * 6, "density": 5.0, "size": (0.5, 1.5),
            "field": paint_field(self.GROUND, [[1.0] * 3]),
        }
        far = {"vertices": plant["vertices"][:3], "distance": 1500.0, "density": 0.5}
        same = pack_grass([{**plant, "far": {**far, "texture": "same"}}])
        self.assertEqual(struct.unpack_from("<IffI", same, 12 + 40 + 4 + 6 * 24), (2, 1500.0, 0.5, 3))
        own = pack_grass([{**plant, "far": {**far, "texture": (1, 1, bytes(4))}}])
        self.assertEqual(struct.unpack_from("<Iff2I4sI", own, 12 + 40 + 4 + 6 * 24), (1, 1500.0, 0.5, 1, 1, bytes(4), 3))

    def test_shared_grass_has_none_of_the_games_ground(self):
        import numpy as np
        from ..core.grass import POINT, SHARED_TRIANGLE, pack_shared_grass, paint_field

        path = "scenes/nonmq/Z2_TEST/Vtx_000010"
        scene = {
            "vertex_files": [["scenes/nonmq/Z2_TEST/Vtx_000000", 0, 1], [path, 1, 3]],
            "vertices": [[7, 7, 7], [0, 0, 0], [0, 100, 1000], [1000, 0, 0]],
            "faces": [[1, 2, 3, 0]], "materials": [{"uses_vertex_colors": False}],
        }
        painted = np.array([[[100.0, 20.0, 200.0], [100.0, 30.0, 300.0], [250.0, 20.0, 200.0]]])
        plant = {
            "vertices": [((0, 0, 0), (1, 2, 3, 0), (0.0, 0.0))] * 3, "density": 5.0, "size": (0.5, 1.5),
            "field": paint_field(painted, [[1.0, 0.5, 1.0]], ground=(1.0, 0.0, 0.0)),
        }
        data = pack_shared_grass([plant], scene)
        self.assertIn(path.encode(), data)
        self.assertNotIn(np.float32(painted[0, 0]).tobytes(), data)
        triangle = np.frombuffer(data, SHARED_TRIANGLE, 1, len(data) - SHARED_TRIANGLE.itemsize)[0]
        points = np.frombuffer(data, POINT, 3, len(data) - SHARED_TRIANGLE.itemsize - 4 - 3 * POINT.itemsize)
        ground = np.array(scene["vertices"][1:], dtype=float)
        for corner, expected in zip(triangle["corners"], painted[0]):
            point = points[corner["point"]]
            self.assertEqual((point["file"], point["light"]), (1, 1))
            first, second, third = ground[point["vertices"]]
            again = first + (second - first) * point["share"][0] + (third - first) * point["share"][1]
            np.testing.assert_allclose(again, expected, atol=1e-3)
        self.assertEqual(list(triangle["corners"]["where"]), [255, 128, 255])
        plant["field"] = paint_field(painted + (0.0, 5.0, 0.0), [[1.0] * 3])
        with self.assertRaisesRegex(ValueError, "3 painted points aren't on the game's own ground"):
            pack_shared_grass([plant], scene)

    def test_ground_shown_with_a_second_picture(self):
        import struct
        from ..core.ground_mix import list_mixes

        names = {1: "a", 2: "b"}
        load = lambda key, address, tile: struct.pack(
            "<12I", 0x20100000, 0, 0, key, 0xF5100000 | address, 0x07000000, 0xF3000000, 0x07000000,
            0xF5100000 | address, tile << 24, 0xE7000000, 0,
        )
        state = struct.pack("<4I", 0xFC272C04, 0x1F0C93FF, 0xFA000040, 0xFFFFFFFF)
        data = bytes(0x48) + state + load(1, 0, 0) + load(2, 0x100, 1) + struct.pack("<4I", 0x06000204, 0, 0xDF000000, 0)
        self.assertEqual(
            [(mix[0], mix[1], round(mix[3], 2), mix[-1]) for mix in list_mixes(data, names)],
            [("a", "b", 0.25, 2), ("b", "a", 0.75, 2)],
        )
        from ..core.ground_mix import _place

        # A second picture four times as big on the ground, and twice as many texels.
        tile, bigger = (0, 0, 0, 0, 0, 0), (0, 0, 2, 2, 0, 0)
        self.assertEqual(_place(tile, tile, (32, 32), (32, 32)), (1.0, 0.0, 1.0, 0.0))
        self.assertEqual(_place(tile, bigger, (32, 32), (64, 64)), (0.125, 0.0, 0.125, 0.875))


if __name__ == "__main__":
    unittest.main()


class UprightWallTests(unittest.TestCase):
    """The side of a rock, 100 wide and 40 high, whose foot stands ``lean`` units out."""

    @staticmethod
    def _wall(lean, original=None):
        corners = [(0, 0, lean), (100, 0, lean), (0, 40, 0), (100, 40, 0)]
        faces = [(0, 1, 2), (2, 1, 3)]
        return build_collision_from_mesh_with_stats(corners, faces, [0, 0], [0, 0], original)[0]

    def test_a_slight_lean_is_made_upright_at_the_upper_edge(self):
        for polygon in self._wall(2).polygons:
            self.assertEqual((polygon.nx, polygon.ny, polygon.nz, polygon.dist), (0, 0, 32767, 0))

    def test_a_real_slope_stays(self):
        self.assertTrue(all(polygon.ny > 1000 for polygon in self._wall(20).polygons))

    def test_the_games_own_walls_stay_as_they_are(self):
        game = self._wall(2)
        self.assertTrue(all(polygon.ny > 1000 for polygon in self._wall(2, game).polygons))


class SurfaceNameTests(unittest.TestCase):
    EXITS = [0x6810, 0xD230, 0xD210, 0xFFFF]

    @staticmethod
    def _scene(commands):
        return b"\0" * 0x40 + struct.pack("<I", len(commands)) + b"".join(commands)

    def test_exits_are_found_past_the_lights(self):
        lights = struct.pack("<iI", 0x0C, 2) + bytes(26)
        listed = struct.pack("<iI4H", 0x13, 4, *self.EXITS)
        self.assertEqual(scene_exits(self._scene([lights, listed])), self.EXITS)

    def test_unknown_files_have_no_exits(self):
        self.assertEqual(scene_exits(self._scene([struct.pack("<i", 0x7777)])), [])
        self.assertEqual(scene_exits(b""), [])

    def _name(self, word0=0, word1=0):
        return describe(SurfaceType(word0, word1), self.EXITS)

    def test_names(self):
        self.assertEqual(self._name(1), ("Sand", PLAIN))
        self.assertEqual(self._name(2, 4 << 21), ("Stone, can be climbed", SPECIAL))
        self.assertEqual(self._name(1 | 1 << 18 | 32 << 21), ("Sand, current to the north", SPECIAL))
        self.assertEqual(self._name(0, 1 << 8), ("Way out to Great Bay Coast", WAYS_OUT))
        self.assertEqual(self._name(0, 2 << 8), ("Way out to East Clock Town", WAYS_OUT))
        self.assertEqual(self._name(0, 4 << 8), ("Way out to where Link came in", WAYS_OUT))
        self.assertEqual(self._name(0, 9 << 8), ("Way out to another map", WAYS_OUT))

    def test_same_surfaces_are_one_entry_but_separate_doors_are_not(self):
        kinds = [SurfaceType(1, 0), SurfaceType(1 | 5 << 11, 0), SurfaceType(0, 2 << 8), SurfaceType(0, 3 << 8)]
        polygons = [CollisionPolygon(kind, 0, 1 | flag << 13, 2, 0, 0, 0, 0) for kind, flag in (
            (0, 0), (1, 0), (1, 0), (2, 1), (3, 0),
        )]
        header = types.SimpleNamespace(surface_types=kinds, polygons=polygons)
        self.assertEqual(
            [(entry.number, entry.name, entry.faces, entry.same, entry.flows) for entry in surface_names(header, self.EXITS)],
            [
                (1, "Sand", 3, (0, 1), False),
                (2, "Way out to East Clock Town (1)", 1, (2,), True),
                (3, "Way out to East Clock Town (2)", 1, (3,), False),
            ],
        )


class CollisionMatchTests(unittest.TestCase):
    """A 4 by 1 strip of ground tiles of 100 units, over collision of two big faces, with an invisible wall."""

    @staticmethod
    def _ground(heights):
        triangles = []
        for x in range(4):
            a, b = (x * 100, heights[x]), ((x + 1) * 100, heights[x + 1])
            near, far = [(*point, 0) for point in (a, b)], [(*point, 100) for point in (a, b)]
            triangles += [(near[0], far[0], near[1]), (near[1], far[0], far[1])]
        return numpy.array(triangles, dtype=float)

    def _match(self, heights, collision=None, earlier=None, special=None, sand=0):
        before, now = self._ground([0] * 5), self._ground(heights)
        floor = numpy.array([
            [(0, 0, 0), (0, 0, 100), (400, 0, 0)], [(400, 0, 0), (0, 0, 100), (400, 0, 100)],
            [(0, 0, 0), (0, 300, 0), (0, 0, 100)],
        ], dtype=float)
        collision = floor if collision is None else collision
        earlier = numpy.zeros((0, 3, 3)) if earlier is None else earlier
        special = numpy.zeros(len(earlier) + len(collision), dtype=bool) if special is None else special
        return collision, match_collision(
            before, numpy.full(len(before), 0), now, numpy.full(len(now), sand), floor, collision, numpy.arange(len(collision)), earlier,
            special,
        )

    @staticmethod
    def _floor_area(triangles):
        return numpy.abs(numpy.cross(
            triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])[:, 1]).sum() / 2

    def test_nothing_changes_where_nothing_was_reshaped(self):
        _collision, match = self._match([0] * 5)
        self.assertTrue(match.keep.all())
        self.assertEqual(len(match.added), 0)

    def test_follows_the_reshaped_part_and_leaves_no_hole(self):
        collision, match = self._match([0, 0, 0, 0, 80])
        self.assertEqual(match.keep.tolist(), [False, False, True])  # the invisible wall stays
        raised = match.added[match.added[:, :, 1].max(axis=1) > 0]
        self.assertEqual(sorted(map(str, raised.tolist())), sorted(map(str, self._ground([0, 0, 0, 0, 80])[-2:].tolist())))
        self.assertGreaterEqual(self._floor_area(match.added), 400 * 100)
        # The old ground is gone from under the raised end.
        flat = match.added[match.added[:, :, 1].max(axis=1) == 0]
        self.assertLessEqual(flat[:, :, 0].mean(axis=1).max(), 340)
        self.assertTrue((match.source < 2).all())

    def test_again_gives_the_same_and_keeps_a_type_chosen_by_hand(self):
        collision, first = self._match([0, 0, 50, 0, 0])
        _collision, second = self._match([0, 0, 50, 0, 0], earlier=first.added)
        self.assertEqual(first.added.tolist(), second.added.tolist())
        self.assertEqual(second.source.tolist(), list(range(len(first.added))))

    def test_ways_to_other_maps_do_not_spread(self):
        special = numpy.array([True, False, False])
        _collision, match = self._match([0, 0, 0, 0, 300], special=special)
        raised = match.added[:, :, 1].max(axis=1) > 0
        self.assertTrue(raised.any())
        self.assertFalse((special[match.source] & raised).any())

    def test_a_large_new_face_is_cut_at_the_way_out(self):
        # Ground in one piece, raised at one end, over an exit on the first quarter of it.
        big = numpy.array([[(0, 0, 0), (0, 0, 400), (800, 0, 0)]], dtype=float)
        now = big.copy()
        now[0, 2, 1] = 40
        way_out = numpy.array([[(0, 0, 0), (0, 0, 400), (200, 0, 0)]], dtype=float)
        rest = numpy.array([[(200, 0, 0), (0, 0, 400), (800, 0, 0)]], dtype=float)
        collision = numpy.concatenate((way_out, rest))
        match = match_collision(
            big, numpy.zeros(1), now, numpy.zeros(1), collision, collision, numpy.arange(2),
            numpy.zeros((0, 3, 3)), numpy.array([True, False]),
        )
        out = match.added[match.source == 0]
        self.assertAlmostEqual(self._floor_area(out), self._floor_area(way_out), delta=0.15 * self._floor_area(way_out))
        self.assertAlmostEqual(self._floor_area(match.added), self._floor_area(big), delta=200)
        # An earlier match that got it wrong doesn't pass it on.
        again = match_collision(
            big, numpy.zeros(1), now, numpy.zeros(1), collision, collision, numpy.arange(2),
            now, numpy.array([True, True, False]),
        )
        self.assertEqual(again.added[again.source == 1].tolist(), out.tolist())
        self.assertFalse((again.source == 0).any())

    def test_faces_moved_by_hand_do_not_float_over_the_ground(self):
        floor, _match = self._match([0] * 5)
        moved = floor.copy()
        moved[0, 2, 1] = 15
        _collision, match = self._match([0] * 5, collision=moved)
        self.assertEqual(match.keep.tolist(), [False, True, True])
        self.assertEqual(match.added.tolist(), [floor[0].tolist()])

    def test_rounding_does_not_turn_a_strip_of_beach_into_a_wall(self):
        strip = numpy.array([[(0.0, 0.0, 0.0), (100.0, 0.6, 1.2), (200.0, 0.0, 0.6)]])
        self.assertTrue(_slivers(strip, numpy.rint(strip)).all())
        self.assertFalse(_slivers(self._ground([0] * 5), self._ground([0] * 5)).any())

    def test_new_things_of_the_artist_are_solid(self):
        _collision, match = self._match([0, 0, 0, 0, 80], sand=-1)
        self.assertTrue((match.added[:, :, 1] == 80).any())


class WaterShapeTests(unittest.TestCase):
    def test_finds_level_water_at_its_height_only(self):
        from ship_scene_modder.core.water import find_water

        areas = [(0.0, 1000.0, 0.0, 1000.0, 0.0)]
        triangles = [
            [(0, 10, 0), (100, 10, 0), (0, 10, 100)],     # see-through water drawn a little above: water
            [(0, 0, 0), (100, 30, 0), (0, 0, 100)],       # a slope: not
            [(0, 40, 0), (100, 40, 0), (0, 40, 100)],     # too high: not
            [(5000, 0, 0), (5100, 0, 0), (5000, 0, 100)],  # outside the area: not
            [(200, -1, 200), (300, -1, 200), (200, -1, 300)],
        ]
        found, surface = find_water(triangles, areas)
        self.assertEqual(found.tolist(), [0, 4])
        self.assertEqual(surface.tolist(), [0.0, 0.0])

    def test_level_floors_are_not_water(self):
        import numpy as np
        from ship_scene_modder.core.water import find_water

        areas = [(0.0, 1000.0, 0.0, 1000.0, 0.0)]
        floors = np.array([[(0, 0), (500, 0), (0, 500)]], dtype=float)
        triangles = [[(10, 0, 10), (60, 0, 10), (10, 0, 60)], [(600, 0, 600), (700, 0, 600), (600, 0, 700)]]
        found, _surface = find_water(triangles, areas, floors)
        self.assertEqual(found.tolist(), [1])

    def test_water_materials_and_heights(self):
        import numpy as np
        from ship_scene_modder.core.water import mostly_other, surface_at, water_materials

        materials, found = [0] * 10 + [1] * 4 + [2] * 3, np.array([0, 10, 11, 12, 14])
        self.assertEqual(water_materials(materials, found), {1})
        self.assertEqual(mostly_other(materials, found), {0})
        areas = [(0.0, 100.0, 0.0, 100.0, 0.0), (0.0, 100.0, 0.0, 100.0, 29.0)]
        self.assertEqual(surface_at([(5, -6, 5), (5, 25, 5)], areas).tolist(), [0.0, 29.0])
        self.assertTrue(np.isnan(surface_at([(900, 0, 5)], areas))[0])

    def test_drawn_corners_go_back_to_the_water_height(self):
        from ship_scene_modder.core.water import nearest_height

        areas = [(0, 10, 0, 10, 0), (50, 60, 0, 10, 29)]
        self.assertEqual(nearest_height([3, 0, 24, 400], areas).tolist(), [0, 0, 29, 400])
        self.assertEqual(nearest_height([3], []).tolist(), [3])

    def test_a_pool_is_told_from_its_waterfall(self):
        import numpy as np

        from ship_scene_modder.core.water import lies_on_water

        pool = [(0, 28, 0), (50, 28, 0), (0, 28, 50)]
        dipped = [(0, 28, 0), (50, 28, 0), (0, 5, 50)]
        fall = [(0, 0, 0), (50, 0, 0), (0, 50, 5)]
        top = [(0, 900, 0), (50, 900, 0), (0, 900, 50)]
        away = [pool[0], pool[1], pool[2]]
        surface = np.array([29.0, 29.0, 29.0, 29.0, np.nan])
        self.assertEqual(
            lies_on_water([pool, dipped, fall, top, away], surface).tolist(), [True, True, False, False, False])

    def test_distance_to_a_surface_not_its_corners(self):
        import numpy as np
        from ship_scene_modder.core.f3d_writer import _triangle_distances

        pool = [(0, 0, 0), (0, 0, 900), (900, 0, 0)]
        fall = [(290, 20, 290), (320, 20, 290), (290, 400, 290)]
        distances = _triangle_distances(np.array([280.0, 0.0, 280.0]), np.array([pool, fall], dtype=float))
        self.assertAlmostEqual(distances[0], 0.0)
        self.assertGreater(distances[1], 20.0)
        outside = _triangle_distances(np.array([-3.0, 4.0, 100.0]), np.array([pool], dtype=float))
        self.assertAlmostEqual(outside[0], 5.0)

    def test_uvs_move_by_whole_repeats_of_a_shifted_tile(self):
        from ship_scene_modder.core.f3d_writer import _repeating_uvs_in_range

        mode = {"scale": (65535, 65535), "shift": (2, 3), "origin": (0, 0), "tile_size": (32, 32),
                "wrap": (0, 0), "mask": (5, 5), "texgen": 0}
        raw = [(4042, 88449), (45940, 95579), (4881, 40931)]
        moved = _repeating_uvs_in_range(raw, 32, 32, mode)
        for axis, period in ((0, 4096), (1, 8192)):
            offsets = {a[axis] - b[axis] for a, b in zip(raw, moved)}
            self.assertEqual(len(offsets), 1)
            self.assertEqual(offsets.pop() % period, 0)
        self.assertLessEqual(max(abs(value) for uv in moved for value in uv), 32767)
        clamped = dict(mode, wrap=(2, 2))
        self.assertIsNone(_repeating_uvs_in_range(raw, 32, 32, clamped))

    def test_packed_shape_layout(self):
        import struct
        from ship_scene_modder.core.water import pack_water

        data = pack_water([(1, 2, 3), (4, 5, 6), (7, 8, 9)], [0.0, 0.5, 1.0])
        self.assertEqual(data[:4], b"WATR")
        self.assertEqual(struct.unpack_from("<II", data, 4), (1, 3))
        self.assertEqual(len(data), 12 + 3 * 16)
        self.assertEqual(struct.unpack_from("<3f", data, 12 + 16), (4.0, 5.0, 6.0))
        self.assertEqual([data[12 + 12 + 16 * i] for i in range(3)], [0, 128, 255])
        with self.assertRaises(ValueError):
            pack_water([(1, 2, 3)], [1.0])
