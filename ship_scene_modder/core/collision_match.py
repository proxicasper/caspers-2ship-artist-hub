"""Collision that follows the edited scene: which collision faces lie where the drawn scene was reshaped, and what
takes their place. Everything is in game units, triangles as (N, 3, 3) arrays."""

from dataclasses import dataclass

import numpy as np

from .col_codec import CEILING_THRESHOLD, FLOOR_THRESHOLD

NEAR = 20.0  # collision and the surface drawn over it are rarely further apart than this
FAR = 60.0  # rough floors can be further: old ground left over new ground would hold Link up in the air
SMALLEST = 60.0  # faces that were only partly reshaped are cut up into pieces about this size
FACING = 0.5  # and look the same way
NO_MATERIAL = -1


@dataclass
class Match:
    keep: np.ndarray  # for each collision face: it stays whole
    added: np.ndarray  # the new faces, (N, 3, 3), with what is left of faces that were only partly replaced
    source: np.ndarray  # for each new face: the face it takes its surface type from, of `earlier` and then `collision`


def _unit_normals(triangles):
    normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    lengths = np.linalg.norm(normals, axis=1)
    return normals / np.maximum(lengths, 1e-9)[:, None], lengths / 2


def _kinds(normals):
    """0 floor, 1 wall, 2 ceiling, as the game sorts them."""
    return np.where(normals[:, 1] > FLOOR_THRESHOLD, 0, np.where(normals[:, 1] < CEILING_THRESHOLD, 2, 1))


def _samples(triangles, spacing=60.0, most=12):
    """Points spread inside each triangle, and the triangle each belongs to."""
    sides = np.linalg.norm(triangles - np.roll(triangles, 1, axis=1), axis=2)
    steps = np.clip(np.ceil(sides.max(axis=1, initial=0) / spacing), 2, most).astype(np.int64)
    points, owners = [np.zeros((0, 3))], [np.zeros(0, dtype=np.int64)]
    for step in np.unique(steps):
        numbers = np.flatnonzero(steps == step)
        i, j = (grid.ravel() for grid in np.mgrid[0:step, 0:step])
        inside = i + j < step
        u, v = (i[inside] + 1 / 3) / step, (j[inside] + 1 / 3) / step
        weights = np.stack((1 - u - v, u, v), axis=1)
        points.append(np.einsum("pc,tcx->tpx", weights, triangles[numbers]).reshape(-1, 3))
        owners.append(np.repeat(numbers, len(weights)))
    return np.concatenate(points), np.concatenate(owners)


def _distance(points, triangle):
    """From each point to one triangle."""
    a, b, c = triangle
    normal = np.cross(b - a, c - a)
    square = normal @ normal
    best = np.full(len(points), np.inf)
    inside = np.full(len(points), square > 1e-9)
    for start, end in ((a, b), (b, c), (c, a)):
        edge, away = end - start, points - start
        along = np.clip(away @ edge / max(edge @ edge, 1e-9), 0, 1)
        best = np.minimum(best, np.linalg.norm(away - along[:, None] * edge, axis=1))
        inside &= np.cross(edge, away) @ normal >= 0
    if inside.any():
        best[inside] = np.abs((points[inside] - a) @ normal) / np.sqrt(square)
    return best


def _nearest(points, facing, triangles, reach=NEAR):
    """The distance from each point to the nearest triangle looking the same way, and which that is (inf and -1 when
    none is within reach)."""
    best, which = np.full(len(points), np.inf), np.full(len(points), -1)
    normals, areas = _unit_normals(triangles)
    order = np.argsort(points[:, 0])  # only the points beside a triangle are looked at
    beside, facing = points[order], facing[order]
    lows, highs = triangles.min(axis=1) - reach, triangles.max(axis=1) + reach
    starts, ends = np.searchsorted(beside[:, 0], lows[:, 0]), np.searchsorted(beside[:, 0], highs[:, 0], "right")
    for number, triangle in enumerate(triangles):
        near = np.arange(starts[number], ends[number])
        if areas[number] < 1e-6 or not len(near):
            continue
        for axis in (2, 1):
            here = beside[near, axis]
            near = near[(here >= lows[number, axis]) & (here <= highs[number, axis])]
        near = order[near[facing[near] @ normals[number] > FACING]]
        if not len(near):
            continue
        distance = _distance(points[near], triangle)
        closer = (distance <= reach) & (distance < best[near])
        best[near[closer]], which[near[closer]] = distance[closer], number
    return best, which


def _keys(triangles):
    return [tuple(sorted(map(tuple, triangle))) for triangle in np.rint(triangles).astype(np.int64).tolist()]


def solid_materials(triangles, materials, collision, share=0.25):
    """The materials with collision on a good part of them: the rest is things Link passes through. Counted by area
    and by triangles, as a huge sea floor can share its sand with the beach."""
    normals, areas = _unit_normals(triangles)
    points, owners = _samples(triangles)
    covered = np.isfinite(_nearest(points, normals[owners], collision)[0])
    part = 1 / np.bincount(owners, minlength=len(triangles))[owners]
    solid = set()
    for material in np.unique(materials):
        here = materials[owners] == material
        if any(
            weight[here & covered].sum() > share * weight[here].sum() for weight in (part, part * areas[owners])
        ):
            solid.add(int(material))
    return solid


def _quarters(triangles):
    """Each triangle as four, and which one each is from."""
    a, b, c = (triangles[:, corner] for corner in range(3))
    ab, bc, ca = np.rint((a + b) / 2), np.rint((b + c) / 2), np.rint((c + a) / 2)
    quarters = np.concatenate([np.stack(part, axis=1) for part in (
        (a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca),
    )])
    fine = _unit_normals(quarters)[1] > 1e-6
    return quarters[fine], np.tile(np.arange(len(triangles)), 4)[fine]


def _upon(points, triangles):
    """Which points lie right over or under (or, for walls, right at) one of these triangles."""
    flat = np.array([1.0, 0.02, 1.0])  # so ground raised or lowered by 50 units counts as 1 unit away
    upon = np.zeros(len(points), dtype=bool)
    for triangle in triangles:
        upon |= _distance(points * flat, triangle * flat) <= 2.0
    return upon


def _along(added, special):
    """The new faces, cut up where they cross the edge of a special one: a large triangle must not carry the way to
    another map out onto the beach."""
    done = [np.zeros((0, 3, 3))]
    while len(added):
        points, owners = _samples(added, 30.0)
        share = np.bincount(owners, weights=_upon(points, special), minlength=len(added))
        share /= np.bincount(owners, minlength=len(added))
        longest = np.linalg.norm(added - np.roll(added, 1, axis=1), axis=2).max(axis=1)
        split = (share > 0) & (share < 1) & (longest > SMALLEST)
        done.append(added[~split])
        added = _quarters(added[split])[0]
    return np.concatenate(done)


def _cut(collision, edited, removed, unchanged, new):
    """Sorts the collision into what stays and what was reshaped. Returns which faces stay whole, the pieces left of
    the others, the face each piece is from, and the pieces to replace."""
    keep = np.ones(len(collision), dtype=bool)
    pieces, left, origins, gone = collision, [np.zeros((0, 3, 3))], [np.zeros(0, dtype=np.int64)], [np.zeros((0, 3, 3))]
    faces = np.arange(len(collision))
    while len(pieces):
        points, owners = _samples(pieces)
        normals = _unit_normals(pieces)[0]
        facing = normals[owners]
        same = _nearest(points, facing, unchanged, FAR)[0]
        changed = _nearest(points, facing, removed, FAR)[0]
        by_hand = np.flatnonzero(edited[faces[owners]])
        changed[by_hand] = np.minimum(
            changed[by_hand], _nearest(points[by_hand], facing[by_hand], new, FAR)[0]
        )
        reach = np.where(_kinds(normals) == 0, FAR, NEAR)[owners]
        hit = (changed <= reach) & (changed <= same + 0.5)
        share = np.bincount(owners, weights=hit, minlength=len(pieces)) / np.bincount(owners, minlength=len(pieces))
        longest = np.linalg.norm(pieces - np.roll(pieces, 1, axis=1), axis=2).max(axis=1)
        split = (share > 0) & (share < 1) & (longest > SMALLEST)
        replaced = (share > 0) & ~split
        keep[faces[share > 0]] = False
        gone.append(pieces[replaced])
        left.append(pieces[share == 0])
        origins.append(faces[share == 0])
        pieces, whole = _quarters(pieces[split])
        faces = faces[split][whole]
    left, origins = np.concatenate(left), np.concatenate(origins)
    cut = ~keep[origins]
    return keep, left[cut], origins[cut], np.concatenate(gone)


def _slivers(triangles, rounded):
    """New faces so thin that rounding to whole units can tip them over: a strip of beach would become a wall."""
    normals, areas = _unit_normals(rounded)
    sides = np.linalg.norm(rounded - np.roll(rounded, 1, axis=1), axis=2).max(axis=1, initial=0)
    thin = 2 * areas / np.maximum(sides, 1e-9)
    tipped = _kinds(normals) != _kinds(_unit_normals(triangles)[0])
    return (thin < 1.5) | ((thin < 4.0) & tipped)


def _sources(added, collision, special, earlier):
    """For each new face the collision face nearest to its middle: of the same kind if there is one, and only right
    at the place if it does something special, such as taking Link to another map: there it comes first. Height counts
    for little, so ground that was raised or lowered keeps what it was. Of the first ``earlier`` faces, which an
    earlier match made, special ones don't count."""
    flat = np.array([1.0, 0.25, 1.0])
    middles = added.mean(axis=1) * flat
    kinds, old_kinds = _kinds(_unit_normals(added)[0]), _kinds(_unit_normals(collision)[0])
    best, source = np.full(len(added), np.inf), np.zeros(len(added), dtype=np.int64)
    for number, triangle in enumerate(collision * flat):
        if special[number] and number < earlier:
            continue
        distance = _distance(middles, triangle)
        if special[number]:
            distance = np.where(_upon(added.mean(axis=1), [collision[number]]), -1.0, distance + 1e7)
        distance[kinds != old_kinds[number]] += 1e6
        closer = distance < best
        best[closer], source[closer] = distance[closer], number
    return source


def match_collision(before, before_materials, now, now_materials, original, collision, polygons, earlier, special,
                    water=()):
    """Fits collision to the scene as it is drawn now.

    ``before`` and ``now`` are the game's triangles and the edited ones, with their materials (``NO_MATERIAL`` for
    the artist's own). ``original`` is the game's collision and ``collision`` what there is now; ``polygons`` says
    which of the game's each face is (-1: none). Faces moved by hand that lie off the scene go back to the game's
    shape first. ``earlier`` is what the last match added, only used for its surface types.
    ``special`` marks the faces of ``earlier`` and then ``collision`` that must not spread; ``water`` is materials
    that are never solid. Collision is replaced only where the drawn scene changed, so invisible walls and everything
    untouched stay."""
    solid = solid_materials(before, before_materials, original) - set(water) | {NO_MATERIAL}
    before = before[np.isin(before_materials, sorted(solid))]
    now = now[np.isin(now_materials, sorted(solid))]
    now = now[_unit_normals(np.rint(now))[1] > 1e-6]
    old_keys, now_keys = _keys(before), _keys(now)
    old_set, now_set = set(old_keys), set(now_keys)
    removed = before[np.array([key not in now_set for key in old_keys], dtype=bool)]
    new = np.array([key not in old_set for key in now_keys], dtype=bool)

    places = original[np.clip(polygons, 0, len(original) - 1)]
    edited = (polygons < 0) | (polygons >= len(original)) | (places != collision).any(axis=(1, 2))
    points, owners = _samples(collision)
    off = _nearest(points, _unit_normals(collision)[0][owners], now)[0] > 3.0
    back = edited & (polygons >= 0) & (polygons < len(original))
    back &= np.bincount(owners, weights=off, minlength=len(collision)) > 0
    collision = np.where(back[:, None, None], places, collision)
    edited &= ~back
    keep, pieces, origins, gone = _cut(collision, edited, removed, now[~new], now[new])

    # A replaced piece can reach a little past the reshaped part: what is drawn there takes over, so no hole is left.
    points, owners = _samples(now)
    facing = _unit_normals(now)[0][owners]
    stays = np.concatenate((collision[keep], pieces))
    bare = _nearest(points, facing, gone)[0] < _nearest(points, facing, stays)[0]
    back = np.flatnonzero(back & keep)
    keep[back] = False
    pieces, origins = np.concatenate((pieces, collision[back])), np.concatenate((origins, back))
    add = new.copy()
    add[owners[bare]] = True
    add &= ~_slivers(now, np.rint(now))
    _unique, first = np.unique(np.array(now_keys).reshape(len(now), 9)[add], axis=0, return_index=True)
    added = np.rint(now[add])[np.sort(first)]  # each once: scenes can draw the same ground for day and night
    if special[len(earlier):].any():
        added = _along(added, collision[special[len(earlier):]])
    source = _sources(added, np.concatenate((earlier, collision)), special, len(earlier))
    # A piece the last match left already keeps the type it has now, which may be chosen by hand.
    had = {key: number for number, key in enumerate(_keys(earlier))}
    kept = np.array([had.get(key, face + len(earlier)) for key, face in zip(_keys(pieces), origins)], dtype=np.int64)
    return Match(keep, np.concatenate((added, pieces)), np.concatenate((source, kept)))
