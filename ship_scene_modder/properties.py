"""Blender scene settings for the 2Ship Scene Modder extension."""

import json

import bpy
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)
from bpy.types import AddonPreferences, PropertyGroup

from .paths import PACKAGE


def is_full_scene(settings):
    """True when the selected asset is a whole scene (visual + collision)."""
    return (settings.asset_kind or "scene") == "scene" and settings.asset_scope == "scenes/nonmq"


def is_static_import(settings):
    """True for a scene, room, static object or single mesh (anything but a character)."""
    return (settings.asset_kind or "scene") in ("scene", "room", "object", "mesh")


def apply_asset_selection(settings, _context=None):
    if not 0 <= settings.asset_active_index < len(settings.asset_items):
        return
    item = settings.asset_items[settings.asset_active_index]
    display_lists = json.loads(item.display_lists)
    settings.scene_name = item.group
    settings.asset_kind = item.kind
    settings.asset_scope = item.scope
    settings.target_display_lists = item.display_lists
    settings.target_resource = item.target_label
    collection_name = item.group
    if item.kind == "room":
        collection_name += "_" + item.target_label
    elif item.kind == "character" and item.target_label:
        collection_name += "_" + item.target_label.rsplit("/", 1)[-1]
    elif item.kind == "mesh" and display_lists:
        collection_name += "_" + display_lists[0].rsplit("/", 1)[-1]
    settings.visual_collection_name = collection_name + "_Visual"


def _asset_selection_update(settings, context):
    apply_asset_selection(settings, context)


class SHIP_SCENEMODDER_PG_AssetItem(PropertyGroup):
    label: StringProperty()
    kind: StringProperty()
    group: StringProperty()
    scope: StringProperty()
    target_label: StringProperty()
    display_lists: StringProperty()


class SHIP_SCENEMODDER_PG_Settings(PropertyGroup):
    base_o2r: StringProperty(
        name="Base mm.o2r",
        description=(
            "Game archive for this file only. Normally left empty: the archive chosen in the "
            "extension preferences is used"
        ),
        default="",
        subtype="FILE_PATH",
        options={"HIDDEN"},
    )
    output_o2r: StringProperty(
        name="Output Mod",
        description=(
            "Where to write the mod archive. Leave empty to use output/<project name>.o2r "
            "in the project folder"
        ),
        default="",
        subtype="FILE_PATH",
    )
    install_to_mods: BoolProperty(
        name="Install into mods folder",
        description=(
            "After exporting, also copy the mod archive into the 2S2H mods folder so the "
            "game loads it next time it starts"
        ),
        default=True,
    )
    scene_name: StringProperty(
        name="Scene",
        description="Scene resource folder, for example Z2_CLOCKTOWER",
        default="Z2_CLOCKTOWER",
    )
    asset_category: EnumProperty(
        name="Category",
        description="Filter the discovered archive entries by resource category",
        items=(
            ("ALL", "ALL", "Show all discovered entries"),
            ("SCENE", "SCENE", "Show full scenes"),
            ("ROOM", "ROOM", "Show rooms"),
            ("CHARACTER", "CHARACTER", "Show rigged characters (objects with a skeleton)"),
            ("OBJECT", "OBJECT", "Show objects as static, unrigged parts"),
            ("MESH", "MESH", "Show display-list meshes"),
        ),
        default="ALL",
    )
    asset_items: CollectionProperty(type=SHIP_SCENEMODDER_PG_AssetItem)
    asset_active_index: IntProperty(
        name="Selected Asset",
        default=0,
        update=_asset_selection_update,
    )
    target_resource: StringProperty(
        name="Target",
        description="Selected display-list resource or room",
        default="",
    )
    asset_kind: StringProperty(default="", options={"HIDDEN"})
    asset_scope: StringProperty(default="scenes/nonmq", options={"HIDDEN"})
    target_display_lists: StringProperty(default="[]", options={"HIDDEN"})
    visual_collection_name: StringProperty(default="", options={"HIDDEN"})
    export_visual: BoolProperty(
        name="Visual Mesh",
        description="Include visual mesh edits in the exported mod",
        default=True,
    )
    export_collision: BoolProperty(
        name="Collision Mesh",
        description="Include collision mesh edits in the exported mod",
        default=True,
    )
    export_animations: BoolProperty(
        name="Animations",
        description="Write every edited action over the game animation it replaces",
        default=True,
    )
    export_textures: BoolProperty(
        name="Painted Textures",
        description="Write every texture that differs from the game's original as a full-colour replacement",
        default=True,
    )
    export_normal_maps: BoolProperty(
        name="Normal Maps (_nrm)",
        description="Pack images connected to material Normal inputs as paired RGBA32 resources",
        default=False,
    )
    export_material_maps: BoolProperty(
        name="Material Maps (_orm)",
        description="Pack the metal, roughness, glow and occlusion of materials that have a material map",
        default=False,
    )
    normal_green_flip: BoolProperty(
        name="Flip Green Channel",
        description="Invert the green channel of normal maps when exporting. Use it for DirectX-style maps, or if bumps look inside-out in the game",
        default=False,
    )


class SHIP_SCENEMODDER_AddonPreferences(AddonPreferences):
    bl_idname = PACKAGE

    game_archive: StringProperty(
        name="Game archive (mm.o2r)",
        description=(
            "The mm.o2r that 2 Ship 2 Harkinian built from your ROM. It is only read, never changed"
        ),
        default="",
        subtype="FILE_PATH",
    )
    mods_folder: StringProperty(
        name="2S2H mods folder",
        description=(
            "Folder the game loads mods from. Leave empty to use the mods folder next to mm.o2r"
        ),
        default="",
        subtype="DIR_PATH",
    )

    def draw(self, _context):
        layout = self.layout
        layout.prop(self, "game_archive")
        layout.prop(self, "mods_folder")
        layout.label(
            text="The game loads mods from this folder and every folder inside it.",
            icon="INFO",
        )


CLASSES = (
    SHIP_SCENEMODDER_PG_AssetItem,
    SHIP_SCENEMODDER_PG_Settings,
    SHIP_SCENEMODDER_AddonPreferences,
)


def register_scene_properties():
    bpy.types.Scene.ship_scene_modder = PointerProperty(type=SHIP_SCENEMODDER_PG_Settings)


def unregister_scene_properties():
    if hasattr(bpy.types.Scene, "ship_scene_modder"):
        del bpy.types.Scene.ship_scene_modder
