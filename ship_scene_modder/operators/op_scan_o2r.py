"""Scan an .o2r archive and populate the scene/mesh selector."""

import json
import zipfile

import bpy
from bpy.types import Operator

from ..core.asset_catalog import scan_steps
from ..paths import game_archive
from ..properties import apply_asset_selection
from .loading import Stepped


class SHIP_SCENEMODDER_OT_scan_o2r(Stepped, Operator):
    bl_idname = "ship_scene_modder.scan_o2r"
    bl_label = "Scan .o2r"
    bl_description = "Discover scenes, rooms, objects, and display-list meshes in the archive"
    bl_options = {"REGISTER"}

    def steps(self, context):
        settings = context.scene.ship_scene_modder
        archive_path = game_archive(context)
        if archive_path is None:
            self.report({"ERROR"}, "Choose the game's mm.o2r first")
            return {"CANCELLED"}
        if not archive_path.is_file():
            self.report({"ERROR"}, f"Archive not found: {archive_path}")
            return {"CANCELLED"}

        try:
            yield 0.0, "Opening the game archive", True
            steps = scan_steps(archive_path)
            while True:
                try:
                    yield 0.9 * next(steps), "Looking through the game archive"
                except StopIteration as done:
                    records = done.value
                    break
            yield 0.9, "Listing what's in it"
        except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as exc:
            self.report({"ERROR"}, f"Could not scan .o2r archive: {exc}")
            return {"CANCELLED"}
        settings.asset_items.clear()
        if not records:
            settings.asset_active_index = 0
            settings.target_resource = ""
            settings.target_display_lists = "[]"
            settings.asset_kind = ""
            settings.visual_collection_name = ""
            self.report({"WARNING"}, "No importable scenes, objects, or display lists found")
            return {"CANCELLED"}

        for record in records:
            item = settings.asset_items.add()
            item.label = record["label"]
            item.kind = record["kind"]
            item.group = record["group"]
            item.scope = record["scope"]
            item.target_label = record["target_label"]
            item.display_lists = json.dumps(record["display_lists"])
        settings.asset_category = "ALL"
        default_index = next(
            (index for index, record in enumerate(records) if record["kind"] == "scene"),
            0,
        )
        settings.asset_active_index = default_index
        apply_asset_selection(settings, context)
        counts = {
            kind: sum(record["kind"] == kind for record in records)
            for kind in ("scene", "room", "character", "object", "mesh")
        }
        self.report(
            {"INFO"},
            f"Found {counts['scene']} scenes, {counts['room']} rooms, "
            f"{counts['character']} characters, {counts['object']} objects, "
            f"and {counts['mesh']} display-list meshes",
        )
        return {"FINISHED"}


CLASSES = (SHIP_SCENEMODDER_OT_scan_o2r,)
