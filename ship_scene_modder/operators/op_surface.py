"""The kind of ground (or wall) of collision faces, chosen by name."""

import re

import bmesh
import bpy
from bpy.props import EnumProperty
from bpy.types import Operator

from ..core.o2r import open_o2r
from ..core.surface_names import PLAIN, SPECIAL, WAYS_OUT, scene_exits, surface_names
from ..paths import game_archive
from .op_water import _read_collision

_ICONS = {PLAIN: "MESH_GRID", SPECIAL: "MODIFIER", WAYS_OUT: "FORWARD"}
_names = {}  # (archive, its date, map): the map's surface types in words
_items = {}  # the menu's entries; Blender needs them to stay in memory


def surface_number(material):
    """The surface type a collision material stands for. Blender adds .001 when a second map has the same name."""
    found = re.fullmatch(r"col_type_(\d+)(\.\d+)?", material.name) if material else None
    return int(found.group(1)) if found else None


def is_collision(obj):
    return obj is not None and obj.type == "MESH" and any(
        surface_number(material) is not None for material in obj.data.materials
    )


def collision_names(context, obj):
    """The surface types of this collision's map in words; empty if the game's files can't be read."""
    settings = context.scene.ship_scene_modder
    scene = obj.get("ship_scene_name") or settings.scene_name.strip()
    path = game_archive(context)
    try:
        key = (str(path), path.stat().st_mtime, scene)
    except (AttributeError, OSError):
        return []
    if key not in _names:
        folder = "scenes/nonmq"
        names = []
        try:
            with open_o2r(path) as archive:
                header = _read_collision(archive, scene, folder)
                if header is not None:
                    place = f"{folder}/{scene}/{scene}"
                    exits = scene_exits(archive.read_entry(place)) if place in archive.names else []
                    names = surface_names(header, exits)
        except (OSError, KeyError, ValueError):
            pass
        _names[key] = names
    return _names[key]


def _slot(obj, number):
    """The object's material slot for a surface type. Collision that was split up borrows it from the other pieces."""
    materials = obj.data.materials
    for index, material in enumerate(materials):
        if surface_number(material) == number:
            return index
    for collection in obj.users_collection:
        for other in collection.objects:
            if other.type == "MESH":
                for material in other.data.materials:
                    if surface_number(material) == number:
                        materials.append(material)
                        return len(materials) - 1
    return None


def name_of(context, obj, slot):
    """What a face with this material slot is, in words."""
    materials = obj.data.materials
    number = surface_number(materials[slot]) if 0 <= slot < len(materials) else None
    if number is None:
        return None
    for entry in collision_names(context, obj):
        if number in entry.same:
            return entry.name
    return f"Type {number:02d}"


def _choices(_operator, context):
    obj = context.active_object if context else None
    if not is_collision(obj):
        return [("NONE", "No collision selected", "")]
    entries = collision_names(context, obj)
    if entries:
        items, group = [], None
        for entry in entries:
            if entry.group != group:
                group = entry.group
                items.append(("", group, ""))
            uses = "1 face of the game's map is" if entry.faces == 1 else f"{entry.faces} faces of the game's map are"
            items.append((
                str(entry.number), entry.name, f"{uses} like this", _ICONS[group], entry.number + 1,
            ))
    else:
        numbers = sorted({surface_number(material) for material in obj.data.materials} - {None})
        hint = "Choose the game's mm.o2r to see names"
        items = [(str(n), f"Type {n:02d}", hint, "QUESTION", n + 1) for n in numbers]
    key = tuple(items)
    return _items.setdefault(key, items)


class SHIP_SCENEMODDER_OT_assign_surface_type(Operator):
    bl_idname = "ship_scene_modder.assign_surface_type"
    bl_label = "Change Selected Faces To"
    bl_description = "Choose what the selected collision faces are: how they sound, and what they do to Link"
    bl_options = {"REGISTER", "UNDO"}

    surface_type: EnumProperty(name="Surface", items=_choices)

    @classmethod
    def poll(cls, context):
        return context.mode == "EDIT_MESH" and is_collision(context.active_object)

    def execute(self, context):
        obj = context.active_object
        if not self.surface_type.isdigit():
            return {"CANCELLED"}
        number = int(self.surface_type)
        work = bmesh.from_edit_mesh(obj.data)
        selected = [face for face in work.faces if face.select]
        if not selected:
            self.report({"WARNING"}, "Select one or more collision faces first")
            return {"CANCELLED"}
        slot = _slot(obj, number)
        if slot is None:
            self.report({"ERROR"}, "This collision object doesn't have that surface. Import the scene again")
            return {"CANCELLED"}
        entry = next((entry for entry in collision_names(context, obj) if entry.number == number), None)
        flags = work.faces.layers.int.get("col_flags")
        for face in selected:
            face.material_index = slot
            if flags is not None and entry is not None:
                # The mark for ground that carries Link along, which the game keeps with the face itself.
                face[flags] = face[flags] | 8 if entry.flows else face[flags] & ~8
        bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
        count = "1 face is" if len(selected) == 1 else f"{len(selected)} faces are"
        self.report({"INFO"}, f"{count} now: {entry.name if entry else f'type {number:02d}'}")
        return {"FINISHED"}


def draw_surface(layout, context, wrapped):
    """What the selected collision face is, and the menu to change it."""
    obj = context.active_object
    if context.mode != "EDIT_MESH" or not is_collision(obj):
        wrapped(
            layout, context,
            "To change what a spot is (sand, wood, climbable...), select the collision, press Tab and select its faces.",
        )
        return
    work = bmesh.from_edit_mesh(obj.data)
    count = obj.data.total_face_sel
    if not count:
        wrapped(layout, context, "Select the faces you want to change.")
        return
    face = work.faces.active
    if face is not None and face.select:
        name = name_of(context, obj, face.material_index)
        if name:
            wrapped(layout, context, ("Now: " if count == 1 else "Last selected face: ") + name)
    layout.operator_menu_enum("ship_scene_modder.assign_surface_type", "surface_type", icon="MATERIAL")


CLASSES = (SHIP_SCENEMODDER_OT_assign_surface_type,)
