"""Create a mod project folder: the .blend plus its working folders."""

from pathlib import Path

import bpy
from bpy.props import StringProperty
from bpy.types import Operator

from ..paths import PROJECT_FOLDERS


class SHIP_SCENEMODDER_OT_new_project(Operator):
    bl_idname = "ship_scene_modder.new_project"
    bl_label = "Create Project"
    bl_description = (
        "Create a project folder containing this .blend and textures, images and output "
        "folders, and save the .blend there"
    )
    bl_options = {"REGISTER"}

    filepath: StringProperty(subtype="FILE_PATH", options={"SKIP_SAVE"})
    filter_glob: StringProperty(default="*.blend", options={"HIDDEN"})

    def invoke(self, context, _event):
        self.filepath = "MyMod"
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        chosen = Path(bpy.path.abspath(self.filepath))
        name = chosen.stem.strip() or chosen.name.strip()
        if not name:
            self.report({"ERROR"}, "Type a project name in the file name field")
            return {"CANCELLED"}
        project = chosen.parent / name
        blend = project / f"{name}.blend"
        if blend.exists():
            self.report({"ERROR"}, f"{blend} already exists; open it or choose another name")
            return {"CANCELLED"}
        try:
            for folder in PROJECT_FOLDERS:
                (project / folder).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.report({"ERROR"}, f"Could not create the project folder: {exc}")
            return {"CANCELLED"}
        bpy.ops.wm.save_as_mainfile(filepath=str(blend))
        self.report({"INFO"}, f"Project created in {project}")
        return {"FINISHED"}


CLASSES = (SHIP_SCENEMODDER_OT_new_project,)
