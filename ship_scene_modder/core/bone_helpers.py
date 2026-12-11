"""Tell the game's bones apart from helper bones an artist added to the rig.

Works on any bone objects with ``name`` and ``parent`` (Blender bones, or
stand-ins in tests). Game bones are the ones the skeleton was imported with;
every other bone is a helper that is not exported.
"""

from typing import Iterable, Optional, Sequence


def game_ancestor(bone, game_names) -> Optional[object]:
    """The nearest game bone above ``bone`` (not itself), or None."""
    parent = bone.parent
    while parent is not None and parent.name not in game_names:
        parent = parent.parent
    return parent


def helper_bone_map(bones: Iterable, names: Sequence[str]) -> dict:
    """``{helper name: game bone index it merges into}``; the root (0) if none is above it."""
    game = set(names)
    helpers = {}
    for bone in bones:
        if bone.name in game:
            continue
        ancestor = game_ancestor(bone, game)
        helpers[bone.name] = names.index(ancestor.name) if ancestor is not None else 0
    return helpers


def game_parent_indices(bones_by_name, names: Sequence[str]) -> list:
    """Each game bone's nearest game ancestor index (helpers in between skipped), or None."""
    game = set(names)
    result = []
    for name in names:
        ancestor = game_ancestor(bones_by_name[name], game)
        result.append(None if ancestor is None else names.index(ancestor.name))
    return result


__all__ = ["game_ancestor", "game_parent_indices", "helper_bone_map"]
