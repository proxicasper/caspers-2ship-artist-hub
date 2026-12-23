"""Compact 2Ship Artist Hub panel in the 3D Viewport sidebar."""

import textwrap

import bpy
from bpy.types import Panel, UIList

from ..core.col_codec import MAX_VERTICES
from ..operators.loading import busy, draw_any_loading, draw_loading
from ..operators.op_export_scene import collision_vertex_count
from ..operators.op_expression import expression_material
from ..operators.op_import_scene import import_progress
from ..operators.op_material_map import CHANNELS, channel_image, has_material_map, principled
from ..operators.op_paint import normal_map_label, normal_map_material
from ..operators.op_animation import animation_target, character_armature
from ..operators.op_actors import draw_things
from ..operators.op_grass import draw_grass, grass_area
from ..operators.op_surface import draw_surface, is_collision
from ..operators.op_water import draw_water
from ..operators.op_moving_bones import draw_bone_toggle, draw_resting_pose
from ..paths import mods_folder, output_archive, preferences, project_folder
from ..properties import asset_collection_name, is_full_scene, is_static_import


def _draw_labeled_property(layout, settings, property_name: str, label: str):
    column = layout.column(align=True)
    column.label(text=label)
    column.prop(settings, property_name, text="")


def _draw_wrapped_text(layout, context, text: str):
    region_width = context.region.width if context.region else 260
    # Region width is in pixels; characters and box margins grow with the UI scale.
    preferences = getattr(context, "preferences", None)
    scale = getattr(getattr(preferences, "system", None), "ui_scale", 0.0) or 1.0
    wrap_width = max(18, int((region_width - 40 * scale) / (6.5 * scale)))
    column = layout.column(align=True)
    column.scale_y = 0.7
    for line in textwrap.wrap(text, width=wrap_width, break_long_words=True):
        column.label(text=line)


def _draw_material_map(layout, material):
    """Metallic, roughness, emission and occlusion of the active material."""
    shader = principled(material)
    if shader is None:
        return
    if not has_material_map(material):
        layout.operator(
            "ship_scene_modder.add_material_map",
            text=f"Add Material Map: {normal_map_label(material)}",
            icon="SHADING_RENDERED",
        )
        return
    box = layout.box()
    header = box.row()
    header.label(text=f"Material Map: {normal_map_label(material)}", icon="SHADING_RENDERED")
    header.operator("ship_scene_modder.remove_material_map", text="", icon="X")
    for channel, (label, socket_name, _text) in CHANNELS.items():
        row = box.row(align=True)
        image = channel_image(material, channel)
        socket = shader.inputs[socket_name] if socket_name else None
        if channel == "glow":  # a colour (or image), then how strong it is
            if image is not None:
                row.label(text=f"{label}: {image.name}", icon="IMAGE_DATA")
            elif socket.links:
                row.label(text=f"{label}: from nodes", icon="NODETREE")
            else:
                row.prop(socket, "default_value", text=label)
                row.operator(
                    "ship_scene_modder.paint_material_channel", text="", icon="TPAINT_HLT"
                ).channel = channel
            strength = shader.inputs["Emission Strength"]
            if not strength.links:
                box.row().prop(strength, "default_value", text="Emission Strength")
            continue
        if image is not None:
            row.label(text=f"{label}: {image.name}", icon="IMAGE_DATA")
            continue
        if socket is not None and socket.links:
            row.label(text=f"{label}: from nodes", icon="NODETREE")
            continue
        if socket is not None:
            row.prop(socket, "default_value", text=label, slider=True)
        else:
            row.label(text=f"{label}: none")
        row.operator(
            "ship_scene_modder.paint_material_channel", text="", icon="TPAINT_HLT"
        ).channel = channel


class SHIP_SCENEMODDER_UL_assets(UIList):
    bl_idname = "SHIP_SCENEMODDER_UL_assets"

    def draw_item(
        self, _context, layout, _data, item, _icon, _active_data, _active_propname, _index
    ):
        layout.label(text=item.label, icon="NONE")

    def draw_filter(self, _context, layout):
        layout.prop(self, "filter_name", text="", icon="VIEWZOOM")

    def filter_items(self, context, data, property_name):
        items = getattr(data, property_name)
        flags = bpy.types.UI_UL_list.filter_items_by_name(
            self.filter_name,
            self.bitflag_filter_item,
            items,
            "label",
        )
        if not flags:
            flags = [self.bitflag_filter_item] * len(items)

        category = context.scene.ship_scene_modder.asset_category
        if category != "ALL":
            for index, item in enumerate(items):
                if item.kind.upper() != category:
                    flags[index] &= ~self.bitflag_filter_item
        return flags, []


class SHIP_SCENEMODDER_UL_export_targets(UIList):
    """The same assets, for choosing what an export replaces: the ones in this file unless asked for all."""

    def draw_item(self, _context, layout, _data, item, _icon, _active_data, _active_property):
        imported = bpy.data.collections.get(asset_collection_name(item)) is not None
        layout.label(text=item.label, icon="CHECKMARK" if imported else "BLANK1")

    def draw_filter(self, _context, layout):
        layout.prop(self, "filter_name", text="", icon="VIEWZOOM")

    def filter_items(self, context, data, property_name):
        items = getattr(data, property_name)
        flags = bpy.types.UI_UL_list.filter_items_by_name(
            self.filter_name, self.bitflag_filter_item, items, "label"
        ) or [self.bitflag_filter_item] * len(items)
        if not context.scene.ship_scene_modder.export_list_all:
            imported = {collection.name for collection in bpy.data.collections}
            for index, item in enumerate(items):
                if flags[index] and asset_collection_name(item) not in imported:
                    flags[index] &= ~self.bitflag_filter_item
        return flags, []


def _draw_export_target(layout, context, settings):
    """What the export replaces in the game."""
    name = settings.target_resource.rpartition("/")[2] or settings.scene_name
    if settings.asset_kind in ("room", "mesh") and settings.scene_name:
        name = f"{settings.scene_name}: {name}"
    layout.label(text="Replaces in the game:")
    imported = bpy.data.collections.get(
        settings.visual_collection_name or f"{settings.scene_name.strip()}_Visual"
    )
    row = layout.row()
    row.alert = imported is None
    row.label(text=name, icon="RIGHTARROW_THIN" if imported is not None else "ERROR")
    if settings.asset_items:
        layout.template_list(
            "SHIP_SCENEMODDER_UL_export_targets",
            "ship_scene_modder_export_targets",
            settings,
            "asset_items",
            settings,
            "asset_active_index",
            rows=3,
            maxrows=7,
        )
        layout.prop(settings, "export_list_all")
    else:
        _draw_wrapped_text(layout, context, "Scan the archive to choose from a list.")
    if imported is None:
        _draw_wrapped_text(
            layout,
            context,
            "This isn't in your file yet. Import it first, then edit it or build your own model "
            "in its place.",
        )


class VIEW3D_PT_ship_scene_modder(Panel):
    bl_label = "Casper's 2Ship Artist Hub"
    bl_idname = "VIEW3D_PT_ship_scene_modder"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "2Ship Artist Hub"

    def draw(self, context):
        layout = self.layout
        settings = context.scene.ship_scene_modder
        draw_any_loading(layout)

        project_box = layout.box()
        project = project_folder()
        if project is None:
            project_box.label(text="Project", icon="FILE_FOLDER")
            _draw_wrapped_text(
                project_box,
                context,
                "Keep each mod in its own project folder (the .blend plus textures, "
                "images and output folders).",
            )
            project_box.operator(
                "ship_scene_modder.new_project", text="New Project...", icon="NEWFOLDER"
            )
        else:
            project_box.label(text=f"Project: {project.name}", icon="FILE_FOLDER")

        game = layout.box()
        game.label(text="Game", icon="FILE_ARCHIVE")
        prefs = preferences(context)
        if prefs is not None:
            _draw_labeled_property(game, prefs, "game_archive", "Game archive (mm.o2r)")
        else:
            _draw_labeled_property(game, settings, "base_o2r", "Game archive (mm.o2r)")
        mods = mods_folder(context)
        if mods is not None:
            game.label(text=f"Mods folder: {mods}", icon="CHECKMARK")
        else:
            row = game.row()
            row.alert = True
            row.label(text="Mods folder not found", icon="ERROR")
            if prefs is not None:
                _draw_labeled_property(game, prefs, "mods_folder", "2S2H mods folder")

        paths = layout.box()
        paths.label(text="Assets", icon="VIEWZOOM")
        paths.operator("ship_scene_modder.scan_o2r", text="Scan .o2r", icon="VIEWZOOM")
        draw_loading(paths, "ship_scene_modder.scan_o2r")

        paths.label(text="Asset Category")
        paths.row(align=True).prop(settings, "asset_category", expand=True)
        if settings.asset_items:
            paths.template_list(
                "SHIP_SCENEMODDER_UL_assets",
                "ship_scene_modder_assets",
                settings,
                "asset_items",
                settings,
                "asset_active_index",
                rows=7,
                maxrows=7,
            )
        else:
            _draw_wrapped_text(
                paths, context, "Scan the archive to discover scenes, rooms, objects, and meshes."
            )

        imports = layout.box()
        imports.label(text="Import", icon="IMPORT")
        _draw_labeled_property(imports, settings, "scene_name", "Scene / Object")
        if settings.target_resource:
            folder, _slash, name = settings.target_resource.rpartition("/")
            selected = imports.column(align=True)
            selected.label(text=name, icon="RIGHTARROW_THIN")
            if folder:
                selected.label(text=f"in {folder}")
        kind = settings.asset_kind or "scene"
        if kind == "character":
            import_text = "Import Character"
        elif kind == "scene" and settings.asset_scope == "scenes/nonmq":
            import_text = "Import Scene + Collision"
        else:
            import_text = "Import Object"
        imports.operator(
            "ship_scene_modder.import_scene",
            text=import_text,
            icon="FILE_REFRESH",
        )
        progress = import_progress()
        if progress is not None:
            imports.progress(factor=progress["factor"], type="BAR", text=progress["label"])
            imports.label(text="Press Esc to cancel", icon="INFO")

        material = expression_material(context)
        if material is not None:
            faces = layout.box()
            faces.label(text="Expression Preview", icon="HIDE_OFF")
            current = material.get("ship_preview_texture") or material.get(
                "ship_texture_path", ""
            )
            faces.operator_menu_enum(
                "ship_scene_modder.preview_expression",
                "texture",
                text=current.rsplit("/", 1)[-1] or "Choose",
            )
            _draw_wrapped_text(
                faces,
                context,
                "The game swaps these textures at runtime; all of them share this "
                "material's UVs.",
            )

        if bpy.data.collections.get(settings.visual_collection_name) is not None:
            paint = layout.box()
            paint.label(text="Textures", icon="BRUSH_DATA")
            paint.operator("ship_scene_modder.export_paint_textures", icon="EXPORT")
            draw_loading(paint, "ship_scene_modder.export_paint_textures")
            row = paint.row(align=True)
            row.operator("ship_scene_modder.reload_paint_textures", icon="FILE_REFRESH")
            row.operator("ship_scene_modder.open_textures_folder", text="", icon="FILE_FOLDER")
            if settings.asset_kind == "character" or is_static_import(settings):
                paint.operator(
                    "ship_scene_modder.new_image_material", icon="MATERIAL"
                )
            material = normal_map_material(context)
            if material is not None:
                paint.operator(
                    "ship_scene_modder.add_normal_map",
                    text=f"Add Normal Map: {normal_map_label(material)}",
                    icon="NORMALS_FACE",
                )
                _draw_material_map(paint, material)
            else:
                paint.label(text="Select a textured part to add a normal or material map", icon="INFO")

        armature = character_armature(context)
        if armature is not None:
            bones_box = layout.box()
            bones_box.label(text="Bones", icon="BONE_DATA")
            if context.object == armature and context.active_bone is not None:
                draw_bone_toggle(bones_box, context)
            else:
                _draw_wrapped_text(
                    bones_box,
                    context,
                    "Select a bone you added to choose whether it moves in the game "
                    "(new bone) or only helps with rigging.",
                )
            if context.object == armature:
                draw_resting_pose(bones_box, context)
            motion = layout.box()
            motion.label(text="Animation", icon="ARMATURE_DATA")
            action = armature.animation_data.action if armature.animation_data else None
            row = motion.row(align=True)
            row.operator(
                "ship_scene_modder.load_animation",
                text=action.name if action is not None else "Load Animation...",
                icon="PLAY",
            )
            row.operator("ship_scene_modder.clear_animation", text="", icon="LOOP_BACK")
            if action is not None:
                target = animation_target(action)
                row = motion.row(align=True)
                row.alert = not target
                row.label(text="Replaces:")
                row.operator(
                    "ship_scene_modder.animation_target",
                    text=target.rsplit("/", 1)[-1] if target else "Choose...",
                    icon="FILE_REFRESH",
                )
                row = motion.row(align=True)
                row.operator(
                    "ship_scene_modder.raise_animation", text="Raise / Lower...", icon="SORT_DESC"
                )
                row.operator("ship_scene_modder.mirror_pose", text="Mirror Pose...", icon="MOD_MIRROR")
                _draw_wrapped_text(
                    motion,
                    context,
                    "Press Space to play. Rotate bones (only the root bone can move) and "
                    "export to replace this animation in the game. The mesh itself is "
                    "always exported in its T-pose.",
                )

        if settings.asset_kind in ("", "scene", "room"):
            area = grass_area(context)
            if area is not None:
                draw_things(layout, area.ship_grass.scene, area.ship_grass.folder)
            else:
                draw_things(layout, settings.scene_name.strip(), settings.asset_scope)
            draw_grass(layout, context)
            draw_water(layout, context)

        exports = layout.box()
        exports.label(text="Export", icon="EXPORT")
        _draw_export_target(exports, context, settings)
        _draw_labeled_property(exports, settings, "output_o2r", "Output Folder (optional)")
        _draw_labeled_property(exports, settings, "output_name", "File Name (optional)")
        default_output = output_archive(context)
        if default_output is not None:
            exports.label(text=f"Saves as {default_output.name}", icon="FILE")
        else:
            _draw_wrapped_text(
                exports, context, "Create a project, or choose a folder and a file name, to export."
            )
        exports.prop(settings, "install_to_mods")
        full_scene = is_full_scene(settings)
        static = is_static_import(settings)
        character = settings.asset_kind == "character"
        if character:
            _draw_wrapped_text(
                exports,
                context,
                "Character export writes the edited parts and animations. Joints can move "
                "(longer or shorter bones) and helper bones can be added; keep the game's own bones.",
            )
        elif not full_scene:
            _draw_wrapped_text(
                exports,
                context,
                "Exports this part's visual edits. Collision is only exported with a full scene.",
            )
        visual_row = exports.row()
        visual_row.enabled = static or character
        visual_row.prop(settings, "export_visual")
        collision_row = exports.row()
        collision_row.enabled = full_scene
        collision_row.prop(settings, "export_collision")
        animation_row = exports.row()
        animation_row.enabled = character
        animation_row.prop(settings, "export_animations")
        exports.prop(settings, "export_textures")
        exports.prop(settings, "export_materials")
        flip_row = exports.row()
        flip_row.enabled = settings.export_materials
        flip_row.prop(settings, "normal_green_flip")

        if settings.export_collision and full_scene:
            try:
                count = collision_vertex_count(context, settings.scene_name.strip())
                row = exports.row()
                row.alert = count > MAX_VERTICES
                row.label(
                    text=f"Collision vertices: {count:,} / {MAX_VERTICES:,}",
                    icon="ERROR" if count > MAX_VERTICES else "MESH_DATA",
                )
            except (RuntimeError, ValueError):
                exports.label(text="Collision collection not ready", icon="INFO")

        if busy("ship_scene_modder.export_scene"):
            draw_loading(exports, "ship_scene_modder.export_scene")  # in the button's place
        else:
            exports.operator(
                "ship_scene_modder.export_scene",
                text="Export Mod (.o2r)",
                icon="PACKAGE",
            )

        ready = full_scene and bpy.data.collections.get(f"{settings.scene_name.strip()}_Collision")
        if ready or is_collision(context.active_object):
            collision = layout.box()
            collision.label(text="Collision", icon="MOD_PHYSICS")
            if ready:
                collision.operator("ship_scene_modder.match_collision", icon="SNAP_FACE")
                draw_loading(collision, "ship_scene_modder.match_collision")
                _draw_wrapped_text(
                    collision,
                    context,
                    "Reshape the scene first. The collision then follows it where you changed it.",
                )
                collision.separator()
            draw_surface(collision, context, _draw_wrapped_text)


CLASSES = (SHIP_SCENEMODDER_UL_assets, SHIP_SCENEMODDER_UL_export_targets, VIEW3D_PT_ship_scene_modder)
