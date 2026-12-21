"""Match Collision to Mesh: the ground Link walks on follows the scene as it was reshaped."""

import hashlib
import json
import re

import bmesh
import bpy
import numpy as np
from bpy.types import Operator
from mathutils import Vector

from ..core.col_codec import MAX_VERTICES
from ..core.collision_match import _keys, match_collision
from ..core.f3d_parser import parse_scene
from ..core.o2r import open_o2r
from ..core.water import mostly_other
from ..paths import game_archive
from ..properties import is_full_scene
from .loading import Stepped, finish, part
from .op_export_scene import collision_vertex_count
from .op_water import _game_water, _read_collision, _scene_triangles, _to_blender, _to_game

REPLACED_KEY = "ship_collision_replaced"  # the faces the last match took out, so the next one starts from them
SHAPE_KEY = "ship_collision_shape"  # the collision as the last match left it, to notice changes by hand
MATCHED = "col_matched"  # marks the faces a match added
VOID_FLOORS = {5, 12, 13}  # floors that send Link back to where he came from


def _layers(work):
    layers = work.faces.layers.int
    return [layers.get(name) or layers.new(name) for name in ("col_flags", "col_poly", MATCHED)]


def _add_face(work, corners, slot, values):
    """A new face on the corners that are there already, or None if there is one on them."""
    try:
        face = work.faces.new(corners)
    except ValueError:
        return None
    face.material_index = slot
    for layer, value in zip(_layers(work), values):
        face[layer] = value
    return face


def _restore(obj, work):
    """Puts back what the last match took out."""
    found = {tuple(vert.co): vert for vert in work.verts}
    for points, slot, flags, poly in json.loads(obj.get(REPLACED_KEY, "[]")):
        corners = []
        for point in points:
            key = tuple(Vector(point))
            if key not in found:
                found[key] = work.verts.new(point)
            corners.append(found[key])
        _add_face(work, corners, slot, (flags, poly, 0))


def _fan(face):
    """The corners of a face as triangles."""
    return [(face.verts[0], face.verts[i], face.verts[i + 1]) for i in range(1, len(face.verts) - 1)]


def _faces(triangles):
    """Triangles to compare as a set. Flat ones are left out: the game can't use them."""
    triangles = np.rint(triangles)
    sizes = np.linalg.norm(
        np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]), axis=1
    )
    return set(_keys(triangles[sizes > 1e-6]))


def _shape(obj):
    """A short text that changes when any corner or face of the collision does."""
    places = np.zeros(len(obj.data.vertices) * 3, dtype=np.float32)
    obj.data.vertices.foreach_get("co", places)
    corners = np.zeros(len(obj.data.loops), dtype=np.int32)
    obj.data.loops.foreach_get("vertex_index", corners)
    return hashlib.sha1(np.round(places, 4).tobytes() + corners.tobytes()).hexdigest()


def _special(obj, slot, surface_types):
    """Faces that do something to Link: they must not spread over the ground next to them."""
    materials = obj.data.materials
    material = materials[slot] if slot < len(materials) else None
    found = re.search(r"col_type_(\d+)", material.name) if material else None
    if found is None or int(found.group(1)) >= len(surface_types):
        return False
    word = surface_types[int(found.group(1))].word1  # the archive keeps the game's two words the other way round
    return bool(word >> 8 & 0x1F) or (word >> 26 & 0xF) in VOID_FLOORS


def _show(context, obj):
    """The collision visible, selected and active, so its new faces are easy to see in Edit Mode."""
    def reveal(layer):
        here = obj.name in layer.collection.objects
        below = any([reveal(child) for child in layer.children])
        if here or below:
            layer.exclude = layer.hide_viewport = layer.collection.hide_viewport = False
        return here or below

    reveal(context.view_layer.layer_collection)
    obj.hide_viewport = False
    obj.hide_set(False)
    for other in context.selected_objects:
        other.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj


class _Matcher:
    """Matches the collision for the button, or for the export: that one shows nothing in the viewport, and leaves
    collision alone that was never matched or was changed by hand since."""

    def __init__(self, report, exporting=False):
        self.report = report
        self.exporting = exporting
        self.outdated = self.matched = False

    def run(self, context):
        return finish(self.steps(context))

    def steps(self, context):
        """Yields ``(fraction done, what comes next, True)`` for the loading bar; returns what ``run`` does."""
        settings = context.scene.ship_scene_modder
        scene = settings.scene_name.strip()
        folder = settings.asset_scope or "scenes/nonmq"
        visual = bpy.data.collections.get(settings.visual_collection_name or f"{scene}_Visual")
        collection = bpy.data.collections.get(f"{scene}_Collision")
        objects = [obj for obj in collection.all_objects if obj.type == "MESH"] if collection else []
        if visual is None or not objects:
            self.report({"ERROR"}, "Import the scene and its collision first")
            return {"CANCELLED"}
        path = game_archive(context)
        if path is None or not path.is_file():
            self.report({"ERROR"}, "Choose the game's mm.o2r first")
            return {"CANCELLED"}
        yield 0.0, "Reading the game's scene and collision", True
        try:
            with open_o2r(path) as archive:
                header = _read_collision(archive, scene, folder)
                game = parse_scene(archive, scene, resource_folder=folder, merge_identical_roots=True)
                _areas, _triangles, materials, found, _surface = _game_water(archive, scene, folder, game)
        except (OSError, KeyError, ValueError) as error:
            self.report({"ERROR"}, f"{scene} can't be read: {error}")
            return {"CANCELLED"}
        if header is None:
            self.report({"ERROR"}, f"{scene} has no collision in the game")
            return {"CANCELLED"}
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")  # edits still open in Edit Mode count too

        places = np.array([vertex[:3] for vertex in game["vertices"]], dtype=np.float64).reshape(-1, 3)
        faces = np.array([face[:4] for face in game["faces"]], dtype=np.int64).reshape(-1, 4)
        corners = np.array([vertex.to_tuple() for vertex in header.vertices], dtype=np.float64).reshape(-1, 3)
        original = corners[np.array([poly.vertex_indices() for poly in header.polygons]).reshape(-1, 3)]
        yield 0.25, "Reading your scene", True
        now, owners = _scene_triangles(visual)
        water = {int(material) for material in materials[found]} - mostly_other(materials, found)

        works = [bmesh.new() for _obj in objects]
        try:
            return (yield from self._match(
                context, scene, objects, works, header, original,
                (places[faces[:, :3]], faces[:, 3], _to_game(now), owners), water,
            ))
        finally:
            for work in works:
                work.free()

    def _match(self, context, scene, objects, works, header, original, drawn, water):
        yield 0.35, "Getting the collision ready", True
        before = set()
        rows = []  # (object number, face), what the last match added first
        for number, (obj, work) in enumerate(zip(objects, works)):
            work.from_mesh(obj.data)
            if self.exporting and work.faces:
                before |= _faces(_to_game([
                    [tuple(obj.matrix_world @ vert.co) for vert in corners]
                    for face in work.faces for corners in _fan(face)
                ]))
            _layers(work)
            _restore(obj, work)
            bmesh.ops.triangulate(work, faces=[face for face in work.faces if len(face.verts) > 3])
            rows.extend((number, face) for face in work.faces)
        rows.sort(key=lambda row: not row[1][_layers(works[row[0]])[2]])
        earlier = sum(1 for number, face in rows if face[_layers(works[number])[2]])
        if len(rows) == earlier:
            self.report({"ERROR"}, "The collision has no faces to start from")
            return {"CANCELLED"}
        places = np.rint(_to_game([
            [tuple(objects[number].matrix_world @ vert.co) for vert in face.verts] for number, face in rows
        ]))
        polygons = np.array([face[_layers(works[number])[1]] for number, face in rows])
        special = np.array([
            _special(objects[number], face.material_index, header.surface_types) for number, face in rows
        ])
        yield 0.5, "Matching the collision to your scene", True
        match = match_collision(
            *drawn, original, places[earlier:], polygons[earlier:], places[:earlier], special, water,
        )
        if match.keep.all() and not len(match.added) and not earlier:
            self.report({"INFO"}, "The collision fits already: nothing that Link can touch was reshaped")
            return {"CANCELLED"}

        if self.exporting:
            self.outdated = before != _faces(np.concatenate((places[earlier:][match.keep], match.added)))
            if not self.outdated or not earlier or any(
                obj.get(SHAPE_KEY, _shape(obj)) != _shape(obj) for obj in objects
            ):
                return {"CANCELLED"}

        yield 0.9, "Putting in the new faces", True
        # What the new faces take over, read before anything goes: the object, its material slot and the flags.
        given = [
            (number, face.material_index, face[_layers(works[number])[0]])
            for number, face in (rows[source] for source in match.source)
        ]
        replaced = [[] for _obj in objects]
        gone = [[] for _obj in objects]
        for row, (number, face) in enumerate(rows):
            if row >= earlier:
                if match.keep[row - earlier]:
                    continue
                flags, poly, _matched = _layers(works[number])
                replaced[number].append(
                    ([tuple(vert.co) for vert in face.verts], face.material_index, face[flags], face[poly])
                )
            gone[number].append(face)
        for work, faces in zip(works, gone):
            bmesh.ops.delete(work, geom=faces, context="FACES")
            for item in (*work.verts, *work.edges, *work.faces):
                item.select = False

        found = [
            {tuple(np.rint(_to_game(tuple(obj.matrix_world @ vert.co))).astype(int)): vert for vert in work.verts}
            for obj, work in zip(objects, works)
        ]
        inverses = [obj.matrix_world.inverted() for obj in objects]
        count = 0
        for triangle, (number, slot, flags) in zip(match.added.astype(int), given):
            corners = []
            for point in map(tuple, triangle):
                if point not in found[number]:
                    found[number][point] = works[number].verts.new(inverses[number] @ Vector(_to_blender(point)))
                corners.append(found[number][point])
            face = _add_face(works[number], corners, slot, (flags, -1, 1))
            if face is not None:
                face.select_set(True)
                count += 1
        for obj, work, faces in zip(objects, works, replaced):
            work.to_mesh(obj.data)
            obj.data.update()
            obj[REPLACED_KEY] = json.dumps(faces)
            obj[SHAPE_KEY] = _shape(obj)
        self.matched = True
        most = max(range(len(objects)), key=lambda number: sum(1 for given_to in given if given_to[0] == number))
        if not self.exporting:
            _show(context, objects[most])

        vertices = collision_vertex_count(context, scene)
        if vertices > MAX_VERTICES:
            self.report(
                {"WARNING"},
                f"The collision now has {vertices:,} vertices and the game allows {MAX_VERTICES:,}. "
                "Use fewer points where you reshaped the scene, then click again",
            )
        elif not count:
            self.report({"INFO"}, "The scene has its old shape again, so the collision has too")
        else:
            self.report(
                {"INFO"},
                f"Collision matched: {count:,} new faces in place of {sum(map(len, replaced)):,}. "
                "They are selected: press Tab to see them",
            )
        return {"FINISHED"}


class SHIP_SCENEMODDER_OT_match_collision(Stepped, Operator):
    bl_idname = "ship_scene_modder.match_collision"
    bl_label = "Match Collision to Mesh"
    bl_description = (
        "Give the collision the shape of the scene where you changed it. The rest stays, also invisible walls and "
        "the ways to other maps. Click again after more changes"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return is_full_scene(context.scene.ship_scene_modder)

    def steps(self, context):
        return (yield from _Matcher(self.report).steps(context))


def match_for_export(context, start=0.0, end=1.0):
    """Steps for the loading bar, from ``start`` to ``end``; returns report lines. Collision from before the scene was
    last reshaped is fitted to it again: Link would sink into the new ground, and rocks and plants would stand under
    it."""
    said = []
    matcher = _Matcher(lambda kind, text: said.append((kind, text)), exporting=True)
    yield from part(matcher.steps(context), start, end)
    if matcher.matched:
        return [f"WARNING: {text}" for kind, text in said if "WARNING" in kind] or [
            "The collision was matched to the scene again: you had reshaped it since"
        ]
    if matcher.outdated:
        return [
            "WARNING: The ground you see and the ground Link walks on differ: click Match Collision to Mesh, then "
            "export again"
        ]
    return []


CLASSES = (SHIP_SCENEMODDER_OT_match_collision,)
