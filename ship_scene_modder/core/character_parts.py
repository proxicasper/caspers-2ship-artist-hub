"""Find a character's swappable parts and the bone each one attaches to.

Characters draw more display lists than their skeleton references: hands
holding items, sheathed swords, shields, and effect pieces. The game swaps
these in from code, drawing them in the space of the limb they replace, so the
importer attaches each one to that limb's bone.
"""

import math
import os
import struct
from collections import Counter
from typing import Callable, Iterable, Optional, Sequence

from .crc64 import crc64
from .f3d_parser import BIG_COMMANDS, CALL_COMMANDS, DISPLAY_LIST_OFFSET

DISPLAY_LIST_TAG = b"TLDO"
DYNAMIC_MATRIX_SEGMENT = 0x0D
MATRIX_SIZE = 0x40

# Words in a part name that point at a limb other than the one they spell.
_PART_SYNONYMS = {
    "Scabbard": "Sheath",
    "Sheathed": "Sheath",
    "Shield": "Sheath",
}


def root_display_lists(names: Sequence[str], read: Callable[[str], bytes]) -> list[str]:
    """Return the display lists in ``names`` that no other list in ``names`` calls."""
    hashes = {crc64(name): name for name in names}
    called = set()
    for name in names:
        data = read(name) or b""
        position = DISPLAY_LIST_OFFSET
        while position + 8 <= len(data):
            word0 = struct.unpack_from("<I", data, position)[0]
            opcode = word0 >> 24
            if opcode == 0xDF:
                break
            command_size = 16 if opcode in BIG_COMMANDS else 8
            if position + command_size > len(data):
                break
            if opcode in CALL_COMMANDS:
                word2, word3 = struct.unpack_from("<II", data, position + 8)
                target = hashes.get((word2 << 32) | word3)
                if target is not None:
                    called.add(target)
            position += command_size
    return [name for name in names if name not in called]


def _basename(path: str) -> str:
    return path.rsplit("/", 1)[-1]


def limb_part_names(limb_paths: Sequence[str]) -> tuple[str, list[str]]:
    """Return the shared limb-name prefix and each limb's part name.

    ``gLinkHumanLeftHandLimb`` in a skeleton of ``gLinkHuman*Limb`` limbs
    becomes ``LeftHand``.
    """
    stems = [_basename(path).removesuffix("Limb") for path in limb_paths]
    prefix = os.path.commonprefix(stems) if len(stems) > 1 else ""
    # Never cut into the first capitalised word of a part name.
    while prefix and any(stem[len(prefix):len(prefix) + 1].islower() for stem in stems):
        prefix = prefix[:-1]
    return prefix, [stem[len(prefix):] for stem in stems]


def attachment_display_lists(
    object_display_lists: Iterable[str],
    read: Callable[[str], bytes],
    limb_paths: Sequence[str],
    limb_display_lists: Iterable[str],
    *,
    single_skeleton: bool,
) -> list[str]:
    """Return the object's uncalled display lists that no limb draws.

    When the object holds several skeletons, only lists named with this
    skeleton's limb prefix (``gLinkGoron...``) are kept, so one character
    does not collect another's parts.
    """
    names = sorted(
        name for name in object_display_lists
        if not name.endswith("Mtx_000000")
    )
    used = set(limb_display_lists)
    roots = [name for name in root_display_lists(names, read) if name not in used]
    if single_skeleton:
        return roots
    prefix, _parts = limb_part_names(limb_paths)
    if not prefix:
        return []
    return [name for name in roots if _basename(name).startswith(prefix)]


def bone_from_name(display_list: str, limb_paths: Sequence[str]) -> Optional[int]:
    """Return the limb a part's name points at, or None.

    The longest limb part name found in the display-list name wins, so
    ``LeftHandHoldingKokiriSword`` picks ``LeftHand`` over ``Left``-anything.
    """
    prefix, parts = limb_part_names(limb_paths)
    name = _basename(display_list)
    if prefix and name.startswith(prefix):
        name = name[len(prefix):]
    best = None
    for index, part in enumerate(parts):
        if part and part in name and (best is None or len(part) > len(parts[best])):
            best = index
    if best is not None:
        return best
    for word, part in _PART_SYNONYMS.items():
        if word in name and part in parts:
            return parts.index(part)
    return None


def bone_from_matrix_refs(
    face_vertex_matrix_refs: Iterable[Sequence[Optional[int]]],
    matrix_limb_order: Sequence[int],
) -> Optional[int]:
    """Return the limb whose skinning matrix most vertices load, or None."""
    counts = Counter()
    for refs in face_vertex_matrix_refs:
        for ref in refs:
            if ref is None or ref >> 24 != DYNAMIC_MATRIX_SEGMENT or not ref & 1:
                continue
            offset = ref & 0x00FFFFFE
            if offset % MATRIX_SIZE:
                continue
            slot = offset // MATRIX_SIZE
            if slot < len(matrix_limb_order):
                counts[matrix_limb_order[slot]] += 1
    if not counts:
        return None
    return counts.most_common(1)[0][0]


__all__ = [
    "DISPLAY_LIST_TAG",
    "attachment_display_lists",
    "bone_from_matrix_refs",
    "bone_from_name",
    "limb_part_names",
    "root_display_lists",
]


# Masks Human Link wears (z_player_lib D_801C0B20, in mask order). The game draws each in
# the head limb's space; a few add pieces it places in code (bubbles, Bunny Hood ears, Great
# Fairy's Mask hair, the Blast Mask's flash).
PLAYER_MASKS = (
    ("Truth", "objects/object_mask_truth/object_mask_truth_DL_0001A0"),
    ("Kafei", "objects/object_mask_kerfay/gKafeisMaskDL"),
    ("AllNight", "objects/object_mask_yofukasi/object_mask_yofukasi_DL_000490"),
    ("Bunny", "objects/object_mask_rabit/object_mask_rabit_DL_000610"),
    ("Keaton", "objects/object_mask_ki_tan/object_mask_ki_tan_DL_0004A0"),
    ("Garo", "objects/object_mask_json/object_mask_json_DL_0004C0"),
    ("Romani", "objects/object_mask_romerny/object_mask_romerny_DL_0007A0"),
    ("CircusLeader", "objects/object_mask_zacho/object_mask_zacho_DL_000700"),
    ("Postman", "objects/object_mask_posthat/object_mask_posthat_DL_000290"),
    ("Couple", "objects/object_mask_meoto/object_mask_meoto_DL_0005A0"),
    ("GreatFairy", "objects/object_mask_bigelf/object_mask_bigelf_DL_0016F0"),
    ("Gibdo", "objects/object_mask_gibudo/object_mask_gibudo_DL_000250"),
    ("DonGero", "objects/object_mask_gero/gDonGeroMaskDL"),
    ("Kamaro", "objects/object_mask_dancer/object_mask_dancer_DL_000EF0"),
    ("Captain", "objects/object_mask_skj/object_mask_skj_DL_0009F0"),
    ("Stone", "objects/object_mask_stone/object_mask_stone_DL_000820"),
    ("Bremen", "objects/object_mask_bree/object_mask_bree_DL_0003C0"),
    ("Blast", "objects/object_mask_bakuretu/object_mask_bakuretu_DL_0005C0"),
    ("Scents", "objects/object_mask_bu_san/object_mask_bu_san_DL_000710"),
    ("Giant", "objects/object_mask_kyojin/object_mask_kyojin_DL_000380"),
    ("FierceDeity", "objects/gameplay_keep/gFierceDeityMaskDL"),
    ("Goron", "objects/gameplay_keep/gGoronMaskDL"),
    ("Zora", "objects/gameplay_keep/gZoraMaskDL"),
    ("Deku", "objects/gameplay_keep/gDekuMaskDL"),
)
MASK_WEARERS = {"object_link_child"}


def player_masks(object_name: str) -> tuple:
    """``(label, display list)`` for the masks a character wears on its head, if any."""
    return PLAYER_MASKS if object_name in MASK_WEARERS else ()


def folder_of(path: str) -> str:
    return path.rsplit("/", 1)[0] + "/"


# Items Human Link holds that the game places in code (z_player_lib, z_arms_hook): label,
# display lists, the limb part they follow ("" = between the hands, like a lifted bomb),
# then the game's own placement in that limb's space: translation, Matrix_RotateZYX
# angles (x, y, z as binary angles) and scale.
HELD_ITEMS = (
    ("DekuStick", "objects/gameplay_keep/gDekuStickDL", "LeftHand",
     (-428.26, 267.2, -33.82), (-0x8000, 0, 0x4000), (1.0, 1.0, 1.0)),
    ("BottleGlass", "objects/gameplay_keep/gBottleGlassDL", "LeftHand",
     (0.0, 0.0, 0.0), (0, 0, 0), (1.0, 1.0, 1.0)),
    ("BottleContents", "objects/gameplay_keep/gBottleContentsDL", "LeftHand",
     (0.0, 0.0, 0.0), (0, 0, 0), (1.0, 1.0, 1.0)),
    ("Bowstring", "objects/object_link_child/object_link_child_DL_017818", "RightHand",
     (-35.0, -395.0, 0.0), (0, 0, 0), (1.0, 1.0, 1.0)),
    ("HookshotTip", "objects/object_link_child/object_link_child_DL_01D960", "RightHand",
     (50.0, 850.0, 0.0), (0, -0x4000, -0x4000), (1.0, 1.0, 1.0)),
    # The chain is stretched from the tip back to the hand; shown at its resting length.
    ("HookshotChain", "objects/gameplay_keep/gHookshotChainDL", "RightHand",
     (50.0, 850.0, 0.0), (0x4000, 0, 0), (1.5, 1.5, 0.5)),
    ("FirstPersonHand", "objects/object_link_child/object_link_child_DL_018490", "RightHand",
     (0.0, 0.0, 0.0), (0, 0, 0), (1.0, 1.0, 1.0)),
    ("FirstPersonHookshotHand", "objects/object_link_child/object_link_child_DL_017B40",
     "RightHand", (0.0, 0.0, 0.0), (0, 0, 0), (1.0, 1.0, 1.0)),
    # Bombs face the camera in the game; shown facing forward.
    ("BombBody", "objects/gameplay_keep/gBombBodyDL", "",
     (0.0, 0.0, 0.0), (0x4000, 0, 0), (1.0, 1.0, 1.0)),
    ("BombCap", "objects/gameplay_keep/gBombCapDL", "",
     (0.0, 0.0, 0.0), (0, 0, 0), (1.0, 1.0, 1.0)),
    ("Bombchu", "objects/gameplay_keep/gBombchuDL", "",
     (0.0, 0.0, 0.0), (0, 0, 0), (1.0, 1.0, 1.0)),
)


def held_items(object_name: str) -> tuple:
    """The code-placed items a character holds, if any (see ``HELD_ITEMS``)."""
    return HELD_ITEMS if object_name in MASK_WEARERS else ()


def placement_matrix(translation, rotation, scale) -> list[list[float]]:
    """Game-space 4x4 (column vectors) of Matrix_Translate, Matrix_RotateZYX, Matrix_Scale."""
    def axis(index, angle):
        radians = angle * math.pi / 32768.0
        c, s = math.cos(radians), math.sin(radians)
        a, b = [(1, 2), (2, 0), (0, 1)][index]
        m = [[1.0 if i == j else 0.0 for j in range(3)] for i in range(3)]
        m[a][a], m[a][b], m[b][a], m[b][b] = c, -s, s, c
        return m

    def mul(p, q):
        return [[sum(p[i][k] * q[k][j] for k in range(3)) for j in range(3)] for i in range(3)]

    x, y, z = rotation
    r = mul(mul(axis(2, z), axis(1, y)), axis(0, x))
    return [
        [r[i][0] * scale[0], r[i][1] * scale[1], r[i][2] * scale[2], translation[i]]
        for i in range(3)
    ] + [[0.0, 0.0, 0.0, 1.0]]

