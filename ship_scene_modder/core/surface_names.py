"""What a map's collision surface types do, in words. The game keeps them as numbers, different in every map."""

from collections import Counter
from dataclasses import dataclass

from .actors import _Reader

# Where the game's entrances lead (the upper bits of an entrance number).
MAPS = {
    0x00: "The Mayor's Residence", 0x01: "Majora's Lair", 0x02: "Magic Hags' Potion Shop",
    0x03: "Mama's House & Barn", 0x04: "Honey & Darling's Shop", 0x05: "Beneath the Graveyard",
    0x06: "Southern Swamp (Clear)", 0x07: "Curiosity Shop", 0x0A: "Lone Peak Shrine & Grottos",
    0x0E: "Cutscene Scene", 0x10: "Ikana Canyon", 0x11: "Pirates' Fortress", 0x12: "Milk Bar",
    0x13: "Stone Tower Temple", 0x14: "Treasure Chest Shop", 0x15: "Inverted Stone Tower Temple",
    0x16: "Clock Tower Rooftop", 0x17: "Before Clock Town", 0x18: "Woodfall Temple", 0x19: "Path to Mountain Village",
    0x1A: "Ancient Castle of Ikana", 0x1B: "Deku Scrub Playground", 0x1C: "Odolwa's Lair",
    0x1D: "Town Shooting Gallery", 0x1E: "Snowhead Temple", 0x1F: "Milk Road", 0x20: "Pirates' Fortress Interior",
    0x21: "Swamp Shooting Gallery", 0x22: "Pinnacle Rock", 0x23: "Fairy's Fountain", 0x24: "Swamp Spider House",
    0x25: "Oceanside Spider House", 0x26: "Astral Observatory", 0x27: "Moon Deku Trial", 0x28: "Deku Palace",
    0x29: "Mountain Smithy", 0x2A: "Termina Field", 0x2B: "Post Office", 0x2C: "Marine Research Lab",
    0x2D: "Beneath Graveyard and Dampe's House", 0x2F: "Goron Shrine", 0x30: "Zora Hall", 0x31: "Trading Post",
    0x32: "Romani Ranch", 0x33: "Twinmold's Lair", 0x34: "Great Bay Coast", 0x35: "Zora Cape", 0x36: "Lottery Shop",
    0x38: "Pirates' Fortress Moat", 0x39: "Fisherman's Hut", 0x3A: "Goron Shop", 0x3B: "Deku King's Chamber",
    0x3C: "Moon Goron Trial", 0x3D: "Road to Southern Swamp", 0x3E: "Doggy Racetrack", 0x3F: "Cucco Shack",
    0x40: "Ikana Graveyard", 0x41: "Goht's Lair", 0x42: "Southern Swamp (poison)", 0x43: "Woodfall",
    0x44: "Moon Zora Trial", 0x45: "Goron Village (spring)", 0x46: "Great Bay Temple", 0x47: "Waterfall Rapids",
    0x48: "Beneath the Well", 0x49: "Zora Hall Rooms", 0x4A: "Goron Village (winter)", 0x4B: "Goron Graveyard",
    0x4C: "Sakon's Hideout", 0x4D: "Mountain Village (winter)", 0x4E: "Ghost Hut", 0x4F: "Deku Shrine",
    0x50: "Road to Ikana", 0x51: "Swordsman's School", 0x52: "Music Box House", 0x53: "Igos du Ikana's Lair",
    0x54: "Tourist Information", 0x55: "Stone Tower", 0x56: "Inverted Stone Tower", 0x57: "Mountain Village (spring)",
    0x58: "Path to Snowhead", 0x59: "Snowhead", 0x5A: "Path to Goron Village (winter)",
    0x5B: "Path to Goron Village (spring)", 0x5C: "Gyorg's Lair", 0x5D: "Secret Shrine", 0x5E: "Stock Pot Inn",
    0x5F: "Great Bay Cutscene", 0x60: "Clock Tower Interior", 0x61: "Woods of Mystery", 0x62: "Lost Woods (Intro)",
    0x63: "Moon Link Trial", 0x64: "The Moon", 0x65: "Bomb Shop", 0x66: "Giants' Chamber", 0x67: "Gorman Track",
    0x68: "Goron Racetrack", 0x69: "East Clock Town", 0x6A: "West Clock Town", 0x6B: "North Clock Town",
    0x6C: "South Clock Town", 0x6D: "Laundry Pool",
}

MATERIALS = (
    "Dirt", "Sand", "Stone", "Shallow dirt", "Shallow water", "Deep water", "Tall grass", "Lava", "Grass",
    "Wooden planks", "Wood", "Soft dirt", "Ice", "Carpet", "Snow",
)
WALLS = {1: "ledge can't be climbed", 2: "ladder", 3: "ladder, upper end", 4: "can be climbed"}
FLOORS = {
    2: "burns", 3: "burns", 4: "Link sinks in a little", 5: "slippery", 6: "no damage from falling",
    7: "quicksand", 9: "burns", 12: "quicksand", 13: "Link sinks in a little", 14: "deep snow", 15: "deep snow",
}
EDGES = {
    1: "flip off the edge", 2: "spin off the edge", 6: "climb down the edge", 7: "Link stops at the edge",
    8: "Link stops at the edge", 9: "no jump at the edge", 11: "dive off the edge",
}
VOIDS = {5, 12, 13}
COMPASS = ("south", "south-east", "east", "north-east", "north", "north-west", "west", "south-west")

PLAIN, SPECIAL, WAYS_OUT = "Ground and Walls", "Special", "Ways Out"


@dataclass(frozen=True)
class SurfaceName:
    number: int  # the surface type
    name: str
    group: str
    faces: int  # how many of the game's faces have it, or one that does the same
    same: tuple  # every type that does the same, this one included
    flows: bool  # whether a face needs the game's mark for ground that carries Link along


def scene_exits(data):
    """The entrance numbers a map's exits lead to, from the scene's own file. Empty if they can't be found."""
    fixed = {0x05: 4, 0x07: 3, 0x08: 6, 0x10: 3, 0x11: 4, 0x12: 2, 0x15: 3, 0x16: 1, 0x19: 0}
    lists = {0x00: 16, 0x01: 16, 0x06: 2, 0x0B: 2, 0x0C: 13, 0x0E: 16, 0x0F: 22, 0x1B: 16, 0x1E: 10}
    try:
        reader = _Reader(data)
        for _ in range(reader.read("I")):
            command = reader.read("i")
            if command == 0x13:
                return [reader.read("H") for _ in range(reader.read("I"))]
            if command in fixed:
                reader.at += fixed[command]
            elif command in lists:
                count = reader.read("I")
                reader.at += count * lists[command]
            elif command in (0x03, 0x1A):
                reader.string()
            elif command in (0x04, 0x0D, 0x18):
                for _ in range(reader.read("I")):
                    reader.string()
                    reader.at += 8 if command == 0x04 else 0
            elif command == 0x02:
                for _ in range(reader.read("I")):
                    _kind, points = reader.read("HH")
                    reader.at += points * 6
            elif command == 0x1C:
                count, _scale = reader.read("IH")
                reader.at += count * 10
            elif command == 0x1F:
                for _ in range(reader.read("B")):
                    reader.string()
                    reader.at += 4
            else:
                return []
    except Exception:  # a file that isn't laid out this way: the names then do without
        return []
    return []


def describe(surface, exits=()):
    """``(name, group)`` of one surface type."""
    ways, looks = surface.word1, surface.word0  # the archive keeps the game's two words the other way round
    way_out, edge = ways >> 8 & 0x1F, ways >> 26 & 0xF
    if way_out:
        target = exits[way_out - 1] if way_out <= len(exits) else None
        if target == 0xFFFF:
            place = "where Link came in"
        else:
            place = MAPS.get(target >> 9, "another map") if target is not None else "another map"
        return f"Way out to {place}" + (", for falling in" if edge in VOIDS else ""), WAYS_OUT
    material = looks & 0xF
    traits = []
    if edge in VOIDS:
        traits.append("Link falls in and starts over")
    traits += [names[value] for names, value in (
        (WALLS, ways >> 21 & 0x1F), (FLOORS, ways >> 13 & 0x1F), (EDGES, edge),
    ) if value in names]
    if looks >> 4 & 3 == 1:
        traits.append("Link slides down it")
    if looks >> 18 & 7:
        traits.append("current to the " + COMPASS[round((looks >> 21 & 0x3F) / 8) % 8])
    if looks >> 17 & 1:
        traits.append("hookshot sticks to it")
    if ways >> 31:
        traits.append("no horses")
    name = MATERIALS[material] if material < len(MATERIALS) else "Ground"
    return ", ".join([name, *traits]), SPECIAL if traits else PLAIN


def surface_names(header, exits=()):
    """A map's surface types in words, the most used first. Types that only differ in things Link doesn't notice, such
    as the echo, are one entry: the one the game uses most."""
    used = Counter(polygon.surface_type for polygon in header.polygons)
    marked = Counter(polygon.surface_type for polygon in header.polygons if polygon.flags()[1] & 1)
    alike = {}
    for number, surface in enumerate(header.surface_types):
        way_out = surface.word1 >> 8 & 0x1F
        target = exits[way_out - 1] if 0 < way_out <= len(exits) else way_out
        alike.setdefault((*describe(surface, exits), target), []).append(number)
    # Two ways out to the same map can bring Link to different places there.
    repeated = Counter((name, group) for name, group, _target in alike)
    names, seen = [], Counter()
    for (name, group, _target), numbers in alike.items():
        if repeated[name, group] > 1:
            seen[name] += 1
            name = f"{name} ({seen[name]})"
        number = max(numbers, key=lambda n: (used[n], -n))
        names.append(SurfaceName(
            number, name, group, sum(used[n] for n in numbers), tuple(numbers), marked[number] * 2 > used[number],
        ))
    order = (PLAIN, SPECIAL, WAYS_OUT)
    return sorted(names, key=lambda entry: (order.index(entry.group), -entry.faces, entry.name))
