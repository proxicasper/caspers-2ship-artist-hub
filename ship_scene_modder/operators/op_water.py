"""Better Water's shape: where the water is, drawn in Blender.

"Make Water Shape" starts it from the scene's water. Edit it like any mesh; the scene export writes it, and the
Artist Hub engine draws its water there and nowhere else. The export flattens it to the water's height and makes a
wave of every edge that meets a shore, so only the outline needs drawing.
"""

import re

import bmesh
import bpy
import numpy as np
from bpy.types import Operator

from ..core.col_codec import parse_collision_header
from ..core.f3d_parser import parse_scene
from ..core.o2r import open_o2r
from ..core.water import (
    find_water,
    level_floors,
    lies_on_water,
    mostly_other,
    nearest_height,
    pack_water,
    resource_path,
    surface_at,
    water_areas,
    water_materials,
)
from ..paths import game_archive
from .op_import_scene import GAME_SCALE
from .op_moving_bones import blob_resource

SCENE_KEY = "ship_water_scene"
FOLDER_KEY = "ship_water_folder"
MATERIAL_NAME = "Better Water Shape"


def water_shapes(scene=None):
    """The water shapes in this .blend, or only those for one game scene."""
    return [
        obj for obj in bpy.data.objects
        if obj.type == "MESH" and obj.get(SCENE_KEY) and (scene is None or obj[SCENE_KEY] == scene)
    ]


def _to_game(points):
    """Blender (x, y, z) to game (x, y, z) units."""
    points = np.asarray(points, dtype=np.float64)
    return np.stack((points[..., 0], points[..., 2], -points[..., 1]), axis=-1) / GAME_SCALE


def _to_blender(points):
    points = np.asarray(points, dtype=np.float64)
    return np.stack((points[..., 0], -points[..., 2], points[..., 1]), axis=-1) * GAME_SCALE


def _world_triangles(obj):
    """An object's triangles in world space, (N, 3, 3), and the corners' vertex indices (N, 3)."""
    mesh = obj.data
    mesh.calc_loop_triangles()
    count = len(mesh.loop_triangles)
    if not count or not len(mesh.vertices):
        return np.zeros((0, 3, 3)), np.zeros((0, 3), dtype=np.int64)
    corners = np.empty(count * 3, dtype=np.int64)
    mesh.loop_triangles.foreach_get("vertices", corners)
    points = np.empty(len(mesh.vertices) * 3)
    mesh.vertices.foreach_get("co", points)
    points = points.reshape(-1, 3) @ np.array(obj.matrix_world.to_3x3()).T + np.array(obj.matrix_world.translation)
    corners = corners.reshape(-1, 3)
    return points[corners], corners


def _shape_material():
    material = bpy.data.materials.get(MATERIAL_NAME)
    if material is None:
        material = bpy.data.materials.new(MATERIAL_NAME)
        material.diffuse_color = (0.15, 0.65, 0.85, 0.55)
        material.use_nodes = True
        node = material.node_tree.nodes.get("Principled BSDF")
        if node is not None:
            node.inputs["Base Color"].default_value = (0.15, 0.65, 0.85, 1.0)
            node.inputs["Alpha"].default_value = 0.55
        if hasattr(material, "surface_render_method"):
            material.surface_render_method = "BLENDED"
    return material


SHORE_REACH = 1.5  # Blender units the water goes on up a shore past the drawn edge (150 in the game)
SHORE_SEARCH = 4.0  # Blender units past the drawn edge a shore is looked for
DRY = 0.02  # ground at most this far under the water's height is shore


def _ground_heights(ground, point):
    """The heights of the ground and what lies on it at a place on the water, from a unit above to a unit below."""
    from mathutils import Vector

    top, found = point.z + 1.0, []
    while len(found) < 8:
        hit = ground.ray_cast(Vector((point.x, point.y, top)), Vector((0.0, 0.0, -1.0)), top - point.z + 1.0)[0]
        if hit is None:
            break
        found.append(hit.z)
        top = hit.z - 0.001
    return found


def _is_shore(ground, point, below=DRY):
    """Whether there is ground about at the water's height, also under a log that lies across the beach."""
    return any(point.z - below <= height <= point.z + 0.6 for height in _ground_heights(ground, point))


def _border(work):
    return [edge for edge in work.edges if len(edge.link_faces) == 1]


def _other_level(shape, point):
    """Whether the shape has water at another height above or below a place, as where a pool spills into the sea."""
    from mathutils import Vector

    for side in (1.0, -1.0):
        start = Vector((point.x, point.y, point.z + side * 0.05))
        if shape.ray_cast(start, Vector((0.0, 0.0, side)), 5.0)[0] is not None:
            return True
    return False


def _reach_shore(work, ground):
    """Grows the shape's outer edge on up the sand.

    Waves cut off in the water make a straight line. Where an edge stops short of ground that rises out of the water,
    it moves out, so the sand decides where the water ends. Edges over a drop, against a cliff or along water at another
    height stay where they are."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree

    shape = BVHTree.FromBMesh(work)
    border = _border(work)
    outward = {}
    for edge in border:
        a, b = (vert.co for vert in edge.verts)
        across = Vector((b.y - a.y, a.x - b.x, 0.0))
        middle = edge.link_faces[0].calc_center_median()
        if across.dot(Vector((middle.x - a.x, middle.y - a.y, 0.0))) > 0:
            across = -across
        if across.length < 1e-6:
            continue
        across.normalize()
        for vert in edge.verts:
            outward[vert] = outward.get(vert, Vector()) + across

    # On a wavy shore the ways out would cross: each follows its neighbours along the edge.
    for _ in range(12):
        blended = {vert: direction.normalized() for vert, direction in outward.items() if direction.length > 1e-6}
        for edge in border:
            a, b = edge.verts
            if a in blended and b in blended:
                outward[a] = outward[a].normalized() + blended[b]
                outward[b] = outward[b].normalized() + blended[a]

    reach, held = {}, set()
    for vert, direction in outward.items():
        if direction.length < 1e-6:
            continue
        if any(_other_level(shape, vert.co + direction.normalized() * away) for away in (0.0, 0.25, 0.75)):
            held.add(vert)
            continue
        # Over shallow ground until it rises out of the water, and on up it; a wall on the way ends it there.
        outward[vert] = direction = direction.normalized()
        dry = 0.0 if _is_shore(ground, vert.co) else None
        goal, last = 0.75 if dry is not None else SHORE_REACH, None
        for step in range(1, int(SHORE_SEARCH / 0.25) + 1):
            away = step * 0.25
            place = vert.co + direction * away
            if not _is_shore(ground, place, 0.5):
                break
            if dry is None and _is_shore(ground, place):
                dry = away
            last = away
            if dry is not None and away >= max(goal, dry + 0.75):
                break
        if last is not None and (dry is not None or not _ground_heights(ground, vert.co + direction * (last + 0.5))):
            reach[vert] = last
    # A corner left behind between two that go on would be a notch in the shore, and uneven ones would be teeth.
    beside = {}
    for edge in border:
        a, b = edge.verts
        beside.setdefault(a, []).append(b)
        beside.setdefault(b, []).append(a)
    for _ in range(4):
        for vert in [vert for vert in outward if vert not in reach and vert not in held]:
            near = [reach[other] for other in beside[vert] if other in reach]
            if len(near) >= 2 and outward[vert].length > 1e-6:
                reach[vert] = sum(near) / len(near)
    for _ in range(3):
        reach = {
            vert: (2.0 * away + sum(near)) / (2 + len(near))
            for vert, away in reach.items()
            for near in [[reach[other] for other in beside[vert] if other in reach]]
        }
    grown = {vert: vert.co + outward[vert].normalized() * away for vert, away in reach.items()}
    made = {}
    for edge in border:
        ends = [vert for vert in edge.verts if vert in grown]
        for vert in ends:
            if vert not in made:
                made[vert] = work.verts.new(grown[vert])
        a, b = edge.verts
        # Where only one end goes on, a triangle closes the step.
        corners = (b, a, made[a], made[b]) if len(ends) == 2 else (b, a, made[ends[0]]) if ends else None
        if corners:
            try:
                work.faces.new(corners)
            except ValueError:
                pass
    bmesh.ops.triangulate(work, faces=[face for face in work.faces if len(face.verts) > 3])
    bmesh.ops.recalc_face_normals(work, faces=work.faces)


def _shore_tree(work, ground):
    """The places along the shape's outer edges that lie on a shore, to find the nearest of (None: there are none)."""
    from mathutils.kdtree import KDTree

    samples = []
    for edge in _border(work):
        a, b = (vert.co for vert in edge.verts)
        steps = max(1, int((b - a).length / 0.2))
        points = [a.lerp(b, step / steps) for step in range(steps + 1)]
        samples.extend(point for point in points if _is_shore(ground, point))
    if not samples:
        return None
    tree = KDTree(len(samples))
    for number, point in enumerate(samples):
        tree.insert(point, number)
    tree.balance()
    return tree


def _refine_shore(work, tree, size=1.0, most=40000):
    """Cuts the shape finer along the shore, so the waves have corners to die out over."""
    def near(edge):
        a, b = (vert.co for vert in edge.verts)
        length = (b - a).length
        if length <= size:
            return False
        steps = int(length / size) + 1
        return any(tree.find(a.lerp(b, step / steps))[2] < SHORE_REACH for step in range(steps + 1))

    for _ in range(12):
        long = [edge for edge in work.edges if near(edge)]
        if not long or len(work.faces) > most:
            break
        bmesh.ops.subdivide_edges(work, edges=long, cuts=1)
        bmesh.ops.triangulate(work, faces=[face for face in work.faces if len(face.verts) > 3])


def _shape_mesh(triangles):
    """A bmesh of Blender-space triangles (N, 3, 3): shared corners joined, and nothing there twice, which would hide
    where the edge is."""
    work = bmesh.new()
    for triangle in triangles:
        try:
            work.faces.new([work.verts.new(point) for point in triangle])
        except ValueError:
            pass
    bmesh.ops.remove_doubles(work, verts=work.verts, dist=0.002)
    bmesh.ops.dissolve_degenerate(work, dist=0.0001, edges=work.edges)
    seen, twice = set(), []
    for face in work.faces:
        corners = frozenset(face.verts)
        if corners in seen:
            twice.append(face)
        seen.add(corners)
    bmesh.ops.delete(work, geom=twice, context="FACES_ONLY")
    return work


def finished_shape(triangles, ground, areas):
    """A drawn shape as the game gets it: flat at the water's own height, on up the shore, and the waves dying out
    before its edge there. Takes Blender-space triangles of the shape and the ground; returns game positions
    (N * 3, 3) and waves (N * 3,)."""
    from mathutils.bvhtree import BVHTree

    places = _to_game(triangles).reshape(-1, 3)
    places[:, 1] = nearest_height(places[:, 1], areas)
    work = _shape_mesh(_to_blender(places).reshape(-1, 3, 3))
    try:
        tree = None
        if len(ground):
            points = [tuple(point) for point in ground.reshape(-1, 3)]
            land = BVHTree.FromPolygons(points, [(i, i + 1, i + 2) for i in range(0, len(points), 3)])
            _reach_shore(work, land)
            tree = _shore_tree(work, land)
        if tree is not None:
            _refine_shore(work, tree)
        waves = {
            vert: 1.0 if tree is None else min(tree.find(vert.co)[2] / SHORE_REACH, 1.0) for vert in work.verts
        }
        # The lowest first: where a pool lies over the sea, the pool is what shows.
        faces = sorted(work.faces, key=lambda face: max(vert.co.z for vert in face.verts))
        corners = [vert for face in faces for vert in face.verts]
        return _to_game([tuple(vert.co) for vert in corners]).reshape(-1, 3), np.array([waves[v] for v in corners])
    finally:
        work.free()


def _read_collision(archive, scene, folder):
    start = f"{folder}/{scene}/"
    name = next((n for n in archive.names if n.startswith(start) and "CollisionHeader" in n), None)
    if name is None:
        return None
    return parse_collision_header(archive.read_entry(name))


def _game_water(archive, scene, folder, game=None):
    """The game's own water: its areas, the scene's triangles (game units), their materials, which of them are
    water and at what height."""
    header = _read_collision(archive, scene, folder)
    areas = water_areas(header) if header is not None else []
    if not areas:
        return [], np.zeros((0, 3, 3)), np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64), np.zeros(0)
    if game is None:
        game = parse_scene(archive, scene, resource_folder=folder, merge_identical_roots=True)
    places = np.array([vertex[:3] for vertex in game["vertices"]], dtype=np.float64).reshape(-1, 3)
    faces = np.array([face[:4] for face in game["faces"]], dtype=np.int64).reshape(-1, 4)
    triangles = places[faces[:, :3]]
    found, surface = find_water(triangles, areas, level_floors(header, areas))
    return areas, triangles, faces[:, 3], found, surface


def kept_water_materials(archive, scene, folder, game):
    """The materials of the game's own water, if this scene has a water shape; the export leaves those alone."""
    if not water_shapes(scene):
        return ()
    _areas, _triangles, materials, found, _surface = _game_water(archive, scene, folder, game)
    return water_materials(materials, found) if len(found) else ()


def _scene_triangles(visual):
    """The imported scene's triangles as they are now, in Blender space, and the game material of each (-1: none)."""
    places, owners = [np.zeros((0, 3, 3))], [np.zeros(0, dtype=np.int64)]
    for obj in (visual.all_objects if visual else ()):
        if obj.type != "MESH" or obj.get(SCENE_KEY):
            continue
        triangles, _corners = _world_triangles(obj)
        if not len(triangles):
            continue
        found = [re.search(r"_mat(\d+)_", material.name) if material else None for material in obj.data.materials]
        numbers = np.array([int(match.group(1)) if match else -1 for match in found] or [-1])
        slots = np.empty(len(triangles), dtype=np.int64)
        obj.data.loop_triangles.foreach_get("material_index", slots)
        places.append(triangles)
        owners.append(numbers[np.clip(slots, 0, len(numbers) - 1)])
    return np.concatenate(places), np.concatenate(owners)


def _edited_water(triangles, owners, areas, materials, found):
    """Which of the imported scene's triangles (Blender space) are its water, and the water height at each.

    Found by the game's water materials, so a reshaped shore or pool is followed, without sand and rock that happen
    to be level with the water. Of a material shared by a pool and its waterfall, only what lies on the water."""
    own = water_materials(materials, found)
    shared = {int(material) for material in materials[found]} - own - mostly_other(materials, found)
    places = _to_game(triangles)
    surface = surface_at(places.mean(axis=1), areas)
    wet = np.isin(owners, sorted(own)) | (np.isin(owners, sorted(shared)) & lies_on_water(places, surface))
    return wet & ~np.isnan(surface), surface


class SHIP_SCENEMODDER_OT_water_shape(Operator):
    bl_idname = "ship_scene_modder.water_shape"
    bl_label = "Make Water Shape"
    bl_description = (
        "Start a water shape from this scene's water material, as you shaped it. Edit it like any mesh: Better Water "
        "draws its water there and nowhere else"
    )
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        settings = context.scene.ship_scene_modder
        scene = settings.scene_name.strip()
        folder = settings.asset_scope or "scenes/nonmq"
        if not scene or settings.asset_kind not in {"", "scene", "room"}:
            self.report({"ERROR"}, "Choose the scene in the asset list first")
            return {"CANCELLED"}
        if water_shapes(scene):
            self.report({"ERROR"}, f"{scene} has a water shape already. Delete it first to start again")
            return {"CANCELLED"}
        visual = bpy.data.collections.get(settings.visual_collection_name or f"{scene}_Visual")
        if visual is None:
            self.report({"ERROR"}, "Import the scene first: the shape starts from its water")
            return {"CANCELLED"}
        path = game_archive(context)
        if path is None or not path.is_file():
            self.report({"ERROR"}, "Choose the game's mm.o2r first")
            return {"CANCELLED"}
        try:
            with open_o2r(path) as archive:
                areas, _triangles, materials, found, _surface = _game_water(archive, scene, folder)
        except (OSError, KeyError, ValueError) as error:
            self.report({"ERROR"}, f"The water of {scene} can't be read: {error}")
            return {"CANCELLED"}
        if not areas:
            self.report({"ERROR"}, f"{scene} has no water")
            return {"CANCELLED"}
        if not len(found):
            self.report({"ERROR"}, f"None of the game's water was found in {scene}")
            return {"CANCELLED"}
        triangles, owners = _scene_triangles(visual)
        wet, heights = _edited_water(triangles, owners, areas, materials, found)
        if not wet.any():
            self.report({"ERROR"}, f"The water of {scene} isn't in the imported scene any more")
            return {"CANCELLED"}
        water = _to_game(triangles[wet])
        water[:, :, 1] = heights[wet][:, None]  # flat, at the water's own height
        work = _shape_mesh(_to_blender(water))
        mesh = bpy.data.meshes.new(f"{scene}_Water")
        work.to_mesh(mesh)
        work.free()
        mesh.materials.append(_shape_material())
        name = f"{scene}_Water"
        collection = bpy.data.collections.get(name)
        if collection is None:
            collection = bpy.data.collections.new(name)
            context.scene.collection.children.link(collection)
        obj = bpy.data.objects.new(name, mesh)
        obj[SCENE_KEY] = scene
        obj[FOLDER_KEY] = folder
        obj.show_in_front = True  # over the game's own water in the viewport
        obj.hide_render = True
        collection.objects.link(obj)
        for other in context.selected_objects:
            other.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        self.report({"INFO"}, f"Water shape for {scene}: {len(mesh.polygons):,} faces")
        return {"FINISHED"}


def water_steps(scene, archive, visual):
    """``(modifications, report lines)`` for the water shape drawn for a scene, in steps. ``visual``: the imported
    scene's collection, for its shores."""
    shapes = water_shapes(scene)
    if not shapes:
        return {}, []
    yield 0.0, "Writing the water shape"
    folder = shapes[0].get(FOLDER_KEY) or "scenes/nonmq"
    triangles = np.concatenate([_world_triangles(obj)[0] for obj in shapes])
    if not len(triangles):
        return {}, []
    areas, _triangles, materials, found, _surface = _game_water(archive, scene, folder)
    ground, owners = _scene_triangles(visual)
    if len(ground) and len(found):  # the water itself is no shore
        ground = ground[~_edited_water(ground, owners, areas, materials, found)[0]]
    positions, waves = finished_shape(triangles, ground, areas)
    lines = [f"Water shape: {len(positions) // 3:,} triangles (it needs the Artist Hub build of 2S2H)"]
    if not len(ground):
        lines.append("WARNING the water's shore has no waves fading out: the imported scene isn't in this file")
    return {resource_path(scene, folder): blob_resource(pack_water(positions, waves))}, lines


def draw_water(layout, context):
    """The panel's water box."""
    settings = context.scene.ship_scene_modder
    scene = settings.scene_name.strip()
    box = layout.box()
    box.label(text="Better Water Shape", icon="MOD_OCEAN")
    shapes = water_shapes(scene) if scene else []
    if not shapes:
        column = box.column(align=True)
        column.label(text="Draw where Better Water goes,")
        column.label(text="starting from the scene's water.")
        box.operator("ship_scene_modder.water_shape", icon="ADD")
        return
    column = box.column(align=True)
    column.label(text="Edit its outline like any mesh.")
    column.label(text="Water goes only inside it. Edges")
    column.label(text="by a shore become waves.")
    box.label(text="Written with the scene export.", icon="INFO")


CLASSES = (SHIP_SCENEMODDER_OT_water_shape,)
