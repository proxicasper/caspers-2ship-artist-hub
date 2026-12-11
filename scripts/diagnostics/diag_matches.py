# Read-only. Run in Blender's Text Editor (Alt+P). Changes nothing.
# Shows how the objects in COLL relate to the original triangles, to find out why the
# write-back sees every original triangle as deleted.
import bpy, json, os
from collections import Counter, defaultdict

HOME = os.path.expanduser("~")
GAME_DIR = os.environ.get("SHIP_GAME_DIR", os.path.join(HOME, "2s2h"))  # 2S2H folder with mm.o2r and mods/
WORK_DIR = os.environ.get("SHIP_WORK_DIR", os.path.join(HOME, "2s2h_work"))  # JSON/PNG cache
SCENE = "Z2_CLOCKTOWER"
COLL = "Z2_CLOCKTOWER"
P = json.load(open(WORK_DIR + "/%s_prov.json" % SCENE))
nV = len(P["vertices"])
roots = set(r.split("/")[-1] for r in P["root_final"])

def canon(a, b, c):
    m = min(a, b, c)
    if a == m: return (a, b, c)
    if b == m: return (b, c, a)
    return (c, a, b)

want = Counter()
for f in P["faces"]:
    a, b, c = f[0], f[1], f[2]
    if a == b or b == c or a == c:
        continue
    want[canon(a, b, c)] += 1

import re
rows = []
tot = Counter()
hit_keys = set()
for o in bpy.data.collections[COLL].all_objects:
    if o.type != "MESH":
        continue
    me = o.data
    attr = me.attributes.get("orig_index")
    nvert, npoly = len(me.vertices), len(me.polygons)
    tris = sum(1 for p in me.polygons if len(p.vertices) == 3)
    tot["objects"] += 1
    tot["verts"] += nvert
    tot["polys"] += npoly
    tot["tris"] += tris
    if attr is None:
        tot["no attr"] += 1
        rows.append((npoly, o.name, nvert, npoly, tris, "NO orig_index", 0, 0))
        continue
    oi = [x.value for x in attr.data]
    uniq = len(set(oi))
    inrange = sum(1 for k in oi if 0 <= k < nV)
    hits = 0
    for p in me.polygons:
        if len(p.vertices) != 3:
            continue
        ks = [oi[v] for v in p.vertices]
        if min(ks) < 0 or max(ks) >= nV:
            continue
        key = canon(*ks)
        if key in want:
            hits += 1
            hit_keys.add(key)
    tot["hits"] += hits
    asc = last = 0
    last = -1
    for k in oi:
        if k > last:
            last = k
        else:
            asc += 1
    name_ok = re.sub(r"\.\d+$", "", o.name) in roots
    if not name_ok:
        tot["name not a root"] += 1
    rows.append((npoly, o.name, nvert, npoly, tris, "unique %d, in range %d, out of order %d, name %s" %
                 (uniq, inrange, asc, "ok" if name_ok else "NOT a root"), hits, name_ok))

rows.sort(reverse=True)
lines = ["%s: %d mesh objects, %d verts, %d polys (%d triangles)" % (COLL, tot["objects"], tot["verts"], tot["polys"], tot["tris"]),
         "original triangles in the game data: %d" % sum(want.values()),
         "Blender triangles matching an original by vertex indices: %d" % tot["hits"],
         "distinct original triangles still present: %d of %d" % (len(hit_keys), len(want)),
         "objects without orig_index: %d | names that are not a root list: %d" % (tot["no attr"], tot["name not a root"])]
for r in rows[:5]:
    lines.append("%s: %dv %dp, %d hits" % (r[1][-24:], r[2], r[3], r[6]))
print("\n".join(lines))
for r in rows:
    print("  %s | %d verts, %d polys, %d tris | %s | hits %d" % (r[1], r[2], r[3], r[4], r[5], r[6]))

def draw(self, context):
    for l in lines:
        self.layout.label(text=l)
bpy.context.window_manager.popup_menu(draw, title="match check", icon="INFO")
