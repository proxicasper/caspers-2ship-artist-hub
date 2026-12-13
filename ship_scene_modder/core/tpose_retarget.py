"""Pure-Python skeleton pose and T-pose retargeting helpers."""

import math


def identity():
    return [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]


def mm(a, b):
    return [
        [sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)]
        for i in range(3)
    ]


def mv(a, v):
    return [sum(a[i][k] * v[k] for k in range(3)) for i in range(3)]


def transpose(a):
    return [[a[j][i] for j in range(3)] for i in range(3)]


def add(a, b):
    return [a[i] + b[i] for i in range(3)]


def sub(a, b):
    return [a[i] - b[i] for i in range(3)]


def dot(a, b):
    return sum(a[i] * b[i] for i in range(3))


def cross(a, b):
    return [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]


def length(a):
    return math.sqrt(dot(a, a))


def unit(a):
    magnitude = length(a)
    return [component / magnitude for component in a] if magnitude > 1e-12 else [0.0] * 3


def _rot_x(angle):
    cosine, sine = math.cos(angle), math.sin(angle)
    return [[1, 0, 0], [0, cosine, -sine], [0, sine, cosine]]


def _rot_y(angle):
    cosine, sine = math.cos(angle), math.sin(angle)
    return [[cosine, 0, sine], [0, 1, 0], [-sine, 0, cosine]]


def _rot_z(angle):
    cosine, sine = math.cos(angle), math.sin(angle)
    return [[cosine, -sine, 0], [sine, cosine, 0], [0, 0, 1]]


def euler_matrix(rx, ry, rz, order="XYZ"):
    """Build a matrix with the named Euler axes applied in sequence."""
    rotations = {"X": _rot_x(rx), "Y": _rot_y(ry), "Z": _rot_z(rz)}
    if len(order) != 3 or set(order) != {"X", "Y", "Z"}:
        raise ValueError(f"Unsupported Euler order: {order}")
    result = identity()
    for axis in order:
        result = mm(rotations[axis], result)
    return result


def axis_angle(axis, angle):
    x, y, z = unit(axis)
    cosine, sine = math.cos(angle), math.sin(angle)
    t = 1.0 - cosine
    return [
        [
            t * x * x + cosine,
            t * x * y - sine * z,
            t * x * z + sine * y,
        ],
        [
            t * x * y + sine * z,
            t * y * y + cosine,
            t * y * z - sine * x,
        ],
        [
            t * x * z - sine * y,
            t * y * z + sine * x,
            t * z * z + cosine,
        ],
    ]


def rotation_between(source, target):
    """Return the smallest rotation matrix taking source direction to target."""
    source, target = unit(source), unit(target)
    cosine = dot(source, target)
    if cosine > 1.0 - 1e-12:
        return identity()
    if cosine < -1.0 + 1e-12:
        helper = [1.0, 0.0, 0.0] if abs(source[0]) < 0.9 else [0.0, 1.0, 0.0]
        return axis_angle(cross(source, helper), math.pi)
    axis = cross(source, target)
    return axis_angle(axis, math.atan2(length(axis), cosine))


class Limb:
    """Skeleton limb with parent-space translation and local rotation."""

    def __init__(self, name, parent, trans, euler=(0.0, 0.0, 0.0), local=None):
        self.name = name
        self.parent = parent
        self.trans = list(trans)
        self.euler = tuple(euler)
        self.local = local


def parents_from_child_sibling(child_idx, sibling_idx, root=0):
    """Build parent indices from child/sibling arrays (0xFF means no index)."""
    if len(child_idx) != len(sibling_idx):
        raise ValueError("Child and sibling arrays must have equal lengths")
    if not child_idx:
        return []
    if not 0 <= root < len(child_idx):
        raise ValueError(f"Root limb index {root} is out of range")

    parents = [-1] * len(child_idx)
    seen = set()
    for root_index in (root, *(i for i in range(len(child_idx)) if i != root)):
        if root_index in seen:
            continue
        stack = [(root_index, -1)]
        while stack:
            index, parent = stack.pop()
            if not 0 <= index < len(child_idx):
                raise ValueError(f"Limb index {index} is out of range")
            if index in seen:
                raise ValueError(f"Cycle or duplicate reference to limb {index}")
            seen.add(index)
            parents[index] = parent
            if sibling_idx[index] != 0xFF:
                stack.append((sibling_idx[index], parent))
            if child_idx[index] != 0xFF:
                stack.append((child_idx[index], index))
    return parents


def topo_order(limbs):
    order, done, visiting = [], set(), set()

    def visit(index):
        if index in done:
            return
        if index in visiting:
            raise ValueError(f"Cycle in limb parent links at index {index}")
        visiting.add(index)
        parent = limbs[index].parent
        if parent >= 0:
            if parent >= len(limbs):
                raise ValueError(f"Parent limb index {parent} is out of range")
            visit(parent)
        visiting.remove(index)
        done.add(index)
        order.append(index)

    for index in range(len(limbs)):
        visit(index)
    return order


def children_of(limbs):
    children = [[] for _ in limbs]
    for index, limb in enumerate(limbs):
        if limb.parent >= 0:
            children[limb.parent].append(index)
    return children


def local_matrix(limb, order="XYZ"):
    return limb.local if limb.local is not None else euler_matrix(*limb.euler, order)


def pose(limbs, order="XYZ"):
    """Return world rotations and joint positions for the given local rotations."""
    rotations, positions = [None] * len(limbs), [None] * len(limbs)
    for index in topo_order(limbs):
        limb = limbs[index]
        local = local_matrix(limb, order)
        if limb.parent < 0:
            positions[index] = list(limb.trans)
            rotations[index] = local
        else:
            positions[index] = add(
                positions[limb.parent], mv(rotations[limb.parent], limb.trans)
            )
            rotations[index] = mm(rotations[limb.parent], local)
    return rotations, positions


def role_of(name):
    name = name.lower()
    if "forearm" in name or "lowerarm" in name:
        return "forearm"
    if "upperarm" in name or "uparm" in name or "shoulder" in name:
        return "upperarm"
    if "hand" in name or "fist" in name:
        return "hand"
    if "thigh" in name or "upperleg" in name:
        return "thigh"
    if "shin" in name or "calf" in name or "lowerleg" in name:
        return "shin"
    if "foot" in name or "toe" in name:
        return "foot"
    if "headroot" in name or "neck" in name or "collar" in name:
        return "neck"
    if "head" in name:
        return "head"
    if "upperroot" in name:
        return "torso"
    if "torso" in name or "chest" in name or "spine" in name or "waist" in name:
        return "torso"
    if "pelvis" in name or "hip" in name or "lowerroot" in name:
        return "pelvis"
    return None


def classify(limbs):
    return [role_of(limb.name) for limb in limbs]


def _side_sign(name):
    name = name.lower()
    if "left" in name:
        return 1.0
    if "right" in name:
        return -1.0
    return None


def main_child(limbs, roles, children, index, wanted_roles):
    if isinstance(wanted_roles, str):
        wanted_roles = (wanted_roles,)
    return next(
        (
            child
            for child in children[index]
            if roles[child] in wanted_roles
        ),
        None,
    )


_RETARGET = {
    "pelvis": (("torso",), "up"),
    "torso": (("neck", "head"), "up"),
    "neck": (("head",), "up"),
    "upperarm": (("forearm",), "side"),
    "forearm": (("hand",), "side"),
    "thigh": (("shin",), "down"),
    "shin": (("foot",), "down"),
}


def upright_score(limbs, order):
    _, positions = pose(limbs, order)
    roles, children = classify(limbs), children_of(limbs)
    score = count = 0
    role_targets = {
        "pelvis": (1, "torso"),
        "torso": (1, ("neck", "head")),
        "neck": (1, "head"),
        "thigh": (-1, "shin"),
        "shin": (-1, "foot"),
    }
    for index, role in enumerate(roles):
        target = role_targets.get(role)
        if target is None:
            continue
        sign, wanted_roles = target
        child = main_child(limbs, roles, children, index, wanted_roles)
        if child is None:
            continue
        direction = unit(sub(positions[child], positions[index]))
        score += sign * direction[1]
        count += 1
    return score / count if count else 0.0


def choose_order(limbs, candidates=("XYZ", "ZYX")):
    """Choose the Euler order with the most upright idle pose."""
    scores = {order: upright_score(limbs, order) for order in candidates}
    if not scores:
        raise ValueError("At least one Euler order candidate is required")
    return max(scores, key=scores.get), scores


def _descendants_bfs(children, index):
    queue, result = list(children[index]), []
    while queue:
        child = queue.pop(0)
        result.append(child)
        queue.extend(children[child])
    return result


def lateral_axis_hints(limbs, roles=None):
    """Map pelvis/torso limbs to the (left, right) joint indices that define their lateral axis.

    The pair is searched among all descendants, nearest first: a torso prefers its shoulders and falls back to
    the thighs (a waist limb sitting above the pelvis), a pelvis prefers its thighs."""
    roles = roles or classify(limbs)
    children = children_of(limbs)
    preferences = {"pelvis": ("thigh", "upperarm"), "torso": ("upperarm", "thigh")}
    hints = {}
    for index, role in enumerate(roles):
        wanted = preferences.get(role)
        if wanted is None:
            continue
        descendants = _descendants_bfs(children, index)
        for wanted_role in wanted:
            sides = {}
            for child in descendants:
                if roles[child] != wanted_role:
                    continue
                sign = _side_sign(limbs[child].name)
                if sign is not None:
                    sides.setdefault(sign, child)
            if 1.0 in sides and -1.0 in sides:
                hints[index] = (sides[1.0], sides[-1.0])
                break
    return hints


def _facing_from_sides(limbs, roles, idle_positions):
    """Horizontal forward direction from named left/right limb pairs, or None.

    Game models have +X on the character's left, +Y up and +Z forward, so forward is
    (left minus right) x up. Shoulders and thighs are named Left/Right on almost every
    character, which makes this sturdier than the toes (a foot can be heavier at the heel)."""
    lateral = [0.0, 0.0, 0.0]
    used = 0
    for wanted in ("upperarm", "thigh"):
        left = [i for i, limb in enumerate(limbs) if roles[i] == wanted and _side_sign(limb.name) == 1.0]
        right = [i for i, limb in enumerate(limbs) if roles[i] == wanted and _side_sign(limb.name) == -1.0]
        if len(left) == 1 and len(right) == 1:
            vector = sub(idle_positions[left[0]], idle_positions[right[0]])
            vector[1] = 0.0
            if length(vector) > 1e-6:
                lateral = add(lateral, unit(vector))
                used += 1
    if used == 0 or length(lateral) < 0.5 * used:
        return None
    forward = cross(lateral, _UP)
    forward[1] = 0.0
    return unit(forward) if length(forward) > 1e-9 else None


def _facing_from_feet(roles, idle_rotations, foot_toe_hints):
    """Horizontal direction the toes point in the idle pose, or None when it cannot be told.

    foot_toe_hints[limb_index] is the centroid of the foot's vertices in the foot limb's own frame. Measured from the
    ankle joint it points towards the toes (and down), whatever the limb's local axes are."""
    if not foot_toe_hints:
        return None
    total, used = [0.0, 0.0, 0.0], 0
    for index, hint in foot_toe_hints.items():
        if roles[index] != "foot":
            continue
        toe = mv(idle_rotations[index], hint)
        horizontal = [toe[0], 0.0, toe[2]]
        if length(horizontal) < 0.1 * max(length(toe), 1e-9):
            continue
        total = add(total, unit(horizontal))
        used += 1
    if used == 0 or length(total) < 0.3 * used:
        return None
    return unit(total)


_AXES = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
_UP, _DOWN = [0.0, 1.0, 0.0], [0.0, -1.0, 0.0]
_LEFT, _FORWARD = [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]


def _snap_axis(rotation, target, min_dot=0.3, exclude=None):
    """Signed local unit axis whose world image points most nearly along target (None if all are far off).
    exclude: a local axis (either sign) that may not be chosen."""
    target = unit(target)
    best, best_dot = None, min_dot
    for axis in _AXES:
        if exclude is not None and abs(dot(axis, exclude)) > 0.5:
            continue
        world = mv(rotation, axis)
        for sign in (1.0, -1.0):
            value = sign * dot(world, target)
            if value > best_dot:
                best, best_dot = [sign * component for component in axis], value
    return best


def _align_two(rotation, primary_local, primary_target, secondary_local=None, secondary_target=None):
    """Rotate a world rotation so primary_local points exactly along primary_target, then twist about that
    target so secondary_local points as nearly as possible along secondary_target."""
    primary_world = mv(rotation, primary_local)
    if length(primary_world) < 1e-9:
        return rotation
    rotation = mm(rotation_between(primary_world, primary_target), rotation)
    if secondary_local is None or secondary_target is None:
        return rotation
    axis = unit(primary_target)
    secondary_world = mv(rotation, secondary_local)
    source = sub(secondary_world, [axis[k] * dot(secondary_world, axis) for k in range(3)])
    target = sub(secondary_target, [axis[k] * dot(secondary_target, axis) for k in range(3)])
    if length(source) < 1e-9 or length(target) < 1e-9:
        return rotation
    angle = math.atan2(dot(cross(source, target), axis), dot(source, target))
    if abs(angle) < 1e-12:
        return rotation
    return mm(axis_angle(axis, angle), rotation)


def _yaw_of(rotation_before, rotation_after, local_axis):
    before, after = mv(rotation_before, local_axis), mv(rotation_after, local_axis)
    if math.hypot(before[0], before[2]) < 1e-9 or math.hypot(after[0], after[2]) < 1e-9:
        return 0.0
    return math.degrees(
        math.atan2(-after[2], after[0]) - math.atan2(-before[2], before[0])
    )


def _limb_axis(trans, max_angle_degrees=25.0):
    """Local limb axis to straighten: the principal axis nearest the child offset when it is within
    max_angle_degrees of one (so a torso stands upright even if the neck joint sits a little behind it),
    otherwise the child offset itself."""
    direction = unit(trans)
    limit = math.cos(math.radians(max_angle_degrees))
    for axis in _AXES:
        value = dot(direction, axis)
        if abs(value) >= limit:
            return [component * (1.0 if value > 0 else -1.0) for component in axis]
    return direction


def _chain_child(limbs, roles, children, index):
    """Child joint the limb points at in a T-pose, with the target direction kind."""
    role = roles[index]
    rule = _RETARGET.get(role)
    if rule is not None:
        child = main_child(limbs, roles, children, index, rule[0])
        if child is not None:
            return child, rule[1]
    if role == "torso":
        # A waist limb hangs from the root down to the pelvis.
        child = main_child(limbs, roles, children, index, "pelvis")
        if child is not None:
            return child, "down"
    return None, None


def tpose(
    limbs,
    order="XYZ",
    roles=None,
    foot_toe_hints=None,
    align_facing=True,
    body_axis_hints=None,
):
    """Return T-pose world rotations, joint positions, and retargeting metadata.

    The limbs carry the IDLE pose's local rotations. One top-down pass rewrites each limb's world rotation and
    places every child from its already-corrected parent, so the result is always a consistent forward-kinematic
    pose (positions[child] == positions[parent] + rotations[parent] @ trans[child]).

    Targets, in game space (+Y up, +Z forward, +X the character's left):
      * pelvis/torso/waist: chain direction straight up/down; lateral axis (left minus right shoulder or thigh,
        from body_axis_hints) along +X.
      * neck: up, with its most-forward local axis twisted to +Z.
      * head: level and square, starting from how the idle pose holds it: most-forward local axis along +Z,
        most-lateral along +X.
      * upper arm/forearm: along +X/-X; upper leg/shin: straight down; each untwisted so its most-forward local
        axis points along +Z.
      * foot: squared on its own axes, long axis (nearest the toes) along +Z and height axis straight down,
        so mirrored left/right foot meshes come out mirror-symmetric.
      * hand: keeps its modelled wrist angle but is squared to the arm (no idle roll or skew).
      * unclassified limbs (hat, sheath) keep their idle rotation relative to their parent.

    foot_toe_hints (optional): {foot limb index: centroid of the foot's vertices in the foot's own frame}. It picks
    which local axis is the toe axis, and when there are no lateral body hints the averaged toe direction turns the
    whole pose to face +Z."""
    roles = roles or classify(limbs)
    if len(roles) != len(limbs):
        raise ValueError("There must be one role per limb")
    children = children_of(limbs)
    idle_rotations, idle_positions = pose(limbs, order)
    if body_axis_hints is None:
        body_axis_hints = lateral_axis_hints(limbs, roles) if align_facing else {}
    if not align_facing:
        body_axis_hints = {}

    facing = _facing_from_sides(limbs, roles, idle_positions)
    if facing is None:
        facing = _facing_from_feet(roles, idle_rotations, foot_toe_hints)
    yaw = math.atan2(-facing[0], facing[2]) if align_facing and facing is not None else 0.0
    turn = _rot_y(yaw)

    lateral_local = {}
    for index, (left, right) in body_axis_hints.items():
        vector = sub(idle_positions[left], idle_positions[right])
        if length(vector) > 1e-9:
            lateral_local[index] = mv(transpose(idle_rotations[index]), vector)

    rotations, positions = [None] * len(limbs), [None] * len(limbs)
    retargeted, side_directions, body_yaw_degrees = [], {}, {}
    for index in topo_order(limbs):
        limb = limbs[index]
        role = roles[index]
        local = local_matrix(limb, order)
        if limb.parent < 0:
            positions[index] = mv(turn, limb.trans)
            rotations[index] = mm(turn, local)
        else:
            positions[index] = add(
                positions[limb.parent], mv(rotations[limb.parent], limb.trans)
            )
            rotations[index] = mm(rotations[limb.parent], local)
        before = rotations[index]

        if role == "foot":
            rotations[index] = mm(turn, idle_rotations[index])
            retargeted.append(index)
            continue

        child, kind = _chain_child(limbs, roles, children, index)
        if child is not None and length(limbs[child].trans) < 1e-9:
            child = None
        target = None
        if child is not None:
            if kind == "up":
                target = _UP
            elif kind == "down":
                target = _DOWN
            else:
                ancestor = index
                while ancestor >= 0 and roles[ancestor] != "upperarm":
                    ancestor = limbs[ancestor].parent
                sign = _side_sign(limbs[ancestor].name) if ancestor >= 0 else None
                if sign is None and ancestor >= 0 and limbs[ancestor].parent >= 0:
                    offset = positions[ancestor][0] - positions[limbs[ancestor].parent][0]
                    sign = 1.0 if offset >= 0 else -1.0
                if sign is not None:
                    target = [sign, 0.0, 0.0]
                    side_directions[ancestor] = target

        primary = _limb_axis(limbs[child].trans) if child is not None else None
        if role in ("pelvis", "torso") and index in lateral_local:
            if target is not None:
                rotations[index] = _align_two(
                    rotations[index], primary, target, lateral_local[index], _LEFT
                )
            else:
                up_axis = _snap_axis(
                    _align_two(rotations[index], lateral_local[index], _LEFT), _UP
                )
                rotations[index] = _align_two(
                    rotations[index], lateral_local[index], _LEFT, up_axis, _UP
                )
            body_yaw_degrees[index] = _yaw_of(before, rotations[index], lateral_local[index])
        elif role == "head":
            # Characters hold their head roughly level while idling, whatever their back does,
            # so the idle pose (not the straightened neck) tells which side of it is up.
            rotations[index] = mm(turn, idle_rotations[index])
            forward_axis = _snap_axis(rotations[index], _FORWARD)
            if forward_axis is not None:
                aligned = _align_two(rotations[index], forward_axis, _FORWARD)
                lateral_axis = _snap_axis(aligned, _LEFT)
                rotations[index] = _align_two(
                    rotations[index], forward_axis, _FORWARD, lateral_axis, _LEFT
                )
                body_yaw_degrees[index] = _yaw_of(before, rotations[index], forward_axis)
        elif role == "hand":
            ancestor = limbs[index].parent
            while ancestor >= 0 and roles[ancestor] != "upperarm":
                ancestor = limbs[ancestor].parent
            side = side_directions.get(ancestor)
            if side is None:
                continue
            # Square the hand to the straightened arm while keeping its modelled wrist angle.
            side_axis = _snap_axis(rotations[index], side)
            forward_axis = _snap_axis(rotations[index], _FORWARD)
            if side_axis is None or forward_axis is None or abs(dot(side_axis, forward_axis)) > 0.5:
                continue
            rotations[index] = _align_two(
                rotations[index], side_axis, side, forward_axis, _FORWARD
            )
        elif target is not None:
            aligned = _align_two(rotations[index], primary, target)
            forward_axis = _snap_axis(aligned, _FORWARD)
            rotations[index] = _align_two(
                rotations[index], primary, target, forward_axis, _FORWARD
            )
        else:
            continue
        retargeted.append(index)

    feet_yaw_aligned = []
    if align_facing:
        foot_toe_hints = foot_toe_hints or {}
        for index, role in enumerate(roles):
            if role != "foot":
                continue
            # Square the foot on its own axes: the local axis nearest straight down becomes exactly down and the
            # long axis nearest the toes becomes exactly forward. Left and right foot meshes are mirror images,
            # so this lands them mirror-symmetric (aiming the vertex centroid would not: a foot is wider on one
            # side, which pulls the centroid sideways and over-turns the foot).
            down_axis = _snap_axis(rotations[index], _DOWN, min_dot=0.0)
            toe = mv(rotations[index], foot_toe_hints[index]) if index in foot_toe_hints else list(_FORWARD)
            toe[1] = 0.0
            # The toe centroid only picks the axis; a heel-heavy foot can put it behind the
            # ankle, and the foot must not be turned round.
            if length(toe) < 1e-9 or dot(toe, _FORWARD) < 0.0:
                toe = list(_FORWARD)
            forward_axis = _snap_axis(rotations[index], toe, min_dot=0.0, exclude=down_axis)
            if down_axis is None or forward_axis is None:
                continue
            rotations[index] = _align_two(
                rotations[index], forward_axis, _FORWARD, down_axis, _DOWN
            )
            feet_yaw_aligned.append(index)

    return rotations, positions, {
        "roles": roles,
        "retargeted": retargeted,
        "side_dir": side_directions,
        "feet_yaw_aligned": feet_yaw_aligned,
        "yaw_aligned": list(body_yaw_degrees),
        "body_yaw_degrees": body_yaw_degrees,
        "facing": facing,
        "yaw_degrees": math.degrees(yaw),
        "bone_vectors": bone_vectors(
            limbs, rotations, positions, roles, foot_toe_hints
        ),
    }


def bone_vectors(limbs, rotations, positions, roles=None, foot_toe_hints=None):
    """Game-space head-to-tail vector for drawing each limb as a bone.

    Chain limbs point along their straightened limb axis, as far as their chain child (so a head never points at a hat or a torso at a shoulder), the head
    points straight up, feet point at their toes, and other limbs follow their local +X axis (the limb axis in
    these skeletons) with a length taken from their own offset or their parent's bone."""
    roles = roles or classify(limbs)
    children = children_of(limbs)
    foot_toe_hints = foot_toe_hints or {}
    vectors = [None] * len(limbs)
    for index in topo_order(limbs):
        limb = limbs[index]
        parent_length = length(vectors[limb.parent]) if limb.parent >= 0 else 0.0
        fallback_length = max(length(limb.trans), 0.5 * parent_length, 1.0)
        child, _kind = _chain_child(limbs, roles, children, index)
        vector = None
        thighs = [c for c in children[index] if roles[c] == "thigh"]
        if limb.parent < 0:
            reach = max((length(other.trans) for other in limbs), default=1.0)
            vector = [0.0, max(0.1 * reach, 1.0), 0.0]
        elif roles[index] == "pelvis" and child is None and len(thighs) >= 2:
            middle = [sum(positions[c][k] for c in thighs) / len(thighs) for k in range(3)]
            vector = sub(middle, positions[index])
            if abs(vector[1]) > 0.5 * length(vector):
                vector = [0.0, vector[1], 0.0]
        elif child is not None:
            reach = length(sub(positions[child], positions[index]))
            direction = mv(rotations[index], _limb_axis(limbs[child].trans))
            vector = [component * reach for component in unit(direction)]
        elif roles[index] == "head":
            farthest = max(
                (length(sub(positions[c], positions[index])) for c in children[index]),
                default=0.0,
            )
            vector = [0.0, max(farthest, fallback_length), 0.0]
        elif roles[index] == "hand" and limb.parent >= 0 and parent_length > 1e-9:
            direction = unit(vectors[limb.parent])
            vector = [component * fallback_length for component in direction]
        elif roles[index] == "foot" and index in foot_toe_hints:
            toe = mv(rotations[index], foot_toe_hints[index])
            toe[1] = 0.0
            axis = _snap_axis(rotations[index], toe, min_dot=0.0) if length(toe) > 1e-9 else None
            if axis is not None:
                reach = 2.0 * abs(dot(foot_toe_hints[index], axis))
                vector = [component * reach for component in mv(rotations[index], axis)]
        elif children[index]:
            farthest = max(children[index], key=lambda c: length(sub(positions[c], positions[index])))
            candidate = sub(positions[farthest], positions[index])
            if length(candidate) >= 0.25 * fallback_length:
                vector = candidate
        if vector is None or length(vector) < 1e-6:
            direction = mv(rotations[index], (1.0, 0.0, 0.0))
            vector = [component * fallback_length for component in direction]
        vectors[index] = vector
    return vectors


def local_rotations(limbs, rotations):
    """Return local matrices corresponding to a set of world rotations."""
    return [
        rotations[index]
        if limb.parent < 0
        else mm(transpose(rotations[limb.parent]), rotations[index])
        for index, limb in enumerate(limbs)
    ]


__all__ = [
    "Limb",
    "bone_vectors",
    "choose_order",
    "lateral_axis_hints",
    "parents_from_child_sibling",
    "tpose",
]
