"""The grass plants as Blender shows them: one plant, repeated on every spot where the game will grow one.

The preview object holds a point for each plant. Its modifier (``_repeat_nodes``) puts the plant on them, so even a
whole field takes little memory. Its material (``_material``) colours each plant from what its point says."""

import bpy
import numpy as np

from .op_import_scene import GAME_SCALE

SHAPE = "ship_grass_shape"  # marks the object that holds the plant to repeat; it's in no scene
MODIFIER = "Grass Plants"
# What a point says about its plant: turn, size, colour (what the plant's own is multiplied with) and the ground's.
TURN, SIZE, TINT, GROUND = "Turn", "Size", "Tint", "Ground"
HEIGHT = "Height"  # on the plant itself: 0 at the roots, 1 at the top


def fill_points(mesh, copies):
    """Put a point for each plant (``core.grass.scatter``) in an empty mesh."""
    count = len(copies["rank"])
    place = copies["position"] * GAME_SCALE
    mesh.vertices.add(count)
    mesh.vertices.foreach_set("co", np.stack([place[:, 0], -place[:, 2], place[:, 1]], axis=-1).astype(np.float32).ravel())
    for name, values in ((TURN, copies["turn"]), (SIZE, copies["size"])):
        mesh.attributes.new(name, "FLOAT", "POINT").data.foreach_set("value", np.asarray(values, dtype=np.float32))
    for name, values in ((TINT, copies["tint"]), (GROUND, copies["ground"])):
        rgba = np.ones((count, 4), dtype=np.float32)
        rgba[:, :3] = np.asarray(values) ** 2.2  # as light, which is what materials work with
        mesh.attributes.new(name, "FLOAT_COLOR", "POINT").data.foreach_set("color", rgba.ravel())
    mesh.update()


def show_plant(preview, vertices, image, root_blend):
    """Make the preview repeat this plant (``plant_triangles``) on its points."""
    modifier = preview.modifiers.get(MODIFIER) or preview.modifiers.new(MODIFIER, "NODES")
    shape = _shape(preview.name + "_Shape", vertices)
    shape.data.materials.append(_material(preview.name, image, root_blend))
    modifier.node_group = _repeat_nodes(preview.name, shape)


def _shape(name, vertices):
    """The object with the plant, standing on its own origin."""
    points = np.array([v[0] for v in vertices], dtype=np.float64)
    count = len(points)
    mesh = bpy.data.meshes.new(name)
    corners = np.stack([points[:, 0], -points[:, 2], points[:, 1]], axis=-1) * GAME_SCALE
    mesh.from_pydata(corners.tolist(), [], np.arange(count).reshape(-1, 3).tolist())
    colors = np.array([v[1] for v in vertices], dtype=np.float32) / 255.0
    colors[:, 3] = 1.0
    mesh.color_attributes.new("Color", "BYTE_COLOR", "POINT").data.foreach_set("color_srgb", colors.ravel())
    uv = np.array([(v[2][0], 1.0 - v[2][1]) for v in vertices], dtype=np.float32)
    mesh.uv_layers.new(name="UVMap").data.foreach_set("uv", uv.ravel())
    tall = np.maximum(points[:, 1], 0.0) / max(points[:, 1].max(), 1e-6)
    mesh.attributes.new(HEIGHT, "FLOAT", "POINT").data.foreach_set("value", tall.astype(np.float32))
    shape = bpy.data.objects.get(name)
    if shape is None or shape.type != "MESH" or not shape.get(SHAPE):
        shape = bpy.data.objects.new(name, mesh)
        shape[SHAPE] = True
    else:
        before, shape.data = shape.data, mesh
        bpy.data.meshes.remove(before)
        mesh.name = name
    return shape


def _repeat_nodes(name, shape):
    """The modifier's nodes: points in, the plant on each of them out."""
    group = bpy.data.node_groups.get(name)
    if group is None or group.bl_idname != "GeometryNodeTree":
        group = bpy.data.node_groups.new(name, "GeometryNodeTree")
        group.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
        group.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    group.nodes.clear()
    node = _node_maker(group)
    spots, plants = node("NodeGroupInput", -600, 0), node("NodeGroupOutput", 400, 0)
    repeat = node("GeometryNodeInstanceOnPoints", 150, 0)
    plant = node("GeometryNodeObjectInfo", -200, -120)
    plant.inputs["Object"].default_value = shape
    turn, size = (node("GeometryNodeInputNamedAttribute", -400, y) for y in (-300, -450))
    turn.data_type = size.data_type = "FLOAT"
    turn.inputs["Name"].default_value, size.inputs["Name"].default_value = TURN, SIZE
    upright = node("ShaderNodeCombineXYZ", -200, -340)
    group.links.new(_shown(turn.outputs, "Attribute"), upright.inputs["Z"])
    group.links.new(spots.outputs[0], repeat.inputs["Points"])
    group.links.new(plant.outputs["Geometry"], repeat.inputs["Instance"])
    group.links.new(upright.outputs[0], repeat.inputs["Rotation"])
    group.links.new(_shown(size.outputs, "Attribute"), repeat.inputs["Scale"])
    group.links.new(repeat.outputs[0], plants.inputs[0])
    return group


def _material(name, image, root_blend):
    """The plant's picture cut out as in the game, or its own colour, times the paint, over the ground's colour."""
    material = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    material.use_nodes = True
    tree = material.node_tree
    tree.nodes.clear()
    node = _node_maker(tree)

    def from_point(what, x, y):
        read = node("ShaderNodeAttribute", x, y)
        read.attribute_type, read.attribute_name = "INSTANCER", what
        return read.outputs["Color"]

    output, shader = node("ShaderNodeOutputMaterial", 560, 200), node("ShaderNodeBsdfPrincipled", 260, 200)
    tree.links.new(shader.outputs[0], output.inputs["Surface"])
    shader.inputs["Roughness"].default_value = 1.0
    if image is None:
        own = node("ShaderNodeVertexColor", -1000, 300)
        own.layer_name = "Color"
    else:
        own = node("ShaderNodeTexImage", -1000, 300)
        own.image = image
        cut = node("ShaderNodeMath", -60, -120)
        cut.operation = "GREATER_THAN"
        cut.inputs[1].default_value = 0.5
        tree.links.new(own.outputs["Alpha"], cut.inputs[0])
        tree.links.new(cut.outputs[0], shader.inputs["Alpha"])
    tinted = node("ShaderNodeMix", -500, 200)
    tinted.data_type, tinted.blend_type = "RGBA", "MULTIPLY"
    tinted.inputs[0].default_value = 1.0
    tree.links.new(own.outputs["Color"], tinted.inputs[6])
    tree.links.new(from_point(TINT, -920, -40), tinted.inputs[7])
    color = tinted.outputs[2]
    if root_blend > 0.0:
        height = node("ShaderNodeAttribute", -700, -240)
        height.attribute_name = HEIGHT
        fade = node("ShaderNodeMapRange", -500, -240)
        fade.interpolation_type = "SMOOTHSTEP"
        fade.inputs["From Max"].default_value = root_blend
        mixed = node("ShaderNodeMix", -60, 200)
        mixed.data_type = "RGBA"
        tree.links.new(height.outputs["Fac"], fade.inputs["Value"])
        tree.links.new(fade.outputs[0], mixed.inputs[0])
        tree.links.new(from_point(GROUND, -500, -60), mixed.inputs[6])
        tree.links.new(color, mixed.inputs[7])
        color = mixed.outputs[2]
    tree.links.new(color, shader.inputs["Base Color"])
    return material


def _node_maker(tree):
    def node(kind, x, y):
        made = tree.nodes.new(kind)
        made.location = (x, y)
        return made

    return node


def _shown(sockets, name):
    """The socket in use: some nodes keep a hidden one of the same name for each type of value."""
    return next(socket for socket in sockets if socket.name == name and socket.enabled)
