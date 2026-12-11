"""Preview the game's animations on an imported character.

Each frame is posed with the same joint chain and rotation order as the
imported T-pose, then keyed on the armature as an action. Only the armature's
pose changes; the meshes and the export are untouched.
"""

import bpy
from bpy.props import EnumProperty
from bpy.types import Operator
from mathutils import Matrix, Vector

from ..core.animation_pose import ANGLE_UNIT, animation_poses, frame_pose
from ..core.o2r import open_o2r
from ..core.skeleton_parser import list_animations, parse_animation, parse_object_skeleton
from ..paths import game_archive

GAME_FPS = 20
_COORDINATES = Matrix(((1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0)))
_SCALE = 0.01

# Enum items must stay alive while Blender shows them.
_ITEMS = {}


def character_armature(context):
    settings = context.scene.ship_scene_modder
    collection = bpy.data.collections.get(settings.visual_collection_name)
    if collection is None:
        return None
    for obj in collection.all_objects:
        if obj.type == "ARMATURE" and "ship_pose_matrices" in obj:
            return obj
    return None


def _skeleton(archive, armature):
    skeleton = parse_object_skeleton(
        archive, armature["ship_object_name"], armature.get("ship_skeleton_resource")
    )
    if skeleton is None:
        raise ValueError("The character's skeleton could not be read")
    return skeleton


def _animation_items(_self, context):
    armature = character_armature(context)
    if armature is None:
        return [("", "No character imported", "")]
    key = (str(game_archive(context)), armature.get("ship_skeleton_resource"))
    if key not in _ITEMS:
        try:
            with open_o2r(game_archive(context)) as archive:
                skeleton = _skeleton(archive, armature)
                paths = list_animations(
                    archive, f"objects/{armature['ship_object_name']}/", len(skeleton.limbs)
                )
        except (OSError, ValueError, TypeError):
            paths = []
        _ITEMS[key] = [(path, path.rsplit("/", 1)[-1], path) for path in paths] or [
            ("", "No animations found", "")
        ]
    return _ITEMS[key]


def _pose_matrices(armature):
    values = list(armature["ship_pose_matrices"])
    return [
        Matrix([values[index + row * 4:index + row * 4 + 4] for row in range(4)])
        for index in range(0, len(values), 16)
    ]


def _blender_matrix(rotation, position, lift=0.0):
    matrix = (_COORDINATES @ Matrix(rotation) @ _COORDINATES.transposed()).to_4x4()
    matrix.translation = Vector((position[0], -position[2], position[1])) * _SCALE
    matrix.translation.z += lift
    return matrix


def _ground_lift(skeleton, animation, order, rest):
    """Height shift that puts the idle pose's lowest joint where the T-pose's is.

    The game places the root at hip height and the actor on the floor; the
    imported T-pose stands on Z = 0. One constant for the whole character
    keeps jumps and crouches relative to the ground.
    """
    if skeleton.rest_pose:
        reference = (
            skeleton.rest_pose[0],
            tuple(
                tuple(round(value / ANGLE_UNIT) for value in rotation)
                for rotation in skeleton.rest_pose[1:]
            ),
        )
    else:
        reference = animation.frames[0]
    _rotations, positions = frame_pose(skeleton, reference, order)
    lowest = min(position[1] for position in positions) * _SCALE
    return min(matrix.translation.z for matrix in rest) - lowest


def reset_pose(armature):
    if armature.animation_data is not None:
        armature.animation_data.action = None
    for bone in armature.pose.bones:
        bone.matrix_basis = Matrix.Identity(4)


class SHIP_SCENEMODDER_OT_load_animation(Operator):
    bl_idname = "ship_scene_modder.load_animation"
    bl_label = "Load Animation"
    bl_description = (
        "Play one of the game's animations on the imported character (preview only; "
        "the export is not affected)"
    )
    bl_options = {"REGISTER", "UNDO"}
    bl_property = "animation"

    animation: EnumProperty(name="Animation", items=_animation_items)

    @classmethod
    def poll(cls, context):
        return character_armature(context) is not None

    def invoke(self, context, _event):
        context.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        armature = character_armature(context)
        if not self.animation:
            self.report({"ERROR"}, "Choose an animation")
            return {"CANCELLED"}
        try:
            with open_o2r(game_archive(context)) as archive:
                skeleton = _skeleton(archive, armature)
                animation = parse_animation(archive, self.animation, len(skeleton.limbs))
        except (OSError, ValueError, TypeError) as exc:
            self.report({"ERROR"}, f"Could not read the animation: {exc}")
            return {"CANCELLED"}
        names = list(armature["ship_bone_names"])
        if len(names) != len(skeleton.limbs):
            self.report({"ERROR"}, "The armature no longer matches the skeleton; re-import it")
            return {"CANCELLED"}
        order = armature.get("ship_tpose_euler_order", "ZYX")
        rest = _pose_matrices(armature)
        rest_inverse = [matrix.inverted() for matrix in rest]
        bones = [armature.pose.bones[name] for name in names]
        local = [bone.bone.matrix_local for bone in bones]
        local_inverse = [matrix.inverted() for matrix in local]
        parent = [
            names.index(bone.parent.name) if bone.parent is not None else None for bone in bones
        ]

        lift = _ground_lift(skeleton, animation, order, rest)
        reset_pose(armature)
        label = self.animation.rsplit("/", 1)[-1]
        action = bpy.data.actions.new(label)
        armature.animation_data_create()
        armature.animation_data.action = action
        for bone in bones:
            bone.rotation_mode = "QUATERNION"

        previous = [None] * len(bones)
        for frame_number, (rotations, positions) in enumerate(
            animation_poses(skeleton, animation, order), start=1
        ):
            # Each bone moves its T-pose mesh by D = (animated) @ (T-pose)^-1.
            moves = [
                _blender_matrix(rotation, position, lift) @ inverse
                for rotation, position, inverse in zip(rotations, positions, rest_inverse)
            ]
            for index, bone in enumerate(bones):
                move = moves[index]
                if parent[index] is not None:
                    move = moves[parent[index]].inverted() @ move
                basis = local_inverse[index] @ move @ local[index]
                translation, rotation, _scale = basis.decompose()
                if previous[index] is not None:
                    rotation.make_compatible(previous[index])
                previous[index] = rotation
                bone.location = translation
                bone.rotation_quaternion = rotation
                bone.keyframe_insert("location", frame=frame_number, group=bone.name)
                bone.keyframe_insert("rotation_quaternion", frame=frame_number, group=bone.name)

        scene = context.scene
        scene.frame_start = 1
        scene.frame_end = len(animation.frames)
        scene.frame_set(1)
        scene.render.fps = GAME_FPS
        scene.render.fps_base = 1.0
        self.report(
            {"INFO"},
            f"Loaded {label}: {len(animation.frames)} frames at {GAME_FPS} fps (the game's speed). "
            "Press Space to play",
        )
        return {"FINISHED"}


class SHIP_SCENEMODDER_OT_clear_animation(Operator):
    bl_idname = "ship_scene_modder.clear_animation"
    bl_label = "Back to T-Pose"
    bl_description = "Remove the previewed animation and show the character in its T-pose again"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        armature = character_armature(context)
        return armature is not None and armature.animation_data is not None and (
            armature.animation_data.action is not None
        )

    def execute(self, context):
        reset_pose(character_armature(context))
        return {"FINISHED"}


CLASSES = (SHIP_SCENEMODDER_OT_load_animation, SHIP_SCENEMODDER_OT_clear_animation)
