"""Show where the game's own plants, people, animals and things stand in a scene, and move them.

They are markers: only where a moved one stands is exported. What grows in a patch can't be moved or selected."""

import math

import bpy
import numpy as np
from bpy.types import Operator

from ..core.actors import (
    PLANTS, SCENERY, TREES, UNSEEN, animals, move_actors, room_paths, scene_actors, single_things,
)
from ..core.col_codec import parse_collision_header
from ..core.o2r import open_o2r
from ..paths import game_archive
from .op_import_scene import GAME_SCALE

# Marker: colour, corners around, radius at the bottom and the top, height (game units; about the size of the thing)
_LOOKS = {
    "Plant": ((1.0, 0.05, 0.45, 1.0), 8, 16.0, 4.0, 28.0),
    "Tree": ((0.05, 0.35, 1.0, 1.0), 6, 30.0, 0.0, 160.0),
    "Thing": ((1.0, 0.45, 0.0, 1.0), 4, 25.0, 25.0, 35.0),
    "Other": ((1.0, 0.9, 0.1, 1.0), 8, 12.0, 12.0, 50.0),
    "Animals": ((0.1, 0.9, 0.9, 1.0), 24, 80.0, 80.0, 3.0),  # about as far as they go
}


def things_collection(scene):
    return bpy.data.collections.get(f"{scene}_GameObjects")


def _place(obj):
    x, y, z = obj.location
    return round(x / GAME_SCALE), round(z / GAME_SCALE), round(-y / GAME_SCALE)


def _original(obj):
    return tuple(int(value) for value in obj["ship_actor"].split()[1:4])


def _put(obj, place):
    x, y, z = place
    obj.location = (x * GAME_SCALE, -z * GAME_SCALE, y * GAME_SCALE)


def moved_things(scene):
    """``({key: new place}, copies)``: the markers that were moved, and how many are copies, which can't be exported."""
    collection = things_collection(scene)
    places, seen, copies = {}, set(), 0
    # A copy Blender makes is called like the first with a higher number at its end.
    for obj in sorted(collection.objects if collection else (), key=lambda obj: obj.name):
        key = obj.get("ship_actor")
        if key is None:
            continue
        if key in seen:
            copies += 1
            continue
        seen.add(key)
        if _place(obj) != _original(obj):
            places[key] = _place(obj)
    return places, copies


def moved_rooms(archive, scene, folder):
    """``(resources, report lines)`` for the markers that were moved."""
    places, copies = moved_things(scene)
    lines = []
    if copies:
        lines.append(f"WARNING: {copies} copied game object markers were left out: they can be moved, not added")
    if any(abs(value) > 32767 for place in places.values() for value in place):
        raise ValueError("A game object marker is too far away: the game's limit is 327 m from the middle")
    changes, found = {}, set()
    for path in room_paths(archive.names, scene, folder) if places else ():
        data = archive.read_entry(path)
        room, here = move_actors(data, places)
        found |= here
        if here:
            changes[path] = room
    if found:
        lines.append(f"{len(found)} game object{'s' if len(found) > 1 else ''} moved")
    if len(found) < len(places):
        lines.append(f"WARNING: {len(places) - len(found)} moved markers belong to no object of this scene")
    return changes, lines


def _floor(header):
    """A function that gives the height of the ground near a point, or None."""
    points = np.array([(vertex.x, vertex.y, vertex.z) for vertex in header.vertices], dtype=np.float64)
    corners = points[np.array([polygon.vertex_indices() for polygon in header.polygons])]
    corners = corners[[polygon.normal_float()[1] > 0.3 for polygon in header.polygons]]
    a, u, v = corners[:, 0], corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]
    area = u[:, 0] * v[:, 2] - u[:, 2] * v[:, 0]

    def height(x, y, z):
        px, pz = x - a[:, 0], z - a[:, 2]
        with np.errstate(divide="ignore", invalid="ignore"):
            s, t = (px * v[:, 2] - pz * v[:, 0]) / area, (u[:, 0] * pz - u[:, 2] * px) / area
        inside = (s >= -1e-6) & (t >= -1e-6) & (s + t <= 1.0 + 1e-6)
        heights = (a[:, 1] + u[:, 1] * s + v[:, 1] * t)[inside]
        heights = heights[np.abs(heights - y) < 80.0]  # as the game looks for it
        return float(heights.max()) if len(heights) else None

    return height


def _marker(look):
    name = f"Game {look}"
    mesh = bpy.data.meshes.get(name)
    if mesh is not None:
        return mesh
    color, count, bottom, top, height = _LOOKS[look]
    rings = [
        (math.cos(turn) * radius * GAME_SCALE, math.sin(turn) * radius * GAME_SCALE, z * GAME_SCALE)
        for radius, z in ((bottom, 0.0), (max(top, 0.5), height))
        for turn in (math.tau * (index + 0.5) / count for index in range(count))
    ]
    sides = [(i, (i + 1) % count, count + (i + 1) % count, count + i) for i in range(count)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(rings, [], [*sides, tuple(range(count, 2 * count)), tuple(reversed(range(count)))])
    material = bpy.data.materials.new(name)
    material.diffuse_color = color
    material.use_nodes = True
    shader = next(node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
    shader.inputs["Base Color"].default_value = color
    mesh.materials.append(material)
    return mesh


class SHIP_SCENEMODDER_OT_show_things(Operator):
    bl_idname = "ship_scene_modder.show_things"
    bl_label = "Show Game Objects"
    bl_description = (
        "Show where the game puts its own plants, people and things in this scene. Pink: plants, blue: trees, orange: "
        "rocks, crates and pots, light blue: fish, bugs and butterflies, yellow: people and the rest. Move a marker and "
        "export to move it in the game. Press again to hide them"
    )
    bl_options = {"REGISTER", "UNDO"}

    scene: bpy.props.StringProperty(options={"HIDDEN"})
    folder: bpy.props.StringProperty(default="scenes/nonmq", options={"HIDDEN"})

    def execute(self, context):
        collection = things_collection(self.scene)
        if collection is not None and not collection.hide_viewport:
            collection.hide_viewport = True
            return {"FINISHED"}
        path = game_archive(context)
        if path is None or not path.is_file():
            self.report({"ERROR"}, "Choose the game's mm.o2r first")
            return {"CANCELLED"}
        try:
            with open_o2r(path) as archive:
                actors = [actor for actor in scene_actors(archive, self.scene, self.folder)
                          if actor["id"] not in UNSEEN or animals(actor)]
                start = f"{self.folder}/{self.scene}/"
                ground = next((name for name in archive.names if name.startswith(start) and "CollisionHeader" in name), None)
                floor = _floor(parse_collision_header(archive.read_entry(ground))) if ground else None
        except (OSError, KeyError, ValueError) as error:
            self.report({"ERROR"}, f"The objects of {self.scene} can't be read: {error}")
            return {"CANCELLED"}
        things = single_things(actors, floor)
        if not things:
            self.report({"INFO"}, "This scene has no objects of its own")
            return {"CANCELLED"}
        if collection is None:
            collection = bpy.data.collections.new(f"{self.scene}_GameObjects")
            context.scene.collection.children.link(collection)
        places = moved_things(self.scene)[0]
        for obj in list(collection.objects):  # made again each time, also those of an older version
            bpy.data.objects.remove(obj)
        collection.hide_viewport = False
        for thing in things:
            number, group, key = thing["id"], animals(thing), thing.get("key")
            look = "Animals" if group else (
                "Plant" if number in PLANTS else "Tree" if number in TREES else "Thing" if number in SCENERY else "Other"
            )
            obj = bpy.data.objects.new(f"Game {group or thing['name']}", _marker(look))
            _put(obj, places.get(key, thing["position"]))
            obj.rotation_euler.z = math.radians(thing["turn"])
            obj.hide_render = True
            obj.hide_select = key is None
            if key is not None:
                obj["ship_actor"] = key
                obj.lock_rotation = obj.lock_scale = (True, True, True)
            obj.show_name = look in {"Other", "Animals"}
            collection.objects.link(obj)
        self.report({"INFO"}, f"{len(things)} objects shown")
        return {"FINISHED"}


class SHIP_SCENEMODDER_OT_put_back_things(Operator):
    bl_idname = "ship_scene_modder.put_back_things"
    bl_label = "Put Selected Back"
    bl_description = "Put the selected markers back where the game has them"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return any("ship_actor" in obj for obj in context.selected_objects)

    def execute(self, context):
        for obj in context.selected_objects:
            if "ship_actor" in obj:
                _put(obj, _original(obj))
        return {"FINISHED"}


def draw_things(layout, scene, folder):
    """The panel's box with the switch for the markers."""
    box = layout.box()
    box.label(text="Game Objects", icon="OBJECT_DATA")
    if not scene:
        box.label(text="Choose a scene in the list first.")
        return
    collection = things_collection(scene)
    shown = collection is not None and not collection.hide_viewport
    show = box.operator(
        "ship_scene_modder.show_things", text="Hide Game Objects" if shown else "Show Game Objects",
        icon="HIDE_OFF" if shown else "HIDE_ON", depress=shown,
    )
    show.scene, show.folder = scene, folder or "scenes/nonmq"
    if shown:
        column = box.column(align=True)
        column.label(text="Pink: plants. Blue: trees.")
        column.label(text="Orange: rocks, crates and pots.")
        column.label(text="Light blue: fish, bugs, butterflies.")
        column.label(text="Yellow: people and the rest.")
        column = box.column(align=True)
        column.label(text="Move a marker (G), then export.", icon="INFO")
        column.label(text="Plants that grow in patches stay put.")
    moved = len(moved_things(scene)[0])
    if moved:
        box.label(text=f"Moved: {moved}")
        if shown:
            box.operator("ship_scene_modder.put_back_things", icon="LOOP_BACK")


CLASSES = (SHIP_SCENEMODDER_OT_show_things, SHIP_SCENEMODDER_OT_put_back_things)
