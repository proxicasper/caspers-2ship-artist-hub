"""Make a character's pose symmetrical: one side's arms and legs copied, mirrored, onto the other side.

Blender's own Paste Flipped pairs bones by name, which the game's numbered bone names
("03_gLinkHumanRightThigh", "06_gLinkHumanLeftThigh") defeat. Here a bone's partner is the
one whose name, without its number, has Left and Right swapped. Bones without a side
(the root, waist, torso, head) are left as they are. The character's left is game +X,
which is the armature's +X.
"""

import re

import bpy
from bpy.props import BoolProperty, EnumProperty
from bpy.types import Operator
from mathutils import Matrix

from .op_animation import character_armature

_NUMBER = re.compile(r"^\d+_")
_MIRROR_X = Matrix.Diagonal((-1.0, 1.0, 1.0, 1.0))
_SIDES = (("Left", "Right"), ("left", "right"), ("LEFT", "RIGHT"))


def side_of(name):
    """"Left", "Right", or None for a bone in the middle."""
    plain = _NUMBER.sub("", name)
    for left, right in _SIDES:
        if left in plain:
            return "Left"
        if right in plain:
            return "Right"
    return None


def partner_name(name, names):
    """The bone on the other side of the body, or None."""
    plain = _NUMBER.sub("", name)
    for left, right in _SIDES:
        if left in plain or right in plain:
            flipped = plain.replace(left, "\0").replace(right, left).replace("\0", right)
            for other in names:
                if _NUMBER.sub("", other) == flipped:
                    return other
    return None


def mirror_pose(armature, from_side):
    """Copies the bones on `from_side` onto their partners, mirrored. Returns the bones changed,
    parents before children."""
    names = list(armature["ship_bone_names"])
    bones = armature.pose.bones
    targets = []
    for name in names:
        if side_of(name) == from_side:
            partner = partner_name(name, names)
            if partner is not None:
                targets.append((bones[name], bones[partner]))
    # The mirrored movement of each source bone, worked out before anything changes:
    # move = pose @ rest^-1, mirrored = M @ move @ M, new pose = mirrored @ partner's rest.
    wanted = {}
    for source, target in targets:
        move = source.matrix @ source.bone.matrix_local.inverted()
        wanted[target.name] = _MIRROR_X @ move @ _MIRROR_X @ target.bone.matrix_local
    changed = [bones[name] for name in names if name in wanted]
    for bone in changed:  # parents first, so each child is placed on its parent's new pose
        bone.matrix = wanted[bone.name]
        bone.location = (0.0, 0.0, 0.0)  # only the root may move in the game's animations
        bpy.context.view_layer.update()
    return changed


class SHIP_SCENEMODDER_OT_mirror_pose(Operator):
    bl_idname = "ship_scene_modder.mirror_pose"
    bl_label = "Mirror Pose"
    bl_description = (
        "Makes the pose symmetrical: copies one side's arms and legs onto the other side, "
        "mirrored. The head, body and root stay as they are"
    )
    bl_options = {"REGISTER", "UNDO"}

    from_side: EnumProperty(
        name="Copy",
        items=(
            ("Left", "Left to Right", "Copy the character's left arm and leg onto the right"),
            ("Right", "Right to Left", "Copy the character's right arm and leg onto the left"),
        ),
        default="Left",
    )
    every_frame: BoolProperty(
        name="Every Frame",
        description="Mirror every frame of the animation, not only this one",
        default=False,
    )

    @classmethod
    def poll(cls, context):
        armature = character_armature(context)
        return armature is not None and "ship_bone_names" in armature

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        armature = character_armature(context)
        scene = context.scene
        action = armature.animation_data.action if armature.animation_data else None
        if self.every_frame and action is not None:
            start, end = (int(round(value)) for value in action.frame_range)
            frames = list(range(start, end + 1))
        else:
            frames = [scene.frame_current]
        saved_frame = scene.frame_current
        changed = []
        for frame in frames:
            scene.frame_set(frame)
            changed = mirror_pose(armature, self.from_side)
            if action is not None:  # keep it: unkeyed poses are lost when the frame changes
                for bone in changed:
                    bone.keyframe_insert("rotation_quaternion", frame=frame, group=bone.name)
                    bone.keyframe_insert("location", frame=frame, group=bone.name)
        scene.frame_set(saved_frame)
        if not changed:
            self.report({"WARNING"}, "No bones with Left and Right in their names to mirror")
            return {"CANCELLED"}
        where = f"frames {frames[0]}-{frames[-1]}" if len(frames) > 1 else f"frame {frames[0]}"
        self.report({"INFO"}, f"Mirrored {len(changed)} bones on {where}")
        return {"FINISHED"}


CLASSES = (SHIP_SCENEMODDER_OT_mirror_pose,)
