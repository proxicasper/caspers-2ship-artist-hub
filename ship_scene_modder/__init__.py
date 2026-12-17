"""
ship_scene_modder - Casper's 2Ship Artist Hub

A Blender 4.2+ extension for native .o2r geometry and collision extraction,
editing, and write-back for 2Ship2Harkinian.
"""

__version__ = "1.0.0"
__author__ = "proxicasper"
_REGISTERED = False


def register():
    global _REGISTERED
    import bpy

    if _REGISTERED or hasattr(bpy.types.Scene, "ship_scene_modder"):
        return

    from .operators import CLASSES as OPERATOR_CLASSES
    from .properties import CLASSES as PROPERTY_CLASSES, register_scene_properties
    from .ui import CLASSES as UI_CLASSES

    for cls in PROPERTY_CLASSES:
        bpy.utils.register_class(cls)
    register_scene_properties()
    from .operators.op_moving_bones import register_properties as register_bone_properties

    register_bone_properties()
    from .operators.op_grass import register_properties as register_grass_properties

    register_grass_properties()
    for cls in OPERATOR_CLASSES + UI_CLASSES:
        bpy.utils.register_class(cls)
    _REGISTERED = True


def unregister():
    global _REGISTERED
    import bpy

    if not _REGISTERED:
        return

    from .operators import CLASSES as OPERATOR_CLASSES
    from .properties import CLASSES as PROPERTY_CLASSES, unregister_scene_properties
    from .ui import CLASSES as UI_CLASSES

    unregister_scene_properties()
    from .operators.op_moving_bones import unregister_properties as unregister_bone_properties

    unregister_bone_properties()
    from .operators.op_grass import unregister_properties as unregister_grass_properties

    unregister_grass_properties()
    for cls in reversed(OPERATOR_CLASSES + UI_CLASSES):
        if hasattr(bpy.types, cls.__name__):
            bpy.utils.unregister_class(cls)
    for cls in reversed(PROPERTY_CLASSES):
        if hasattr(bpy.types, cls.__name__):
            bpy.utils.unregister_class(cls)
    _REGISTERED = False