"""Export visual meshes, collision, and paired RGBA32 normal and material maps."""

import json
import math
import re
import shutil
import struct
import zipfile
from pathlib import Path

import bpy
from bpy.types import Operator

from ..core.col_codec import (
    MAX_VERTICES,
    build_collision_from_mesh_with_stats,
    parse_collision_header,
)
from ..core.f3d_parser import parse_scene
from ..core.f3d_writer import MeshInput, MeshPolygon, MeshVertex, write_back_scene
from ..core.o2r import open_o2r
from ..paths import PROTECTED_ARCHIVES, game_archive, mods_folder
from ..properties import is_full_scene, is_static_import
from ..paths import output_archive as chosen_output_archive
from ..core.skeleton_parser import parse_object_skeleton
from .op_export_character import (
    NewTextures,
    character_modifications,
    is_new_image_material,
    material_image,
    new_texture_path,
)
from ..core.tex_codec import encode_rgba32_resource
from .op_animation import animation_modifications
from .op_material_map import packed_material_map
from .op_paint import image_rgba, painted_texture_modifications


_GAME_SCALE = 0.01
_MATERIAL_TYPE = re.compile(r"col_type_(\d+)")


def _collection_meshes(context, name):
    collection = bpy.data.collections.get(name)
    if collection is None:
        raise ValueError(f"Collection {name!r} does not exist; import the scene first")
    meshes = [obj for obj in collection.all_objects if obj.type == "MESH"]
    if not meshes:
        raise ValueError(f"Collection {name!r} contains no mesh objects")
    return meshes


def _matrix_tuple(matrix):
    return tuple(tuple(float(matrix[row][column]) for column in range(4)) for row in range(4))


def _visual_mesh_inputs(context, scene_data, scene, collection_name=None):
    result = []
    collection_name = collection_name or f"{scene}_Visual"
    for obj in _collection_meshes(context, collection_name):
        mesh = obj.data
        orig_attribute = mesh.attributes.get("orig_index")
        orig_indices = (
            [item.value for item in orig_attribute.data]
            if orig_attribute is not None
            else [None] * len(mesh.vertices)
        )
        vertices = [
            MeshVertex(
                tuple(float(value) for value in vertex.co),
                orig_indices[vertex.index],
                tuple(float(value) for value in vertex.normal),
            )
            for vertex in mesh.vertices
        ]
        uv_layer = mesh.uv_layers.active
        polygons = []
        # Quads and n-gons are split the way Blender displays them (the game only draws
        # triangles); triangles come through unchanged. The mesh itself is not modified.
        mesh.calc_loop_triangles()
        for triangle in mesh.loop_triangles:
            loop_uvs = tuple(
                tuple(float(value) for value in uv_layer.data[loop_index].uv)
                for loop_index in triangle.loops
            ) if uv_layer is not None else ()
            polygons.append(
                MeshPolygon(
                    tuple(triangle.vertices),
                    triangle.material_index,
                    loop_uvs,
                    tuple(float(value) for value in triangle.normal),
                    triangle.use_smooth,
                )
            )
        result.append(
            MeshInput(
                obj.name,
                vertices,
                polygons,
                tuple(material.name if material else "" for material in mesh.materials),
                _matrix_tuple(obj.matrix_world),
            )
        )
    return result


def _new_scene_materials(context, scene, collection_name=None, resource_folder="scenes/nonmq"):
    """Brand-new image materials in a scene, room or object's visual collection.

    Returns ``(NewTextures, {material name: (texture path, width, height)})``. Game
    materials (they carry ``ship_texture_path``) and materials without an image are left out.
    """
    textures = NewTextures(scene, folder=f"{resource_folder}/{scene}")
    mapping = {}
    for obj in _collection_meshes(context, collection_name or f"{scene}_Visual"):
        for material in obj.data.materials:
            if (
                material is None
                or material.name in mapping
                or "ship_texture_path" in material
                or material_image(material) is None
            ):
                continue
            path, (width, height) = textures.add(material)
            mapping[material.name] = (path, width, height)
    return textures, mapping


def _collision_mesh_data(context, scene):
    objects = _collection_meshes(context, f"{scene}_Collision")
    vertices = []
    triangles = []
    surface_types = []
    flags = []
    for obj in objects:
        mesh = obj.data
        base_index = len(vertices)
        for vertex in mesh.vertices:
            world = obj.matrix_world @ vertex.co
            vertices.append((
                float(world.x) / _GAME_SCALE,
                float(world.z) / _GAME_SCALE,
                -float(world.y) / _GAME_SCALE,
            ))
        flag_attribute = mesh.attributes.get("col_flags")
        # Collision is triangles only: quads and n-gons are split here, and each piece keeps
        # its face's surface type and flags.
        mesh.calc_loop_triangles()
        for triangle in mesh.loop_triangles:
            triangles.append(tuple(base_index + index for index in triangle.vertices))
            material = (
                mesh.materials[triangle.material_index]
                if 0 <= triangle.material_index < len(mesh.materials)
                else None
            )
            match = _MATERIAL_TYPE.search(material.name) if material else None
            surface_types.append(int(match.group(1)) if match else None)
            flags.append(
                int(flag_attribute.data[triangle.polygon_index].value)
                if flag_attribute is not None else 0
            )
    return vertices, triangles, surface_types, flags


def _usable_collision_vertices(vertices, triangles):
    used = set()
    for triangle in triangles:
        if len(triangle) != 3:
            continue
        points = [
            tuple(int(round(value)) for value in vertices[index])
            for index in triangle
        ]
        if any(abs(value) > 32767 for point in points for value in point):
            continue
        if len(set(points)) != 3:
            continue
        a, b, c = points
        u = tuple(b[i] - a[i] for i in range(3))
        v = tuple(c[i] - a[i] for i in range(3))
        cross = (
            u[1] * v[2] - u[2] * v[1],
            u[2] * v[0] - u[0] * v[2],
            u[0] * v[1] - u[1] * v[0],
        )
        length = math.sqrt(sum(component * component for component in cross))
        if length < 1e-6:
            continue
        normal = tuple(component / length for component in cross)
        if abs(sum(normal[i] * a[i] for i in range(3))) > 32767:
            continue
        used.update(points)
    return used


def collision_vertex_count(context, scene):
    collection = bpy.data.collections.get(f"{scene}_Collision")
    if collection is None:
        return 0
    objects = [obj for obj in collection.all_objects if obj.type == "MESH"]
    vertices = []
    triangles = []
    for obj in objects:
        base_index = len(vertices)
        for vertex in obj.data.vertices:
            world = obj.matrix_world @ vertex.co
            vertices.append((
                float(world.x) / _GAME_SCALE,
                float(world.z) / _GAME_SCALE,
                -float(world.y) / _GAME_SCALE,
            ))
        obj.data.calc_loop_triangles()
        triangles.extend(
            tuple(base_index + index for index in triangle.vertices)
            for triangle in obj.data.loop_triangles
        )
    return len(_usable_collision_vertices(vertices, triangles))


def _upstream_image(socket, visited):
    if socket is None:
        return None
    for link in socket.links:
        node = link.from_node
        if node.as_pointer() in visited:
            continue
        visited.add(node.as_pointer())
        if node.type == "TEX_IMAGE" and node.image is not None:
            return node.image
        for input_socket in node.inputs:
            image = _upstream_image(input_socket, visited)
            if image is not None:
                return image
    return None


def _normal_image(material):
    if not material.use_nodes or material.node_tree is None:
        return None
    for node in material.node_tree.nodes:
        if node.type == "BSDF_PRINCIPLED":
            image = _upstream_image(node.inputs.get("Normal"), set())
            if image is not None:
                return image
    return None


def _image_rgba_bytes(image, flip_green):
    width, height, rgba = image_rgba(image)
    if flip_green:
        pixels = bytearray(rgba)
        pixels[1::4] = bytes(255 - value for value in pixels[1::4])
        rgba = bytes(pixels)
    return width, height, rgba


def _texture_map_modifications(scene, collection_name, resource_folder, kind, suffix, pack):
    """One `<texture><suffix>` resource for every material that `pack` returns data for."""
    collection_name = collection_name or f"{scene}_Visual"
    collection = bpy.data.collections.get(collection_name)
    if collection is None:
        raise ValueError(f"Collection {collection_name!r} is required to export {kind}s")
    resources = {}
    seen = set()
    for obj in collection.all_objects:
        if obj.type != "MESH":
            continue
        for material in obj.data.materials:
            if material is None or material.as_pointer() in seen:
                continue
            seen.add(material.as_pointer())
            packed = pack(material)
            if packed is None:
                continue
            diffuse_path = material.get("ship_texture_path")
            if not diffuse_path and is_new_image_material(material):
                # A brand-new material: its image is exported as shipTex_<hash>, and the
                # engine finds its maps next to it, such as shipTex_<hash>_nrm.
                diffuse = material_image(material)
                if diffuse is not None and not diffuse.get("ship_normal_for"):
                    diffuse_path = new_texture_path(f"{resource_folder}/{scene}", diffuse)
            if not diffuse_path:
                raise ValueError(
                    f"Material {material.name!r} has a {kind} but no texture to pair it with"
                )
            resource_path = diffuse_path + suffix
            previous = resources.get(resource_path)
            if previous is not None and previous != packed:
                raise ValueError(
                    f"Material {material.name!r} and another one share a texture but have "
                    f"different {kind}s; the game can only use one ({resource_path})"
                )
            resources[resource_path] = packed
    return resources


def _normal_map_modifications(context, scene, collection_name=None, resource_folder="scenes/nonmq"):
    flip_green = context.scene.ship_scene_modder.normal_green_flip

    def pack(material):
        image = _normal_image(material)
        return None if image is None else encode_rgba32_resource(*_image_rgba_bytes(image, flip_green))

    resources = _texture_map_modifications(
        scene, collection_name, resource_folder, "normal map", "_nrm", pack
    )
    if not resources:
        raise ValueError("Normal Maps is enabled, but no image is connected to a material Normal input")
    return resources


def _collision_resource(archive, scene):
    name = next(
        (
            entry_name for entry_name in archive.names
            if entry_name.startswith(f"scenes/nonmq/{scene}/")
            and "CollisionHeader" in entry_name
        ),
        None,
    )
    if name is None:
        raise ValueError(f"CollisionHeader not found for scene {scene}")
    data = archive.read_entry(name)
    if data is None:
        raise ValueError(f"Could not read collision resource {name}")
    return name, data, parse_collision_header(data)


class SHIP_SCENEMODDER_OT_export_scene(Operator):
    bl_idname = "ship_scene_modder.export_scene"
    bl_label = "Export Mod (.o2r)"
    bl_description = "Write selected scene edits and paired normal and material maps into a mod archive"
    bl_options = {"REGISTER"}

    def execute(self, context):
        settings = context.scene.ship_scene_modder
        scene = settings.scene_name.strip()
        full_scene = is_full_scene(settings)
        character = settings.asset_kind == "character"
        export_character = settings.export_visual and character
        export_animations = settings.export_animations and character
        # Scenes, single rooms, static objects and single meshes share the scene writer.
        export_visual = settings.export_visual and is_static_import(settings)
        resource_folder = settings.asset_scope or "scenes/nonmq"
        export_collision = settings.export_collision and full_scene
        visual_collection_name = settings.visual_collection_name or f"{scene}_Visual"
        base_path = game_archive(context)
        output_path = chosen_output_archive(context)
        if not scene:
            self.report({"ERROR"}, "Enter a scene name before exporting")
            return {"CANCELLED"}
        if base_path is None or not base_path.is_file():
            self.report({"ERROR"}, "Choose the game's mm.o2r first")
            return {"CANCELLED"}
        if output_path is None:
            self.report(
                {"ERROR"},
                "Save the .blend in a project folder (New Project) or choose an output .o2r",
            )
            return {"CANCELLED"}
        if output_path.suffix.lower() != ".o2r":
            self.report({"ERROR"}, "Output path must have an .o2r extension")
            return {"CANCELLED"}
        if (
            output_path.name.lower() in PROTECTED_ARCHIVES
            or output_path.resolve() == base_path.resolve()
        ):
            self.report({"ERROR"}, "The output must be a new mod file, not one of the game's archives")
            return {"CANCELLED"}
        if not (
            export_visual or export_character or export_collision or export_animations
            or settings.export_normal_maps or settings.export_material_maps or settings.export_textures
        ):
            self.report({"ERROR"}, "Enable at least one export option")
            return {"CANCELLED"}

        modifications = {}
        report_lines = []
        try:
            with open_o2r(base_path) as archive:
                if export_character or export_animations:
                    skeleton = parse_object_skeleton(
                        archive, scene, settings.target_resource or None
                    )
                    if skeleton is None:
                        raise ValueError(f"No skeleton found for {scene}")
                if export_character:
                    character_changes, report_lines = character_modifications(
                        context, archive, scene, skeleton, visual_collection_name
                    )
                    modifications.update(character_changes)
                if export_animations:
                    animation_changes, animation_lines = animation_modifications(
                        context, archive, skeleton
                    )
                    modifications.update(animation_changes)
                    report_lines.extend(animation_lines)
                if export_visual:
                    # Parse exactly what was imported, so the vertex indices match.
                    target_display_lists = None
                    if not full_scene:
                        target_display_lists = json.loads(
                            settings.target_display_lists or "[]"
                        ) or None
                    scene_data = parse_scene(
                        archive,
                        scene,
                        resource_folder=resource_folder,
                        display_lists=target_display_lists,
                        merge_identical_roots=True,
                    )
                    mesh_inputs = _visual_mesh_inputs(
                        context, scene_data, scene, visual_collection_name
                    )
                    new_textures, new_materials = _new_scene_materials(
                        context, scene, visual_collection_name, resource_folder
                    )
                    visual_result = write_back_scene(
                        archive,
                        scene_data,
                        mesh_inputs,
                        scene=scene,
                        dry_run=False,
                        new_materials=new_materials,
                    )
                    if visual_result.blocked:
                        self.report(
                            {"ERROR"},
                            "Visual export blocked because display-list placement would leave holes",
                        )
                        return {"CANCELLED"}
                    modifications.update(visual_result.modifications)
                    if visual_result.modifications:
                        modifications.update(
                            new_textures.resources(visual_result.new_textures_used)
                        )
                    report_lines.extend(
                        line for line in visual_result.lines
                        if line.startswith(("WARNING", "skipped", "  of those", "  also applied"))
                    )

                if export_collision:
                    collision_name, collision_data, original_header = _collision_resource(
                        archive, scene
                    )
                    vertices, triangles, types, flags = _collision_mesh_data(context, scene)
                    deduplicated = len(_usable_collision_vertices(vertices, triangles))
                    if deduplicated > MAX_VERTICES:
                        self.report(
                            {"ERROR"},
                            f"Collision export has {deduplicated:,} deduplicated vertices; "
                            f"the engine limit is {MAX_VERTICES:,}. Reduce or merge the collision mesh.",
                        )
                        return {"CANCELLED"}
                    header, stats = build_collision_from_mesh_with_stats(
                        vertices, triangles, types, flags, original_header
                    )
                    modifications[collision_name] = collision_data[:0x40] + header.to_bytes()
                    if stats["nontri"] or stats["out_of_range"] or stats["dropped_degenerate"]:
                        self.report(
                            {"WARNING"},
                            f"Collision skipped {stats['nontri']} non-triangles, "
                            f"{stats['dropped_degenerate']} degenerate, "
                            f"{stats['out_of_range']} out-of-range faces",
                        )

                if settings.export_textures:
                    texture_changes, texture_lines = painted_texture_modifications(
                        context, archive
                    )
                    modifications.update(texture_changes)
                    report_lines.extend(texture_lines)

                if settings.export_normal_maps:
                    normal_maps = _normal_map_modifications(
                        context, scene, visual_collection_name, resource_folder
                    )
                    modifications.update(normal_maps)
                    report_lines.append(f"{len(normal_maps)} normal maps (need the Artist Hub engine build)")

                if settings.export_material_maps:
                    material_maps = _texture_map_modifications(
                        scene, visual_collection_name, resource_folder, "material map", "_orm",
                        packed_material_map,
                    )
                    modifications.update(material_maps)
                    report_lines.append(f"{len(material_maps)} material maps (need the Artist Hub engine build)")
        except (OSError, ValueError, RuntimeError, struct.error, zipfile.BadZipFile) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}

        if not modifications:
            self.report({"WARNING"}, "No changed resources to write")
            return {"CANCELLED"}

        output_archive = None
        try:
            output_archive = open_o2r(output_path, "w")
            for name, data in modifications.items():
                output_archive.write_entry(name, data)
            output_archive.save()
        except (OSError, RuntimeError, ValueError) as exc:
            self.report({"ERROR"}, f"Could not write mod archive: {exc}")
            return {"CANCELLED"}
        finally:
            if output_archive is not None:
                output_archive.close()

        installed = None
        if settings.install_to_mods:
            mods = mods_folder(context)
            if mods is None or not mods.is_dir():
                report_lines.append(
                    "Not installed: no 2S2H mods folder found; choose it in the extension preferences"
                )
            elif output_path.parent.resolve() != mods.resolve():
                installed = mods / output_path.name
                try:
                    shutil.copyfile(output_path, installed)
                except OSError as exc:
                    report_lines.append(f"Could not copy into the mods folder: {exc}")
                    installed = None

        for line in report_lines:
            print(f"[2Ship Artist Hub] {line}")
        summary = f"Wrote {len(modifications)} resources to {output_path}"
        if installed is not None:
            summary += f" and installed it into {installed.parent}"
        if report_lines:
            summary += " (" + "; ".join(report_lines[:3])
            summary += ", ...)" if len(report_lines) > 3 else ")"
        self.report({"INFO"}, summary)

        mods = mods_folder(context)
        in_mods = installed is not None or (
            mods is not None and output_path.parent.resolve() == mods.resolve()
        )
        lines = [f"Wrote {len(modifications)} changed resources to {output_path.name}."]
        if in_mods:
            lines.append("It's in the 2S2H mods folder: start the game to see it.")
        else:
            lines.append(f"Saved in {output_path.parent}. Copy it into the game's mods folder to use it.")
        lines.extend(report_lines[:6])
        if context.window is not None and not bpy.app.background:
            def draw(menu, _context):
                for line in lines:
                    menu.layout.label(text=line)

            context.window_manager.popup_menu(
                draw,
                title="Export successful" + (", installed" if in_mods else ""),
                icon="CHECKMARK",
            )
        return {"FINISHED"}


CLASSES = (SHIP_SCENEMODDER_OT_export_scene,)
