"""Where the game puts its actors (people, rocks, bushes, crates...) in a scene's rooms. Read only."""

import math
import struct

from .actor_names import ACTOR_NAMES

_ACTOR_LIST, _ALTERNATE_HEADERS, _MESH, _END = 0x01, 0x18, 0x0A, 0x14
# The other commands a room can have: how many bytes they take, or for a list ("I": its length comes first) an entry.
_FIXED = {0x05: 4, 0x07: 3, 0x08: 6, 0x10: 3, 0x11: 4, 0x12: 2, 0x15: 3, 0x16: 1, 0x19: 0}
_LISTS = {0x00: 16, 0x06: 2, 0x0B: 2, 0x0C: 13, 0x0E: 16, 0x0F: 22, 0x13: 2, 0x1B: 16, 0x1E: 10}


class _Reader:
    def __init__(self, data):
        self.data, self.at = data, 0x40

    def read(self, layout):
        values = struct.unpack_from("<" + layout, self.data, self.at)
        self.at += struct.calcsize("<" + layout)
        return values if len(values) > 1 else values[0]

    def string(self):
        length = self.read("I")
        if length > len(self.data) - self.at:
            raise ValueError("a name is cut off")
        raw = self.data[self.at:self.at + length]
        self.at += length
        return raw.decode("utf-8").removeprefix("__OTR__")


def _skip_mesh(reader):
    _data, kind = reader.read("bb")
    if kind == 1:  # a painted background
        reader.read("B")
        reader.string(), reader.string()
        for _ in range(reader.read("I")):
            reader.read("HB")
            reader.string()
            reader.read("IIHHBBHH")
        reader.read("b")
        reader.string(), reader.string()
        return
    for _ in range(reader.read("B")):
        reader.read("b" if kind == 0 else "b4h")
        reader.string(), reader.string()


def parse_room(data):
    """``(actors, alternate header paths)`` of a room. An actor: ``id``, ``name``, ``position`` (game units),
    ``turn`` (degrees about +Y) and ``params``."""
    reader, actors, others = _Reader(data), [], []
    for _ in range(reader.read("I")):
        command = reader.read("i")
        if command == _ACTOR_LIST:
            for _ in range(reader.read("I")):
                number, x, y, z, _rx, ry, _rz, params = reader.read("H6hH")
                number &= 0x1FFF  # above: which turns are turns
                turn = (ry >> 7) & 0x1FF  # below: the days it's there
                actors.append({
                    "id": number, "name": ACTOR_NAMES.get(number, f"Actor {number:03X}"),
                    "position": (x, y, z), "turn": turn, "params": params,
                })
        elif command == _ALTERNATE_HEADERS:
            others.extend(filter(None, [reader.string() for _ in range(reader.read("I"))]))
        elif command == _MESH:
            _skip_mesh(reader)
        elif command == _END:
            break
        elif command in _FIXED:
            reader.at += _FIXED[command]
        elif command in _LISTS:
            size = reader.read("I") * _LISTS[command]
            reader.at += size
        elif command == 0x1A:
            reader.string()
        else:
            raise ValueError(f"unknown command {command:02X}")
    return actors, others


def scene_actors(archive, scene, resource_folder="scenes/nonmq"):
    """Every place an actor has in a scene in normal play, each once. A room's other headers are for cutscenes only
    (Play_Init uses them when a cutscene asks for one), so what they list isn't there when the player is."""
    start = f"{resource_folder}/{scene}/{scene}_room_"
    found = {}
    for path in sorted(name for name in archive.names if name.startswith(start) and name[len(start):].isdigit()):
        for actor in parse_room(archive.read_entry(path))[0]:
            found.setdefault((actor["id"], actor["position"], actor["params"]), actor)
    return list(found.values())


# What stands around in a scene, as opposed to people, creatures and things that only matter to the game.
PLANTS = {0x090, 0x10D, 0x171}
TREES = {0x041, 0x229}
SCENERY = PLANTS | TREES | {
    0x081, 0x082, 0x091, 0x092, 0x099, 0x0A8, 0x0B0, 0x0B3, 0x0E5, 0x0EF, 0x07C, 0x13E, 0x183, 0x1B9, 0x1DC, 0x1F9,
    0x22D, 0x23B,
}
_RING = [(0.0, 0.0)] + [(80.0, turn * 45.0) for turn in range(8)]
_SCATTER = [(distance, angle * 360.0 / 65536.0) for distance, angle in (
    (40, 0x0666), (40, 0x2CCC), (40, 0x5999), (40, 0x8667), (20, 0xC000), (80, 0x1333),
    (80, 0x4000), (80, 0x6CCC), (80, 0x9334), (80, 0xACCD), (80, 0xC667), (60, 0xE000),
)]


def _patch(actor):
    """``(number, offsets)`` of what a patch grows, as ObjGrassUnit_Init, EnKusa2 and ObjMure2 place it."""
    if actor["id"] == 0x10D:
        return 0x090, _SCATTER if actor["params"] & 1 else _RING
    if actor["id"] == 0x171:
        return 0x090, _RING
    if actor["id"] == 0x0B3:
        kind = actor["params"] & 3
        if kind == 1:
            return 0x090, [(distance, -angle) for distance, angle in _SCATTER]
        return (0x090, _RING) if kind == 0 else (0x0B0, _RING[1:])
    return None


def single_things(actors, floor=None):
    """The actors with every patch replaced by what grows in it, each place once. ``floor(x, y, z)`` gives the height
    of the ground near a point, or None."""
    found = {}
    for actor in actors:
        patch = _patch(actor)
        x, y, z = actor["position"]
        if patch is None:
            things = [actor]
        else:
            number, offsets = patch
            things = []
            for distance, angle in offsets:
                angle = math.radians(angle + actor["turn"])
                at = (x + math.cos(angle) * distance, y, z + math.sin(angle) * distance)
                height = floor(*at) if floor is not None else y
                if height is not None:
                    things.append({**actor, "id": number, "name": ACTOR_NAMES[number], "position": (at[0], height, at[2])})
        for thing in things:
            found.setdefault((thing["id"], tuple(round(value) for value in thing["position"])), thing)
    return list(found.values())
