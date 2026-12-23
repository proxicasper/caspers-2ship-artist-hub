"""Blender operators for scene import, export, and collision editing."""

from .op_actors import CLASSES as ACTOR_CLASSES
from .op_export_scene import CLASSES as EXPORT_CLASSES
from .op_expression import CLASSES as EXPRESSION_CLASSES
from .op_material_map import CLASSES as MATERIAL_MAP_CLASSES
from .op_project import CLASSES as PROJECT_CLASSES
from .op_import_scene import CLASSES as IMPORT_CLASSES
from .op_paint import CLASSES as PAINT_CLASSES
from .op_animation import CLASSES as ANIMATION_CLASSES
from .op_mirror_pose import CLASSES as MIRROR_POSE_CLASSES
from .op_moving_bones import CLASSES as MOVING_BONE_CLASSES
from .op_grass import CLASSES as GRASS_CLASSES
from .op_water import CLASSES as WATER_CLASSES
from .op_collision import CLASSES as COLLISION_CLASSES
from .op_surface import CLASSES as SURFACE_CLASSES
from .op_scan_o2r import CLASSES as SCAN_CLASSES


CLASSES = (
    SCAN_CLASSES + IMPORT_CLASSES + EXPORT_CLASSES + EXPRESSION_CLASSES + PROJECT_CLASSES + PAINT_CLASSES + ANIMATION_CLASSES + MIRROR_POSE_CLASSES + MOVING_BONE_CLASSES
    + MATERIAL_MAP_CLASSES + GRASS_CLASSES + WATER_CLASSES + ACTOR_CLASSES + COLLISION_CLASSES + SURFACE_CLASSES
)
