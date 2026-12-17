"""Show where the game's own plants, trees and things stand in a scene, to paint grass around them.

They are only markers: they can't be selected, and nothing of them is exported."""

import math

import bpy
import numpy as np
from bpy.types import Operator

from ..core.actors import PLANTS, SCENERY, TREES, scene_actors, single_things
from ..core.col_codec import parse_collision_header
from ..core.o2r import open_o2r
from ..paths import game_archive
from .op_import_scene import GAME_SCALE

# Marker: colour, corners around, radius at the bottom and the top, height (game units; about the size of the thing)
_LOOKS = {
    "Plant": ((1.0, 0.05, 0.45, 1.0), 8, 16.0, 4.0, 28.0),
    "Tree": ((0.05, 0.35, 1.0, 1.0), 6, 30.0, 0.0, 160.0),
    "Thing": ((1.0, 0.45, 0.0, 1.0), 4, 25.0, 25.0, 35.0),
}


def things_collection(scene):
    return bpy.data.collections.get(f"{scene}_GameObjects")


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
        "Show where the game puts its own plants, trees, rocks and crates in this scene. Pink: plants, blue: trees, "
        "orange: the rest. They are only markers and aren't exported. Press again to hide them"
    )
    bl_options = {"REGISTER", "UNDO"}

    scene: bpy.props.StringProperty(options={"HIDDEN"})
    folder: bpy.props.StringProperty(default="scenes/nonmq", options={"HIDDEN"})

    def execute(self, context):
        collection = things_collection(self.scene)
        if collection is not None:
            collection.hide_viewport = not collection.hide_viewport
            return {"FINISHED"}
        path = game_archive(context)
        if path is None or not path.is_file():
            self.report({"ERROR"}, "Choose the game's mm.o2r first")
            return {"CANCELLED"}
        try:
            with open_o2r(path) as archive:
                actors = [actor for actor in scene_actors(archive, self.scene, self.folder) if actor["id"] in SCENERY]
                start = f"{self.folder}/{self.scene}/"
                ground = next((name for name in archive.names if name.startswith(start) and "CollisionHeader" in name), None)
                floor = _floor(parse_collision_header(archive.read_entry(ground))) if ground else None
        except (OSError, KeyError, ValueError) as error:
            self.report({"ERROR"}, f"The objects of {self.scene} can't be read: {error}")
            return {"CANCELLED"}
        things = single_things(actors, floor)
        if not things:
            self.report({"INFO"}, "This scene has no plants, trees or other things of that kind")
            return {"CANCELLED"}
        collection = bpy.data.collections.new(f"{self.scene}_GameObjects")
        context.scene.collection.children.link(collection)
        for thing in things:
            look = "Plant" if thing["id"] in PLANTS else "Tree" if thing["id"] in TREES else "Thing"
            obj = bpy.data.objects.new(f"Game {thing['name']}", _marker(look))
            x, y, z = thing["position"]
            obj.location = (x * GAME_SCALE, -z * GAME_SCALE, y * GAME_SCALE)
            obj.rotation_euler.z = math.radians(thing["turn"])
            obj.hide_select = obj.hide_render = True
            collection.objects.link(obj)
        self.report({"INFO"}, f"{len(things)} objects shown")
        return {"FINISHED"}


CLASSES = (SHIP_SCENEMODDER_OT_show_things,)
