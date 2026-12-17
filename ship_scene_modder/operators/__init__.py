"""Blender operators for scene import, export, and collision editing."""

import re

from bpy.props import IntProperty
from bpy.types import Operator

from .op_actors import CLASSES as ACTOR_CLASSES
from .op_export_scene import CLASSES as EXPORT_CLASSES
from .op_expression import CLASSES as EXPRESSION_CLASSES
from .op_material_map import CLASSES as MATERIAL_MAP_CLASSES
from .op_project import CLASSES as PROJECT_CLASSES
from .op_import_scene import CLASSES as IMPORT_CLASSES
from .op_paint import CLASSES as PAINT_CLASSES
from .op_animation import CLASSES as ANIMATION_CLASSES
from .op_moving_bones import CLASSES as MOVING_BONE_CLASSES
from .op_grass import CLASSES as GRASS_CLASSES
from .op_scan_o2r import CLASSES as SCAN_CLASSES


class SHIP_SCENEMODDER_OT_assign_surface_type(Operator):
    bl_idname = "ship_scene_modder.assign_surface_type"
    bl_label = "Assign Collision Surface Type"
    bl_description = "Assign the selected collision faces to a surface-type material"
    bl_options = {"REGISTER", "UNDO"}

    surface_type: IntProperty(name="Surface Type", min=0, default=0)

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj is not None and obj.type == "MESH" and context.mode == "EDIT_MESH"

    def execute(self, context):
        obj = context.active_object
        material_index = next(
            (
                index for index, material in enumerate(obj.data.materials)
                if material is not None
                and re.fullmatch(r"col_type_(\d+)", material.name)
                and int(material.name.rsplit("_", 1)[-1]) == self.surface_type
            ),
            None,
        )
        if material_index is None:
            self.report({"ERROR"}, f"No col_type_{self.surface_type:02d} material on active mesh")
            return {"CANCELLED"}

        import bmesh

        edit_mesh = bmesh.from_edit_mesh(obj.data)
        selected = [face for face in edit_mesh.faces if face.select]
        if not selected:
            self.report({"WARNING"}, "Select one or more collision faces first")
            return {"CANCELLED"}
        for face in selected:
            face.material_index = material_index
        bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
        self.report({"INFO"}, f"Assigned {len(selected)} faces to surface type {self.surface_type}")
        return {"FINISHED"}


CLASSES = (
    SCAN_CLASSES + IMPORT_CLASSES + EXPORT_CLASSES + EXPRESSION_CLASSES + PROJECT_CLASSES + PAINT_CLASSES + ANIMATION_CLASSES + MOVING_BONE_CLASSES
    + MATERIAL_MAP_CLASSES + GRASS_CLASSES + ACTOR_CLASSES
) + (
    SHIP_SCENEMODDER_OT_assign_surface_type,
)