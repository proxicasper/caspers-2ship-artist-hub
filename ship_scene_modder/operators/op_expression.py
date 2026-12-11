"""Preview a runtime-swapped texture (eye or mouth expression) on its material.

The game fills texture segments 0x08 (eyes) and 0x09 (mouth) every frame from
expression tables, so the faces only store "draw segment 8". This swaps the
image Blender shows; it does not change what is exported.
"""


import bpy
from bpy.props import EnumProperty
from bpy.types import Operator

from ..core.o2r import open_o2r
from ..paths import game_archive
from .op_import_scene import _decode_scene_textures, _new_image, _texture_key


def expression_material(context):
    obj = context.active_object
    if obj is None or obj.type != "MESH":
        return None
    material = obj.active_material
    if material is None or not material.get("ship_expression_textures"):
        return None
    return material


def _label(path):
    return path.rsplit("/", 1)[-1]


def _expression_items(_self, context):
    material = expression_material(context)
    if material is None:
        return [("", "None", "Select a face material that shows eyes or a mouth")]
    return [
        (path, _label(path), path)
        for path in material["ship_expression_textures"]
    ]


class SHIP_SCENEMODDER_OT_preview_expression(Operator):
    bl_idname = "ship_scene_modder.preview_expression"
    bl_label = "Preview Expression"
    bl_description = (
        "Show another eye or mouth texture on this material. The game swaps these at "
        "runtime; this only changes the preview"
    )
    bl_options = {"REGISTER", "UNDO"}

    texture: EnumProperty(name="Expression", items=_expression_items)

    @classmethod
    def poll(cls, context):
        return expression_material(context) is not None

    def execute(self, context):
        material = expression_material(context)
        if not self.texture:
            return {"CANCELLED"}
        node = next(
            (
                node for node in material.node_tree.nodes
                if node.type == "TEX_IMAGE"
                and not (node.image is not None and node.image.get("ship_normal_for"))
            ),
            None,
        )
        if node is None:
            self.report({"ERROR"}, "This material has no image to swap")
            return {"CANCELLED"}
        source = {
            "texture_path": self.texture,
            "palette_path": material.get("ship_palette_path") or None,
            "palette_index": int(material.get("ship_palette_index", 0)),
            "png": _label(self.texture),
        }
        image = next(
            (
                image for image in bpy.data.images
                if image.get("ship_texture_path") == self.texture
                and image.get("ship_palette_path", "") == (source["palette_path"] or "")
            ),
            None,
        )
        if image is None:
            archive_path = game_archive(context)
            try:
                with open_o2r(archive_path) as archive:
                    decoded = _decode_scene_textures(archive, [source])
            except (OSError, ValueError) as exc:
                self.report({"ERROR"}, f"Could not read {_label(self.texture)}: {exc}")
                return {"CANCELLED"}
            width, height, rgba = decoded[_texture_key(source)]
            image = _new_image(_label(self.texture), self.texture, width, height, rgba)
            image["ship_palette_path"] = source["palette_path"] or ""
        node.image = image
        material["ship_preview_texture"] = self.texture
        self.report({"INFO"}, f"Previewing {_label(self.texture)}")
        return {"FINISHED"}


CLASSES = (SHIP_SCENEMODDER_OT_preview_expression,)
