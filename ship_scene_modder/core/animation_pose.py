"""Game-space joint rotations and positions for each frame of an animation."""

import math
from typing import List, Sequence, Tuple

from .skeleton_parser import Animation, Skeleton
from .tpose_retarget import Limb, pose

ANGLE_UNIT = math.pi / 32768.0


def frame_pose(skeleton: Skeleton, frame, order: str):
    """``(rotations, positions)`` of every limb for one ``(root, rotations)`` frame."""
    root_translation, rotations = frame
    if len(rotations) != len(skeleton.limbs):
        raise ValueError(
            f"Animation frame has {len(rotations)} limbs; the skeleton has {len(skeleton.limbs)}"
        )
    limbs = [
        Limb(
            limb.resource_path.rsplit("/", 1)[-1],
            -1 if parent is None else parent,
            tuple(root_translation) if index == 0 else limb.translation,
            euler=tuple(value * ANGLE_UNIT for value in rotations[index]),
        )
        for index, (limb, parent) in enumerate(zip(skeleton.limbs, skeleton.parents))
    ]
    return pose(limbs, order)


def animation_poses(
    skeleton: Skeleton, animation: Animation, order: str
) -> List[Tuple[Sequence, Sequence]]:
    return [frame_pose(skeleton, frame, order) for frame in animation.frames]


__all__ = ["ANGLE_UNIT", "animation_poses", "frame_pose"]
