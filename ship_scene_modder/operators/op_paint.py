"""Round-trip an imported asset's textures through PNG files for painting.

Export writes each texture (and every eye/mouth variant) to the project's
``textures/<asset>/`` folder and points Blender at those files. After the
files are edited in any paint program, Reload picks the changes up. The
mod export then writes every image that differs from the game's original as
a full-colour replacement at the original resource path.
"""

import shutil
from pathlib import Path

import bpy
import numpy
from bpy.props import BoolProperty, StringProperty
from bpy.types import Operator

from ..core.o2r import open_o2r
from ..core.tex_codec import encode_replacement_texture, write_png_rgba
from ..paths import game_archive, project_folder, project_subfolder
from ..properties import is_static_import
from .loading import Stepped
from .op_export_character import is_new_image_material, material_image
from .op_import_scene import _decode_scene_textures, _new_image, _texture_key


def _basename(path):
    return path.rsplit("/", 1)[-1]


def image_rgba(image):
    """An image's pixels as top-down 8-bit RGBA bytes."""
    width, height = int(image.size[0]), int(image.size[1])
    if width <= 0 or height <= 0:
        raise ValueError(f"Image {image.name!r} has no pixels; is its file missing?")
    pixels = numpy.empty(width * height * image.channels, dtype=numpy.float32)
    image.pixels.foreach_get(pixels)
    pixels = pixels.reshape(height, width, image.channels)[::-1]
    if image.channels == 1:
        pixels = numpy.repeat(pixels, 3, axis=2)
    if pixels.shape[2] == 3:
        pixels = numpy.concatenate((pixels, numpy.ones((height, width, 1), numpy.float32)), axis=2)
    elif pixels.shape[2] != 4:
        raise ValueError(f"Image {image.name!r} must be grey, RGB or RGBA")
    rgba = numpy.rint(numpy.clip(pixels, 0.0, 1.0) * 255.0).astype(numpy.uint8)
    return width, height, rgba.tobytes()


def _source(texture_path, material):
    return {
        "texture_path": texture_path,
        "palette_path": material.get("ship_palette_path") or None,
        "palette_index": int(material.get("ship_palette_index", 0)),
        "png": _basename(texture_path),
    }


def _find_image(source):
    for image in bpy.data.images:
        if (
            image.get("ship_texture_path") == source["texture_path"]
            and (image.get("ship_palette_path") or None) == source["palette_path"]
            and int(image.get("ship_palette_index", 0)) == source["palette_index"]
        ):
            return image
    return None


def _tag(image, source):
    image["ship_texture_path"] = source["texture_path"]
    image["ship_palette_path"] = source["palette_path"] or ""
    image["ship_palette_index"] = source["palette_index"]


def asset_textures(context, archive=None):
    """``[(source, image)]`` for every texture of the imported asset.

    Expression variants that have no image yet are decoded from ``archive``
    when one is given, and skipped otherwise.
    """
    settings = context.scene.ship_scene_modder
    collection = bpy.data.collections.get(settings.visual_collection_name)
    if collection is None:
        raise ValueError("Import an asset first")
    found = {}
    missing = []
    for obj in collection.all_objects:
        if obj.type != "MESH":
            continue
        for material in obj.data.materials:
            if material is None or not material.use_nodes:
                continue
            image = next(
                (
                    node.image for node in material.node_tree.nodes
                    if node.type == "TEX_IMAGE" and node.image is not None
                    and not node.image.get("ship_normal_for")
                ),
                None,
            )
            texture_path = material.get("ship_texture_path")
            if texture_path:
                source = _source(texture_path, material)
                shown = image if image is not None and image.get("ship_texture_path") == texture_path else None
                found.setdefault(_texture_key(source), (source, shown))
            for variant in material.get("ship_expression_textures", []):
                source = _source(variant, material)
                found.setdefault(_texture_key(source), (source, None))
    result = []
    for key, (source, image) in found.items():
        image = image or _find_image(source)
        if image is None:
            missing.append(source)
        else:
            _tag(image, source)
            result.append((source, image))
    if missing and archive is not None:
        decoded = _decode_scene_textures(archive, missing)
        for source in missing:
            width, height, rgba = decoded[_texture_key(source)]
            image = _new_image(source["png"], source["texture_path"], width, height, rgba)
            image.use_fake_user = True
            _tag(image, source)
            result.append((source, image))
    return result


def _file_names(entries):
    """PNG names: the texture name, plus the palette when one texture has several."""
    palettes = {}
    for source, _image in entries:
        palettes.setdefault(source["texture_path"], set()).add(_texture_key(source))
    names = {}
    for source, _image in entries:
        name = _basename(source["texture_path"])
        if len(palettes[source["texture_path"]]) > 1:
            name += "__" + _basename(source["palette_path"] or "nopalette")
            if source["palette_index"]:
                name += f"_{source['palette_index']}"
        names[_texture_key(source)] = name + ".png"
    return names


def textures_folder(context):
    folder = project_subfolder("textures")
    if folder is None:
        return None
    name = context.scene.ship_scene_modder.visual_collection_name.removesuffix("_Visual")
    return folder / name


def _use_file(image, path):
    """Point everything using ``image`` at the PNG on disk instead."""
    loaded = bpy.data.images.load(str(path), check_existing=True)
    if loaded is image:
        return image
    for key in ("ship_texture_path", "ship_palette_path", "ship_palette_index"):
        loaded[key] = image[key]
    loaded.use_fake_user = image.use_fake_user
    name = image.name
    image.user_remap(loaded)
    bpy.data.images.remove(image)
    loaded.name = name
    try:
        loaded.filepath = bpy.path.relpath(str(path))
    except ValueError:
        pass
    return loaded


class SHIP_SCENEMODDER_OT_export_paint_textures(Stepped, Operator):
    bl_idname = "ship_scene_modder.export_paint_textures"
    bl_label = "Export Textures for Painting"
    bl_description = (
        "Save every texture of the imported asset, including all eye and mouth "
        "variants, as PNG files in the project's textures folder"
    )
    bl_options = {"REGISTER", "UNDO"}

    overwrite: BoolProperty(
        name="Overwrite Existing PNGs",
        description="Replace PNGs already in the textures folder. Off keeps your painted files",
        default=False,
    )

    def steps(self, context):
        folder = textures_folder(context)
        if folder is None:
            self.report({"ERROR"}, "Save the .blend in a project folder first (New Project)")
            return {"CANCELLED"}
        yield 0.0, "Reading the game's textures", True
        try:
            with open_o2r(game_archive(context)) as archive:
                entries = asset_textures(context, archive)
        except (OSError, ValueError, TypeError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        folder.mkdir(parents=True, exist_ok=True)
        names = _file_names(entries)
        written = kept = 0
        for index, (source, image) in enumerate(entries):
            yield 0.2 + 0.8 * index / len(entries), f"Saving texture {index + 1} of {len(entries)}"
            path = folder / names[_texture_key(source)]
            if path.exists() and not self.overwrite:
                kept += 1
            else:
                width, height, rgba = image_rgba(image)
                write_png_rgba(str(path), width, height, rgba)
                written += 1
            _use_file(image, path)
        message = f"Saved {written} PNGs to {folder}"
        if kept:
            message += f"; kept {kept} that were already there"
        self.report({"INFO"}, message)
        return {"FINISHED"}


class SHIP_SCENEMODDER_OT_reload_paint_textures(Operator):
    bl_idname = "ship_scene_modder.reload_paint_textures"
    bl_label = "Reload Textures"
    bl_description = "Reload the asset's PNG files after editing them in another program"
    bl_options = {"REGISTER"}

    def execute(self, context):
        try:
            entries = asset_textures(context)
        except ValueError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        reloaded = 0
        unsaved = []
        missing = []
        images = [image for _source, image in entries]
        images += [
            image for image in bpy.data.images
            if image.get("ship_normal_for") and image.users and image not in images
        ]
        images += [
            image for image in _material_images(context) if image not in images
        ]
        for image in images:
            if image.packed_file is not None or not image.filepath:
                continue
            if image.is_dirty:
                unsaved.append(image.name)
                continue
            if not Path(bpy.path.abspath(image.filepath)).is_file():
                missing.append(image.name)
                continue
            image.reload()
            reloaded += 1
        if reloaded == 0 and not unsaved and not missing:
            self.report({"WARNING"}, "No texture files yet: use Export Textures for Painting first")
            return {"CANCELLED"}
        message = f"Reloaded {reloaded} textures"
        if unsaved:
            message += (
                f"; skipped {len(unsaved)} painted in Blender but not saved "
                "(Image > Save in the Image Editor, or they would be lost)"
            )
        if missing:
            message += f"; {len(missing)} files are missing: " + ", ".join(missing[:3])
        self.report({"WARNING"} if unsaved or missing else {"INFO"}, message)
        return {"FINISHED"}


# Images made by the hub to go with a texture (normal maps, and the channels of material maps)
# carry a "ship_normal_for" property, so they are never mistaken for the texture itself.
FLAT_NORMAL = bytes((128, 128, 255, 255))


def normal_map_material(context):
    obj = context.active_object
    if obj is None or obj.type != "MESH":
        return None
    material = obj.active_material
    if material is None or not material.use_nodes:
        return None
    if material.get("ship_texture_path"):
        return material
    if is_new_image_material(material) and material_image(material) is not None:
        return material
    return None


def normal_map_label(material):
    """Short name of the texture a material's normal map belongs to."""
    if material.get("ship_texture_path"):
        return _basename(material["ship_texture_path"])
    image = material_image(material)
    return image.name if image is not None else material.name


def map_target(context, material):
    """Where a map painted for a material's texture goes: (folder, texture path, (width, height))."""
    new_material = not material.get("ship_texture_path")
    folder = project_subfolder("images") if new_material else textures_folder(context)
    if folder is None:
        raise ValueError("Save the .blend in a project folder first (New Project)")
    # A new material's maps are saved next to its own image and named after it.
    texture_path = Path(material_image(material).name).stem if new_material else material["ship_texture_path"]
    diffuse = material_image(material)
    if diffuse is None or diffuse.get("ship_normal_for"):
        diffuse = None
    width, height = (int(diffuse.size[0]), int(diffuse.size[1])) if diffuse else (0, 0)
    if width <= 0 or height <= 0:
        width, height = (int(v) for v in material.get("ship_texture_size", (32, 32)))
    folder.mkdir(parents=True, exist_ok=True)
    return folder, texture_path, (width, height)


def map_notes(material, suffix):
    """Reasons the game won't (always) show a map on this material; suffix is `_nrm`, `_orm` or `_glow`."""
    notes = []
    if suffix != "_glow" and material.get("ship_texture_path") and material.get("ship_uses_vertex_colors", True):
        notes.append("this surface has its lighting baked in, so normal, metal and roughness maps don't show on it")
    if int(material.get("ship_segment", -1)) >= 0:
        notes.append("it only shows with the default expression")
    return notes


class SHIP_SCENEMODDER_OT_add_normal_map(Operator):
    bl_idname = "ship_scene_modder.add_normal_map"
    bl_label = "Add Normal Map"
    bl_description = (
        "Give the active material a normal map: creates a flat <texture>_nrm.png in the "
        "textures folder (or uses the one already there) and connects it"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return normal_map_material(context) is not None

    def execute(self, context):
        material = normal_map_material(context)
        tree = material.node_tree
        shader = next((node for node in tree.nodes if node.type == "BSDF_PRINCIPLED"), None)
        if shader is None:
            self.report({"ERROR"}, "This material has no Principled BSDF")
            return {"CANCELLED"}
        try:
            folder, texture_path, (width, height) = map_target(context, material)
        except ValueError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        path = folder / f"{_basename(texture_path)}_nrm.png"
        if not path.exists():
            write_png_rgba(str(path), width, height, FLAT_NORMAL * (width * height))
        image = bpy.data.images.load(str(path), check_existing=True)
        image.colorspace_settings.name = "Non-Color"
        image["ship_normal_for"] = texture_path
        try:
            image.filepath = bpy.path.relpath(str(path))
        except ValueError:
            pass

        normal_input = shader.inputs["Normal"]
        normal_node = next(
            (link.from_node for link in normal_input.links if link.from_node.type == "NORMAL_MAP"),
            None,
        )
        if normal_node is None:
            normal_node = tree.nodes.new("ShaderNodeNormalMap")
            normal_node.location = (shader.location.x - 250, shader.location.y - 350)
            tree.links.new(normal_node.outputs["Normal"], normal_input)
        image_node = next(
            (
                link.from_node for link in normal_node.inputs["Color"].links
                if link.from_node.type == "TEX_IMAGE"
            ),
            None,
        )
        if image_node is None:
            image_node = tree.nodes.new("ShaderNodeTexImage")
            image_node.location = (normal_node.location.x - 300, normal_node.location.y)
            tree.links.new(image_node.outputs["Color"], normal_node.inputs["Color"])
        image_node.image = image
        context.scene.ship_scene_modder.export_materials = True

        notes = map_notes(material, "_nrm")
        message = f"Normal map {path.name} connected"
        if notes:
            message += "; note: " + "; ".join(notes)
        self.report({"WARNING"} if notes else {"INFO"}, message)
        return {"FINISHED"}


def _tree_images(tree, seen):
    """Every image a node tree uses, also inside its groups."""
    seen.add(tree.as_pointer())
    for node in tree.nodes:
        if node.type == "TEX_IMAGE" and node.image is not None:
            yield node.image
        elif node.type == "GROUP" and node.node_tree is not None and node.node_tree.as_pointer() not in seen:
            yield from _tree_images(node.node_tree, seen)


def _material_images(context):
    collection = bpy.data.collections.get(context.scene.ship_scene_modder.visual_collection_name)
    if collection is None:
        return []
    images = []
    for obj in collection.all_objects:
        if obj.type != "MESH":
            continue
        for material in obj.data.materials:
            if material is None or material.node_tree is None:
                continue
            for image in _tree_images(material.node_tree, set()):
                if image not in images:
                    images.append(image)
    return images


def _character_part(context):
    obj = context.active_object
    if obj is None or obj.type != "MESH" or "ship_own_limb" not in obj:
        return None
    return obj


def _new_material_target(context):
    """The active object if new image materials can be exported from it: a character part,
    a new mesh on a character (such as one for a new moving bone), or a mesh in an imported
    scene, room, static object or single mesh."""
    obj = _character_part(context)
    if obj is not None:
        return obj
    obj = context.active_object
    settings = context.scene.ship_scene_modder
    if (
        obj is None
        or obj.type != "MESH"
        or not (is_static_import(settings) or settings.asset_kind == "character")
    ):
        return None
    collection = bpy.data.collections.get(settings.visual_collection_name)
    if collection is None or obj.name not in collection.all_objects:
        return None
    return obj


class SHIP_SCENEMODDER_OT_new_image_material(Operator):
    bl_idname = "ship_scene_modder.new_image_material"
    bl_label = "New Image Material"
    bl_description = (
        "Make a new material from an image and add it to the active character part or "
        "scene, room or object mesh. In Edit Mode it is assigned to the selected faces. The image is copied "
        "into the project's images folder"
    )
    bl_options = {"REGISTER", "UNDO"}

    filepath: StringProperty(subtype="FILE_PATH")
    filter_image: BoolProperty(default=True, options={"HIDDEN", "SKIP_SAVE"})
    filter_folder: BoolProperty(default=True, options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return _new_material_target(context) is not None

    def invoke(self, context, _event):
        images = project_subfolder("images")
        if images is not None and not self.filepath:
            self.filepath = str(images) + "/"
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        obj = _new_material_target(context)
        source = Path(bpy.path.abspath(self.filepath))
        if not source.is_file():
            self.report({"ERROR"}, "Choose an image file")
            return {"CANCELLED"}
        project = project_folder()
        path = source
        if project is not None and project.resolve() not in source.resolve().parents:
            folder = project / "images"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / source.name
            if not path.exists():
                shutil.copyfile(source, path)
        try:
            image = bpy.data.images.load(str(path), check_existing=True)
        except RuntimeError as exc:
            self.report({"ERROR"}, f"Could not load {path.name}: {exc}")
            return {"CANCELLED"}
        if project is not None:
            try:
                image.filepath = bpy.path.relpath(str(path))
            except ValueError:
                pass

        material = bpy.data.materials.new(path.stem)
        material.use_nodes = True
        tree = material.node_tree
        shader = next(node for node in tree.nodes if node.type == "BSDF_PRINCIPLED")
        texture = tree.nodes.new("ShaderNodeTexImage")
        texture.image = image
        texture.interpolation = "Closest"
        texture.location = (shader.location.x - 350, shader.location.y)
        tree.links.new(texture.outputs["Color"], shader.inputs["Base Color"])
        material.surface_render_method = "DITHERED"
        material.use_backface_culling = True

        obj.data.materials.append(material)
        if context.mode == "EDIT_MESH":
            obj.active_material_index = len(obj.data.materials) - 1
            bpy.ops.object.material_slot_assign()
            self.report({"INFO"}, f"{material.name} assigned to the selected faces")
        else:
            self.report(
                {"INFO"},
                f"{material.name} added; select faces in Edit Mode and click Assign in the "
                "Material panel",
            )
        return {"FINISHED"}


class SHIP_SCENEMODDER_OT_open_textures_folder(Operator):
    bl_idname = "ship_scene_modder.open_textures_folder"
    bl_label = "Open Textures Folder"
    bl_description = "Open this asset's textures folder in the file manager"
    bl_options = {"REGISTER"}

    def execute(self, context):
        folder = textures_folder(context)
        if folder is None or not folder.is_dir():
            self.report({"ERROR"}, "No textures folder yet: use Export Textures for Painting first")
            return {"CANCELLED"}
        bpy.ops.wm.path_open(filepath=str(folder))
        return {"FINISHED"}


def _with_base_color_images(context, entries):
    """The entries, with your own image in place of the game's where a material's Base Color uses one."""
    collection = bpy.data.collections.get(context.scene.ship_scene_modder.visual_collection_name)
    found = {_texture_key(source): (source, image) for source, image in entries}
    for material in {
        slot.material for obj in collection.all_objects if obj.type == "MESH" for slot in obj.material_slots
        if slot.material is not None and slot.material.get("ship_texture_path")
    }:
        image = material_image(material)
        if image is None or image.get("ship_normal_for"):
            continue
        source = _source(material["ship_texture_path"], material)
        shown = image.get("ship_texture_path")
        if shown == source["texture_path"] or shown in material.get("ship_expression_textures", []):
            continue
        found[_texture_key(source)] = (source, image)
    return list(found.values())


def painted_texture_modifications(context, archive):
    """Replacement texture resources for every image that differs from the game's, painted or your own.

    Returns ``(resources, report_lines)``.
    """
    if bpy.data.collections.get(context.scene.ship_scene_modder.visual_collection_name) is None:
        return {}, []
    entries = _with_base_color_images(context, asset_textures(context))
    decoded = _decode_scene_textures(archive, [source for source, _image in entries])
    resources = {}
    edited_by = {}
    variants = {}
    lines = []
    for source, image in entries:
        texture_path = source["texture_path"]
        variants.setdefault(texture_path, set()).add(_texture_key(source))
        width, height, rgba = image_rgba(image)
        original_width, original_height, original_rgba = decoded[_texture_key(source)]
        if (width, height) == (original_width, original_height) and rgba == original_rgba:
            continue
        if texture_path in edited_by:
            raise ValueError(
                f"{_basename(texture_path)} was painted in two colour versions "
                f"({edited_by[texture_path]} and {image.name}); the game can only take one"
            )
        edited_by[texture_path] = image.name
        resources[texture_path] = encode_replacement_texture(
            archive.read_entry(texture_path), width, height, rgba
        )
        if width * original_height != height * original_width:
            lines.append(
                f"{image.name} is {width}x{height} but the original is "
                f"{original_width}x{original_height}; the game will stretch it"
            )
    for texture_path in edited_by:
        if len(variants[texture_path]) > 1:
            lines.append(
                f"{_basename(texture_path)} has several colour versions in the game; "
                "all of them now show the painted image"
            )
    if resources:
        lines.insert(0, f"{len(resources)} painted textures")
    return resources, lines


CLASSES = (
    SHIP_SCENEMODDER_OT_export_paint_textures,
    SHIP_SCENEMODDER_OT_reload_paint_textures,
    SHIP_SCENEMODDER_OT_open_textures_folder,
    SHIP_SCENEMODDER_OT_add_normal_map,
    SHIP_SCENEMODDER_OT_new_image_material,
)
