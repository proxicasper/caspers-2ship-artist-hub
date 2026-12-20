"""Export visual meshes, collision, textures and materials."""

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
from .loading import Stepped, part
from .op_grass import grass_steps
from .op_actors import moved_rooms
from .op_water import kept_water_materials, water_steps
from .op_export_character import NewTextures, character_modifications, is_new_image_material
from .op_animation import animation_modifications
from .op_materials import material_modifications
from .op_paint import painted_texture_modifications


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
    """Brand-new materials in a scene, room or object's visual collection.

    Returns ``(NewTextures, {material name: (texture path, width, height)})``. Game
    materials (they carry ``ship_texture_path``) are left out.
    """
    textures = NewTextures(scene, folder=f"{resource_folder}/{scene}")
    mapping = {}
    for obj in _collection_meshes(context, collection_name or f"{scene}_Visual"):
        for material in obj.data.materials:
            if material is None or material.name in mapping or not is_new_image_material(material):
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


class SHIP_SCENEMODDER_OT_export_scene(Stepped, Operator):
    bl_idname = "ship_scene_modder.export_scene"
    bl_label = "Export Mod (.o2r)"
    bl_description = "Write your edits, with the materials as they look in Blender, into a mod archive"
    bl_options = {"REGISTER"}

    def steps(self, context):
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
        # Edit Mode and paint changes only reach the mesh once you leave the mode.
        if context.mode != "OBJECT" and context.active_object is not None:
            bpy.ops.object.mode_set(mode="OBJECT")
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
                "Save the .blend in a project folder (New Project), or choose an output folder and a file name",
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
            or settings.export_materials or settings.export_textures
        ):
            self.report({"ERROR"}, "Enable at least one export option")
            return {"CANCELLED"}

        modifications = {}
        report_lines = []
        if export_collision and export_visual and bpy.data.collections.get(f"{scene}_Collision"):
            from .op_collision import match_for_export  # it needs this module first

            yield 0.0, "Comparing the collision with your scene", True
            report_lines.extend(match_for_export(context))
        yield 0.05, "Opening the game archive", True
        try:
            with open_o2r(base_path) as archive:
                if export_character or export_animations:
                    skeleton = parse_object_skeleton(
                        archive, scene, settings.target_resource or None
                    )
                    if skeleton is None:
                        raise ValueError(f"No skeleton found for {scene}")
                if export_character:
                    yield 0.1, "Writing the character"
                    character_changes, character_lines = character_modifications(
                        context, archive, scene, skeleton, visual_collection_name
                    )
                    modifications.update(character_changes)
                    report_lines.extend(character_lines)
                if export_animations:
                    yield 0.3, "Writing animations"
                    animation_changes, animation_lines = animation_modifications(
                        context, archive, skeleton
                    )
                    modifications.update(animation_changes)
                    report_lines.extend(animation_lines)
                if export_visual:
                    yield 0.1, "Reading the original scene"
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
                    yield 0.2, "Comparing your scene with it"
                    mesh_inputs = _visual_mesh_inputs(
                        context, scene_data, scene, visual_collection_name
                    )
                    new_textures, new_materials = _new_scene_materials(
                        context, scene, visual_collection_name, resource_folder
                    )
                    yield 0.3, "Writing your scene"
                    visual_result = write_back_scene(
                        archive,
                        scene_data,
                        mesh_inputs,
                        scene=scene,
                        dry_run=False,
                        new_materials=new_materials,
                        face_normals=False,  # flat faces stay flat; Shade Smooth is followed
                        # Better Water finds the game's water by its height to hide it under the water shape.
                        keep_materials=kept_water_materials(archive, scene, resource_folder, scene_data),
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
                        line.strip() for line in visual_result.lines
                        if line.startswith(("WARNING", "skipped", "  of those", "  also applied"))
                    )

                if export_collision:
                    yield 0.45, "Writing collision"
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

                if settings.asset_kind in {"", "scene", "room"}:
                    moved, moved_lines = moved_rooms(archive, scene, resource_folder)
                    modifications.update(moved)
                    report_lines.extend(moved_lines)
                    grass_changes, grass_lines = yield from part(grass_steps(scene), 0.5, 0.65)
                    modifications.update(grass_changes)
                    report_lines.extend(grass_lines)
                    water_changes, water_lines = yield from part(
                        water_steps(
                            scene, archive,
                            bpy.data.collections.get(settings.visual_collection_name or f"{scene}_Visual"),
                        ), 0.65, 0.65,
                    )
                    modifications.update(water_changes)
                    report_lines.extend(water_lines)

                if settings.export_textures:
                    yield 0.65, "Looking for painted textures"
                    texture_changes, texture_lines = painted_texture_modifications(
                        context, archive
                    )
                    modifications.update(texture_changes)
                    report_lines.extend(texture_lines)

                if settings.export_materials:
                    yield 0.8, "Writing materials"
                    material_changes, material_lines = material_modifications(
                        scene, visual_collection_name, resource_folder, settings.normal_green_flip
                    )
                    modifications.update(material_changes)
                    report_lines.extend(material_lines)
        except (OSError, ValueError, RuntimeError, struct.error, zipfile.BadZipFile) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}

        if not modifications:
            self.report({"WARNING"}, "No changed resources to write")
            return {"CANCELLED"}

        yield 0.9, "Saving the mod"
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

        # Warnings first, so the short summaries below always show them.
        report_lines.sort(key=lambda line: not line.startswith("WARNING"))
        for line in report_lines:
            print(f"[2Ship Artist Hub] {line}")
        summary = f"Wrote {len(modifications)} resources to {output_path}"
        if installed is not None:
            summary += f" and installed it into {installed.parent}"
        if report_lines:
            summary += " (" + "; ".join(report_lines[:3])
            summary += ", ...)" if len(report_lines) > 3 else ")"
        warned = any(line.startswith("WARNING") for line in report_lines)
        self.report({"WARNING"} if warned else {"INFO"}, summary)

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
                    menu.layout.label(text=line, icon="ERROR" if line.startswith("WARNING") else "NONE")

            context.window_manager.popup_menu(
                draw,
                title="Export successful" + (", installed" if in_mods else ""),
                icon="CHECKMARK",
            )
        return {"FINISHED"}


CLASSES = (SHIP_SCENEMODDER_OT_export_scene,)
