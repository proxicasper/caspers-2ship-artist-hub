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




def two_strongest(totals, usable=lambda bone: True, minimum_share=0.02):
    """``(bone, second bone or None, second weight out of 255)`` from summed vertex weights.

    The second bone is the strongest other bone ``usable`` accepts (it needs a matrix slot);
    it is dropped when its share of the two is below ``minimum_share`` or rounds to zero."""
    ranked = sorted(totals.items(), key=lambda item: -item[1])
    if not ranked:
        return None, None, 0
    first, first_weight = ranked[0]
    second = next(
        ((bone, weight) for bone, weight in ranked[1:] if usable(bone) and weight > 0.0), None
    )
    if second is None:
        return first, None, 0
    share = second[1] / (first_weight + second[1])
    weight = round(share * 255)
    if share < minimum_share or weight <= 0:
        return first, None, 0
    return first, second[0], weight


__all__ = ["game_ancestor", "game_parent_indices", "helper_bone_map", "two_strongest"]
