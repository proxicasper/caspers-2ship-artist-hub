"""Blender scene settings for the 2Ship Scene Modder extension."""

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


def asset_collection_name(item):
    """The collection an asset is imported into."""
    name = item.group
    if item.kind == "room":
        name += "_" + item.target_label
    elif item.kind == "character" and item.target_label:
        name += "_" + item.target_label.rsplit("/", 1)[-1]
    elif item.kind == "mesh":
        # The first path in the JSON list; the archive has thousands of meshes, so it isn't parsed.
        first = item.display_lists.split('"', 2)
        if len(first) == 3:
            name += "_" + first[1].rsplit("/", 1)[-1]
    return name + "_Visual"


def apply_asset_selection(settings, _context=None):
    if not 0 <= settings.asset_active_index < len(settings.asset_items):
        return
    item = settings.asset_items[settings.asset_active_index]
    settings.scene_name = item.group
    settings.asset_kind = item.kind
    settings.asset_scope = item.scope
    settings.target_display_lists = item.display_lists
    settings.target_resource = item.target_label
    settings.visual_collection_name = asset_collection_name(item)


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
        name="Output Folder",
        description=(
            "The folder to save the mod in. Leave empty to use the output folder "
            "in the project folder"
        ),
        default="",
        subtype="DIR_PATH",
    )
    output_name: StringProperty(
        name="File Name",
        description=(
            "The mod's file name. .o2r is added for you. Leave empty to use the "
            "name of the .blend file"
        ),
        default="",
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
    export_list_all: BoolProperty(
        name="Show everything in the game",
        description="Also list what you haven't imported into this file yet",
        default=False,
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
    export_materials: BoolProperty(
        name="Materials",
        description=(
            "Export each material's normal, metallic, roughness, occlusion and emission maps. "
            "Needs the Artist Hub build of 2S2H; other builds show the plain textures"
        ),
        default=True,
    )
    normal_green_flip: BoolProperty(
        name="Flip Normal Maps (DirectX)",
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
