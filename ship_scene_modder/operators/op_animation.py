"""Load the game's animations onto an imported character, and export edited ones.

Loading poses each frame with the same joint chain and rotation order as the
imported T-pose and keys it on the armature as an action. The action remembers
which game animation it came from (its target). On export, every action with a
target is sampled frame by frame, turned back into the game's joint rotations
and root position, and written over its target if it changed.

The game finds animations by name, so an action can only replace one of the
game's animations, never add a new one.
"""

import dataclasses

import bpy
from bpy.props import EnumProperty, FloatProperty
from bpy.types import Operator
from mathutils import Matrix, Vector

from ..core.animation_pose import ANGLE_UNIT, animation_poses, frame_pose
from ..core.animation_writer import (
    frames_from_poses,
    frames_match,
    pack_normal_animation,
    pack_player_animation,
    player_data_path,
)
from ..core.o2r import open_o2r
from ..core.skeleton_parser import (
    ANIMATION_LINK,
    animation_type,
    list_animations,
    parse_animation,
    parse_object_skeleton,
)
from ..paths import game_archive
from .op_export_character import check_skeleton_lock, game_parents
from .op_moving_bones import MovingBones, animation_extra, blob_resource

# The game moves an animation 1.5 frames each game frame (20 a second) at normal speed, so most play at 30 a
# second. A few are played slower in the game's code; those look slower in the game than here.
GAME_FPS = 30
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


def edited_skeleton(armature, skeleton):
    """The skeleton with the joints as moved in Blender, and its T-pose matrices."""
    matrices, translations, _moved = check_skeleton_lock(
        armature, skeleton, _pose_matrices(armature)
    )
    if translations:
        limbs = tuple(
            dataclasses.replace(limb, translation=translations[index])
            if index in translations else limb
            for index, limb in enumerate(skeleton.limbs)
        )
        skeleton = dataclasses.replace(skeleton, limbs=limbs)
    return skeleton, matrices


def _game_rotation(matrix):
    """A Blender-space world matrix's rotation in game space (inverse of _blender_matrix)."""
    rotation = _COORDINATES.transposed() @ matrix.to_3x3().normalized() @ _COORDINATES
    return [list(row) for row in rotation]


def _game_position(vector, lift):
    return (vector.x / _SCALE, (vector.z - lift) / _SCALE, -vector.y / _SCALE)


def animation_target(action):
    return action.get("ship_animation_path", "") if action is not None else ""


def take_target(path, action):
    """Make ``action`` the only one replacing ``path``; return the names of the others."""
    others = []
    for other in bpy.data.actions:
        if other != action and animation_target(other) == path:
            del other["ship_animation_path"]
            others.append(other.name)
    return others


def reset_pose(armature):
    if armature.animation_data is not None:
        armature.animation_data.action = None
    for bone in armature.pose.bones:
        bone.matrix_basis = Matrix.Identity(4)


class SHIP_SCENEMODDER_OT_load_animation(Operator):
    bl_idname = "ship_scene_modder.load_animation"
    bl_label = "Load Animation"
    bl_description = (
        "Load one of the game's animations onto the imported character as an action you "
        "can play, edit and export"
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
            # The floor is where the game has it, whatever the legs are like now.
            order = armature.get("ship_tpose_euler_order", "ZYX")
            lift = _ground_lift(skeleton, animation, order, _pose_matrices(armature))
            # Pose with the joints where they are now, so moved joints preview correctly.
            skeleton, rest = edited_skeleton(armature, skeleton)
        except (OSError, ValueError, TypeError) as exc:
            self.report({"ERROR"}, f"Could not read the animation: {exc}")
            return {"CANCELLED"}
        names = list(armature["ship_bone_names"])
        rest_inverse = [matrix.inverted() for matrix in rest]
        bones = [armature.pose.bones[name] for name in names]
        local = [bone.bone.matrix_local for bone in bones]
        local_inverse = [matrix.inverted() for matrix in local]
        # Helper bones between game bones stay at rest, so they move with the game bone
        # above them: key each game bone relative to its nearest game ancestor.
        parent = game_parents(armature, names)

        reset_pose(armature)
        label = self.animation.rsplit("/", 1)[-1]
        action = bpy.data.actions.new(label)
        action["ship_animation_path"] = self.animation
        action["ship_skeleton_resource"] = armature.get("ship_skeleton_resource", "")
        action["ship_ground_lift"] = lift
        # Keep edits when the action is not on the armature (Back to T-Pose).
        action.use_fake_user = True
        replaced = take_target(self.animation, action)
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
            f"Loaded {label}: {len(animation.frames)} frames at {GAME_FPS} fps (the game's usual speed). "
            "Press Space to play. Edit it and export to replace it in the game"
            + (f". {', '.join(replaced)} no longer replaces it" if replaced else ""),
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


class SHIP_SCENEMODDER_OT_animation_target(Operator):
    bl_idname = "ship_scene_modder.animation_target"
    bl_label = "Replaces"
    bl_description = (
        "Choose which of the game's animations this action replaces when you export. "
        "The game only plays animations it already has, so an action can't be added as a new one"
    )
    bl_options = {"REGISTER", "UNDO"}
    bl_property = "animation"

    animation: EnumProperty(name="Animation", items=_animation_items)

    @classmethod
    def poll(cls, context):
        armature = character_armature(context)
        return (
            armature is not None
            and armature.animation_data is not None
            and armature.animation_data.action is not None
        )

    def invoke(self, context, _event):
        context.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        if not self.animation:
            self.report({"ERROR"}, "Choose an animation")
            return {"CANCELLED"}
        armature = character_armature(context)
        action = armature.animation_data.action
        for name in take_target(self.animation, action):
            self.report(
                {"WARNING"},
                f"{name} no longer replaces {self.animation.rsplit('/', 1)[-1]}",
            )
        action["ship_animation_path"] = self.animation
        action["ship_skeleton_resource"] = armature.get("ship_skeleton_resource", "")
        action.pop("ship_ground_lift", None)
        return {"FINISHED"}


def _assign(armature, action):
    data = armature.animation_data
    data.action = action
    # Blender 4.4+ actions hold slots; a reassigned action may need its slot picked.
    if action is not None and hasattr(data, "action_slot") and data.action_slot is None:
        slots = getattr(action, "slots", ())
        if len(slots):
            data.action_slot = slots[0]


def _sample_action(context, armature, action, rest, lift, names, moving=None):
    """Per-frame game rotations, root positions, joints moved instead of turned, and the
    new moving bones' game rotations (empty without new bones)."""
    start, end = (int(round(value)) for value in action.frame_range)
    bones = [armature.pose.bones[name] for name in names]
    local_inverse = [bone.bone.matrix_local.inverted() for bone in bones]
    parents = game_parents(armature, names)
    joint_offsets = [
        None if parent is None else rest[parent].inverted() @ rest[index].translation
        for index, parent in enumerate(parents)
    ]
    extra_bones = [armature.pose.bones[name] for name in moving.names] if moving else []
    extra_local_inverse = [bone.bone.matrix_local.inverted() for bone in extra_bones]
    extra_rest = moving.rest[len(names):] if moving else []
    rotations, roots, moved, scaled, extra = [], [], set(), set(), []
    for frame in range(start, end + 1):
        context.scene.frame_set(frame)
        world = [
            bone.matrix @ inverse @ matrix
            for bone, inverse, matrix in zip(bones, local_inverse, rest)
        ]
        for index, parent in enumerate(parents):
            if parent is not None:
                expected = world[parent] @ joint_offsets[index]
                if (world[index].translation - expected).length > 0.5 * _SCALE:
                    moved.add(names[index])
            if any(abs(value - 1.0) > 1e-3 for value in world[index].to_scale()):
                scaled.add(names[index])
        rotations.append([_game_rotation(matrix) for matrix in world])
        roots.append(_game_position(world[0].translation, lift))
        if extra_bones:
            extra_world = [
                bone.matrix @ inverse @ matrix
                for bone, inverse, matrix in zip(extra_bones, extra_local_inverse, extra_rest)
            ]
            extra.append(moving.frame_rotations(world + extra_world))
    return rotations, roots, parents, moved, scaled, extra


def animation_modifications(context, archive, skeleton):
    """``(modifications, report lines)`` for every edited action of the imported character."""
    armature = character_armature(context)
    if armature is None:
        return {}, []
    resource = armature.get("ship_skeleton_resource", "")
    actions = [
        action for action in bpy.data.actions
        if animation_target(action) and action.get("ship_skeleton_resource", "") == resource
    ]
    report = []
    current = armature.animation_data.action if armature.animation_data else None
    if current is not None and not animation_target(current):
        report.append(
            f"Action {current.name} was not exported: choose which game animation it replaces"
        )
    if not actions:
        return {}, report

    imported = skeleton
    skeleton, rest = edited_skeleton(armature, skeleton)
    names = list(armature["ship_bone_names"])
    order = armature.get("ship_tpose_euler_order", "ZYX")
    moving = MovingBones(armature, rest, order)
    moving_rest = [rotation for _code, _position, rotation in moving.rest_values()]
    limb_count = len(skeleton.limbs)
    modifications = {}
    written = []
    shared_player = False

    armature.animation_data_create()
    saved_action = armature.animation_data.action
    saved_slot = getattr(armature.animation_data, "action_slot", None)
    saved_frame = context.scene.frame_current
    try:
        for action in actions:
            path = animation_target(action)
            original = parse_animation(archive, path, limb_count)
            lift = action.get("ship_ground_lift")
            if lift is None:
                lift = _ground_lift(imported, original, order, _pose_matrices(armature))
            _assign(armature, action)
            rotations, roots, parents, moved, scaled, extra = _sample_action(
                context, armature, action, rest, lift, names, moving
            )
            frames = frames_from_poses(rotations, roots, parents, order, original.frames)
            label = path.rsplit("/", 1)[-1]
            # New bones: write their motion when any of them leaves its rest pose.
            if moving and any(
                any(abs((a - b + 32768) % 65536 - 32768) > 2 for a, b in zip(rotation, rest_rotation))
                for frame_rotations in extra
                for rotation, rest_rotation in zip(frame_rotations, moving_rest)
            ):
                modifications[path + "_extra"] = blob_resource(
                    animation_extra(len(moving.names), extra)
                )
                written.append(
                    f"New-bone motion for {label} from {action.name} "
                    "(needs the Casper's Artist Hub engine)"
                )
            if frames_match(frames, original.frames):
                continue
            data = archive.read_entry(path)
            if animation_type(data) == ANIMATION_LINK:
                data_path = player_data_path(data).removeprefix("__OTR__")
                header, values = pack_player_animation(
                    data, archive.read_entry(data_path), frames, limb_count
                )
                modifications[path] = header
                modifications[data_path] = values
                shared_player = True
            else:
                modifications[path] = pack_normal_animation(data, frames, limb_count)
            line = f"Animation {label} from {action.name}: {len(frames)} frames"
            if len(frames) != len(original.frames):
                line += (
                    f" (was {len(original.frames)}; the game may time things like hits, "
                    "sounds or grabs to specific frames, so they can land early or late)"
                )
            written.append(line)
            if moved:
                report.append(
                    f"{action.name}: {', '.join(sorted(moved)[:3])} moved instead of turning. "
                    "The game only turns those bones (only the root bone can move), so that "
                    "movement was left out"
                )
            if scaled:
                report.append(
                    f"{action.name}: scaling {', '.join(sorted(scaled)[:3])} was left out "
                    "(the game's animations can't scale bones)"
                )
    finally:
        _assign(armature, saved_action)
        if saved_slot is not None and hasattr(armature.animation_data, "action_slot"):
            armature.animation_data.action_slot = saved_slot
        context.scene.frame_set(saved_frame)
    if shared_player:
        report.append(
            "Link's animations are shared: every form that uses one of these animations "
            "plays the edited version"
        )
    return modifications, written + report


class SHIP_SCENEMODDER_OT_raise_animation(Operator):
    bl_idname = "ship_scene_modder.raise_animation"
    bl_label = "Raise / Lower Animation"
    bl_description = (
        "Moves the character up or down on every frame of the animation at once "
        "(it moves the root bone, the one bone whose position the game keeps)"
    )
    bl_options = {"REGISTER", "UNDO"}

    amount: FloatProperty(
        name="Up",
        description="How far to move it up. Use a minus number to move it down",
        default=0.05,
        soft_min=-20.0,  # how far dragging goes; any number can be typed
        soft_max=20.0,
        step=10,
        subtype="DISTANCE",
    )

    @classmethod
    def poll(cls, context):
        armature = character_armature(context)
        return (
            armature is not None
            and "ship_bone_names" in armature
            and armature.animation_data is not None
            and armature.animation_data.action is not None
        )

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        armature = character_armature(context)
        root = armature.pose.bones[armature["ship_bone_names"][0]]
        action = armature.animation_data.action
        # From up in the scene to up in the armature, which may itself be turned.
        lift = armature.matrix_world.to_3x3().inverted() @ Vector((0.0, 0.0, self.amount))
        scene = context.scene
        saved_frame = scene.frame_current
        start, end = (int(round(value)) for value in action.frame_range)
        for frame in range(start, end + 1):
            scene.frame_set(frame)
            moved = root.matrix.copy()
            moved.translation += lift
            root.matrix = moved
            root.keyframe_insert("location", frame=frame, group=root.name)
        scene.frame_set(saved_frame)
        self.report({"INFO"}, f"Moved the animation {self.amount * 100:+.0f} cm on frames {start}-{end}")
        return {"FINISHED"}


CLASSES = (
    SHIP_SCENEMODDER_OT_load_animation,
    SHIP_SCENEMODDER_OT_raise_animation,
    SHIP_SCENEMODDER_OT_clear_animation,
    SHIP_SCENEMODDER_OT_animation_target,
)
