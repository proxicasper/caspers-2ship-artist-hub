# Unified write-back for Z2_CLOCKTOWER. Run in Blender's Text Editor (Alt+P).
# Writes ONE mod archive (mods/9_clocktown_all.o2r) containing:
#   - vertices you moved and UVs you changed (original vertices),
#   - original triangles you deleted or flipped (they are neutralised in the display list),
#   - new triangles (loop cuts, extrusions, stairs, flipped faces ...) with new vertices,
#     split per UV so textures don't smear.
# mm.o2r is never modified. Delete the mod file to undo.
#
# Needs $SHIP_WORK_DIR/<SCENE>.json (what Blender was imported from) and
# $SHIP_WORK_DIR/<SCENE>_prov.json (run clocktown_export_prov.py once).
# Polygons must be triangles (select all, Ctrl+T) - quads and n-gons are skipped.
# New triangles are placed by material and position, not by object name, so joined or renamed
# objects are fine. REBUILD = True treats the whole collection as the new scene.
# Remove 9_clocktown_edit / _faces / _newverts from mods/ while using this one:
# archives that patch the same files override each other.
import bpy, json, os, re, struct, zipfile, bisect
from collections import defaultdict, Counter

HOME = os.path.expanduser("~")
GAME_DIR = os.environ.get("SHIP_GAME_DIR", os.path.join(HOME, "2s2h"))  # 2S2H folder with mm.o2r and mods/
WORK_DIR = os.environ.get("SHIP_WORK_DIR", os.path.join(HOME, "2s2h_work"))  # JSON/PNG cache
SCENE = "Z2_CLOCKTOWER"
COLL = "Z2_CLOCKTOWER.001"
GAME = GAME_DIR
O2R = GAME + "/mm.o2r"
MOD = GAME + "/mods/9_clocktown_all.o2r"
JSON_PATH = WORK_DIR + "/%s.json" % SCENE
PROV_PATH = WORK_DIR + "/%s_prov.json" % SCENE
DRY_RUN = True
S = 0.01                    # game units -> Blender units
TOL_POS = 0.5               # game units
TOL_UV = 1.0                # raw S10.5 units
MAX_DELETE_FRACTION = 0.5   # refuse to write if more than this share of the original triangles is gone
FORCE = False               # True = write even if one of the safety checks trips
REBUILD = False             # True = the collection IS the new scene: ignore orig_index, delete every
                            # original triangle, and add every triangle in the collection as new
FACE_NORMALS = True         # new vertices use their face's own normal (hard edges, crisp stairs). False = Blender's
                            # smoothed vertex normals, which blur lighting across sharp edges
NEW_COLOR = "normal"        # colour bytes of new vertices: "normal" = from Blender normals (lit surfaces),
                            # "nearest" = copy from the nearest original vertex of the target list (pre-lit)

# ---------------------------------------------------------------- data
D = json.load(open(JSON_PATH))
P = json.load(open(PROV_PATH))
if D["faces"] != P["faces"] or D["vertices"] != P["vertices"]:
    raise RuntimeError("%s.json and %s_prov.json disagree (different exporter run?). Nothing written." % (SCENE, SCENE))
V = P["vertices"]
mats = P["materials"]
faces0 = P["faces"]
face_src = P["face_src"]
root_final = P["root_final"]
vfiles = sorted(P["vertex_files"], key=lambda f: f[1])
bases = [f[1] for f in vfiles]
nV = len(V)

src = open(HOME + "/2ship2harkinian/libultraship/src/ship/utils/StrHash64.cpp").read()
start = src.index("CRC64_Table[256]")
table = [int(x, 16) for x in re.findall(r"0x[0-9A-Fa-f]{16}", src[start:src.index("};", start)])]
assert len(table) == 256
M64 = (1 << 64) - 1
def crc64(s):
    c = M64
    for b in s.encode():
        c = table[((c >> 56) ^ b) & 0xFF] ^ ((c << 8) & M64)
    return c

z = zipfile.ZipFile(O2R)
names = z.namelist()
by_hash = {crc64(n): n for n in names}
pre = "scenes/nonmq/%s/" % SCENE
BIG = {0x20, 0x31, 0x32, 0x33, 0x35, 0x36, 0x42}
direct = {}     # display list path -> [last texture, last palette] loaded by that list itself
plain_end = {}  # display list path -> ends with a plain END
for dn in names:
    if dn.startswith(pre) and "DL_" in dn:
        data = z.read(dn)
        tex = pal = None
        pos = 0x48
        while pos + 8 <= len(data):
            w0, w1 = struct.unpack_from("<II", data, pos)
            op = w0 >> 24
            if op in BIG:
                if pos + 16 > len(data):
                    break
                w2, w3 = struct.unpack_from("<II", data, pos + 8)
                tgt = by_hash.get((w2 << 32) | w3)
                if op == 0x20 and tgt:
                    if "TLUT_" in tgt:
                        pal = tgt.split("/")[-1]
                    elif "Tex_" in tgt:
                        tex = tgt.split("/")[-1]
                pos += 16
            else:
                if op == 0xDF:
                    break
                pos += 8
        direct[dn] = [tex, pal]
        plain_end[dn] = struct.unpack_from("<II", data, len(data) - 8) == (0xDF000000, 0)
dl_by_short = {dn.split("/")[-1]: dn for dn in direct}

def file_of(k):
    i = bisect.bisect_right(bases, k) - 1
    return vfiles[i][0], k - bases[i]

def canon(a, b, c):
    m = min(a, b, c)
    if a == m: return (a, b, c)
    if b == m: return (b, c, a)
    return (c, a, b)

# ---------------------------------------------------------------- 1. read the Blender meshes
warnings = []
skips = Counter()
def skip(why):
    skips[why] += 1

def classify(oi, name):
    n = len(oi)
    seen, dup = set(), []
    for k in oi:
        bad = k < 0 or k >= nV or k in seen
        dup.append(bad)
        if not bad:
            seen.add(k)
    last, asc = -1, []
    for k in oi:
        bad = k < 0 or k >= nV or k <= last
        asc.append(bad)
        if not bad:
            last = k
    # Original vertices are stored in ascending orig_index order and Blender appends new ones at the
    # end, so anything that is not above the previous original is new. That also catches loop-cut
    # vertices, whose orig_index is copied or interpolated from their neighbours.
    if sum(asc) - sum(dup) <= max(8, n // 4):
        return asc
    warnings.append("%s: originals not in ascending order; only exact repeats detected" % name[-30:])
    return dup

class Obj:
    pass

objs = []
for o in bpy.data.collections[COLL].all_objects:
    if o.type != "MESH":
        continue
    me = o.data
    attr = me.attributes.get("orig_index")
    if attr is None:
        skip("object without orig_index attribute")
        continue
    ob = Obj()
    ob.o, ob.me = o, me
    ob.oi = [x.value for x in attr.data]
    ob.new = [True] * len(ob.oi) if REBUILD else classify(ob.oi, o.name)
    M = o.matrix_world
    ob.gpos = []
    for v in me.vertices:
        w = M @ v.co
        ob.gpos.append((w.x / S, w.z / S, -w.y / S))
    objs.append(ob)

def poly_mat(ob, poly):
    me = ob.me
    mat = me.materials[poly.material_index] if poly.material_index < len(me.materials) else None
    mm = re.search(r"_mat(\d+)_", mat.name) if mat else None
    m = int(mm.group(1)) if mm else -1
    return m if 0 <= m < len(mats) else -1

def corner_uv(ob, poly, li, m):
    uvl = ob.me.uv_layers.active
    if uvl is None or m < 0 or not (mats[m]["w"] and mats[m]["h"]):
        return (0, 0)
    uv = uvl.data[li].uv
    return (int(round(uv.x * mats[m]["w"] * 32.0)), int(round((1.0 - uv.y) * mats[m]["h"] * 32.0)))

# ---------------------------------------------------------------- 2. which original triangles survive
want = defaultdict(list)       # canonical key -> original face indices
for fi, f in enumerate(faces0):
    a, b, c = f[0], f[1], f[2]
    if a == b or b == c or a == c:
        continue
    want[canon(a, b, c)].append(fi)

used = Counter()
kept, new_polys, nontri = [], [], 0      # kept: (ob, poly); new_polys: (ob, poly)
for ob in objs:
    for poly in ob.me.polygons:
        vs = list(poly.vertices)
        if len(vs) != 3:
            nontri += 1
            skip("polygon is not a triangle (select all, Ctrl+T)")
            continue
        if any(ob.new[v] for v in vs):
            new_polys.append((ob, poly))
            continue
        key = canon(ob.oi[vs[0]], ob.oi[vs[1]], ob.oi[vs[2]])
        if used[key] < len(want.get(key, ())):
            used[key] += 1
            kept.append((ob, poly))
        else:
            new_polys.append((ob, poly))

deleted = []                   # original face indices to neutralise
for key, lst in want.items():
    gone = len(lst) - used[key]
    if gone > 0:
        deleted.extend(lst[-gone:])
total_tris = sum(len(l) for l in want.values())
if total_tris and len(deleted) > MAX_DELETE_FRACTION * total_tris and not FORCE and not REBUILD:
    raise RuntimeError("%d of %d original triangles would be deleted - wrong collection? "
                       "(set FORCE = True if this is intended). Nothing written." % (len(deleted), total_tris))

# ---------------------------------------------------------------- 3. moved vertices and UVs (originals)
pos = defaultdict(list)
uvraw = defaultdict(list)
for ob in objs:
    for v in ob.me.vertices:
        if not ob.new[v.index]:
            pos[ob.oi[v.index]].append(ob.gpos[v.index])
for ob, poly in kept:
    m = poly_mat(ob, poly)
    if m < 0:
        continue
    for li, vi in zip(poly.loop_indices, poly.vertices):
        uvraw[ob.oi[vi]].append(corner_uv(ob, poly, li, m))

patch = {}
conflicts = out_of_range = 0
for k, lst in pos.items():
    n = float(len(lst))
    mean = [sum(p[i] for p in lst) / n for i in range(3)]
    spread = max(max(p[i] for p in lst) - min(p[i] for p in lst) for i in range(3))
    if spread > TOL_POS:
        conflicts += 1
        continue
    if max(abs(mean[i] - V[k][i]) for i in range(3)) > TOL_POS:
        r = tuple(int(round(c)) for c in mean)
        if max(abs(c) for c in r) > 32767:
            out_of_range += 1
            continue
        patch.setdefault(k, {})["pos"] = r
for k, lst in uvraw.items():
    n = float(len(lst))
    mean = (sum(p[0] for p in lst) / n, sum(p[1] for p in lst) / n)
    spread = max(max(p[0] for p in lst) - min(p[0] for p in lst), max(p[1] for p in lst) - min(p[1] for p in lst))
    if spread > TOL_UV:
        conflicts += 1
        continue
    if abs(mean[0] - V[k][3]) > TOL_UV or abs(mean[1] - V[k][4]) > TOL_UV:
        r = (int(round(mean[0])), int(round(mean[1])))
        if max(abs(c) for c in r) > 32767:
            out_of_range += 1
            continue
        patch.setdefault(k, {})["uv"] = r

def cur_pos(k):
    return patch.get(k, {}).get("pos", (V[k][0], V[k][1], V[k][2]))
def cur_uv(k):
    return patch.get(k, {}).get("uv", (V[k][3], V[k][4]))

# ---------------------------------------------------------------- 4. new triangles
def game_normal(M3, n):
    w = M3 @ n
    g = (w.x, w.z, -w.y)
    ln = (g[0] ** 2 + g[1] ** 2 + g[2] ** 2) ** 0.5 or 1.0
    return tuple(int(max(-128, min(127, round(c / ln * 120)))) & 0xFF for c in g)

new_vdata = defaultdict(list)    # vertex file -> list of 16-byte records (appended in order)
vcache = {}                      # dedupe key -> (file, index in file)
vcount0 = {f[0]: f[2] for f in vfiles}
def add_vertex(vname, gp, uv, rgba, key):
    if key in vcache:
        return vcache[key]
    idx = vcount0[vname] + len(new_vdata[vname])
    new_vdata[vname].append(struct.pack("<hhhHhhBBBB", gp[0], gp[1], gp[2], 0, uv[0], uv[1], *rgba))
    vcache[key] = (vname, idx)
    return vcache[key]

appends = defaultdict(bytearray)   # DL path -> bytes to add before END
appends_sw = defaultdict(lambda: defaultdict(bytearray))   # DL path -> material -> triangles needing a texture switch
n_switched = 0
tris_added = 0
flipped_or_reused = 0
placement_lost = 0

# Where do new triangles go? A list can only take extra triangles at its end, with whatever texture
# is active there. So for each material we look for lists that END with its texture, and take the
# one whose original geometry is nearest (so it is still inside that list's culling bounds).
def end_state(dl):
    st = root_final[dl] if dl in root_final else direct[dl]
    return (st[0].split("/")[-1] if st[0] else None, st[1].split("/")[-1] if st[1] else None)
ends = {dl: end_state(dl) for dl in direct if plain_end[dl]}
dl_pts = defaultdict(list)
_seen_pt = defaultdict(set)
for fi, f in enumerate(faces0):
    dl = face_src[fi][0]
    for k in f[:3]:
        if k not in _seen_pt[dl]:
            _seen_pt[dl].add(k)
            dl_pts[dl].append(k)
cand_cache = {}
def candidates(m):
    if m not in cand_cache:
        wt, wp = mats[m]["texture"], mats[m]["palette"]
        cand_cache[m] = [dl for dl, (t, p) in ends.items() if wt and t == wt and (not wp or p == wp)]
    return cand_cache[m]
def place(m, c):
    best, bkey = None, None
    for dl in candidates(m):
        pts = dl_pts.get(dl)
        if pts:
            key = (0, min((V[k][0] - c[0]) ** 2 + (V[k][1] - c[1]) ** 2 + (V[k][2] - c[2]) ** 2 for k in pts))
        else:
            key = (1, 0)
        if bkey is None or key < bkey:
            best, bkey = dl, key
    return best
# Textures that no list ends with: copy the original "switch to this texture" commands (sync, texture
# load, tile setup, tile size, and the prim colour / geometry mode that follow) from a list that draws
# it, and put them in front of the new triangles at the end of that same list.
mat_dls = defaultdict(set)
first_pos = {}
for fi, f in enumerate(faces0):
    dlp, pos_, half = face_src[fi]
    mat_dls[f[3]].add(dlp)
    first_pos[(dlp, f[3])] = min(first_pos.get((dlp, f[3]), pos_), pos_)
block_cache = {}
def switch_block(dl, m):
    if (dl, m) in block_cache:
        return block_cache[(dl, m)]
    block_cache[(dl, m)] = None
    if mats[m]["palette"] or not mats[m]["texture"]:
        return None
    data = z.read(dl)
    cmds, pos = [], 0x48
    while pos + 8 <= len(data):
        w0 = struct.unpack_from("<I", data, pos)[0]
        op = w0 >> 24
        size = 16 if (op in BIG and pos + 16 <= len(data)) else 8
        tgt = None
        if size == 16:
            w2, w3 = struct.unpack_from("<II", data, pos + 8)
            tgt = by_hash.get((w2 << 32) | w3)
        cmds.append((pos, op, size, tgt))
        pos += size
        if op == 0xDF:
            break
    first = first_pos.get((dl, m))
    ti = None
    for i, c in enumerate(cmds):
        if first is not None and c[0] >= first:
            break
        if c[1] == 0x20 and c[3] and c[3].split("/")[-1] == mats[m]["texture"]:
            ti = i
    if ti is None:
        return None
    b0 = ti
    while b0 > 0 and cmds[b0 - 1][1] in (0xE7, 0xE2, 0xE3):
        b0 -= 1
    e = ti + 1
    while e < len(cmds) and cmds[e][1] != 0xF2 and e - ti < 12:
        e += 1
    if e >= len(cmds) or cmds[e][1] != 0xF2:
        return None
    e += 1
    while e < len(cmds) and e - ti < 20 and cmds[e][1] not in (0x32, 0x05, 0x06, 0x07, 0x31, 0x35, 0xDF, 0x20):
        e += 1
    end = cmds[e][0] if e < len(cmds) else len(data)
    block_cache[(dl, m)] = data[cmds[b0][0]:end]
    return block_cache[(dl, m)]
def switch_place(m, c):
    best, bkey = None, None
    for dl in mat_dls.get(m, ()):
        if not plain_end.get(dl) or switch_block(dl, m) is None:
            continue
        pts = dl_pts.get(dl)
        key = (0, min((V[k][0] - c[0]) ** 2 + (V[k][1] - c[1]) ** 2 + (V[k][2] - c[2]) ** 2 for k in pts)) if pts else (1, 0)
        if bkey is None or key < bkey:
            best, bkey = dl, key
    return best

def nearest_rgba(dl, gp):
    pts = dl_pts.get(dl)
    if not pts:
        return (255, 255, 255, 255)
    k = min(pts, key=lambda k: (V[k][0] - gp[0]) ** 2 + (V[k][1] - gp[1]) ** 2 + (V[k][2] - gp[2]) ** 2)
    return tuple(V[k][5:9])

for ob, poly in new_polys:
    m = poly_mat(ob, poly)
    if m < 0:
        skip("material is not an imported _matNN_ material")
        placement_lost += 1
        continue
    gps = [tuple(int(round(c)) for c in ob.gpos[bv]) for bv in poly.vertices]
    if any(max(abs(c) for c in gp) > 32767 for gp in gps):
        skip("vertex outside 16-bit range")
        placement_lost += 1
        continue
    cen = tuple(sum(gp[i] for gp in gps) / 3.0 for i in range(3))
    dl = place(m, cen)
    switched = False
    if dl is None:
        dl = switch_place(m, cen)
        switched = dl is not None
    if dl is None:
        skip("no display list ends with this texture: " + str(mats[m]["texture"]))
        placement_lost += 1
        continue
    pts0 = dl_pts.get(dl)
    vname_new = file_of(pts0[0])[0] if pts0 else vfiles[0][0]
    M3 = ob.o.matrix_world.to_3x3()
    flat = FACE_NORMALS or (hasattr(poly, "use_smooth") and not poly.use_smooth)
    refs = []
    all_orig_unsplit = True
    for li, bv, gp in zip(poly.loop_indices, poly.vertices, gps):
        uv = corner_uv(ob, poly, li, m)
        if not ob.new[bv]:
            k = ob.oi[bv]
            ux, uy = cur_uv(k)
            px = cur_pos(k)
            if abs(ux - uv[0]) <= TOL_UV and abs(uy - uv[1]) <= TOL_UV and \
                    max(abs(px[i] - gp[i]) for i in range(3)) <= TOL_POS:
                refs.append(("old", k))
            else:
                all_orig_unsplit = False
                rgba = tuple(V[k][5:9])
                refs.append(("copy", add_vertex(file_of(k)[0], gp, uv, rgba, ("c", k, gp, uv))))
        else:
            all_orig_unsplit = False
            if NEW_COLOR == "nearest":
                rgba = nearest_rgba(dl, gp)
            else:
                nrm = poly.normal if flat else ob.me.vertices[bv].normal
                rgba = game_normal(M3, nrm) + (255,)
            refs.append(("new", add_vertex(vname_new, gp, uv, rgba, ("p", gp, uv, rgba))))
    if all_orig_unsplit:
        flipped_or_reused += 1
    cmds = bytearray()
    for slot, (kind, r) in enumerate(refs):
        fn, idx = file_of(r) if kind == "old" else r
        vh = crc64(fn)
        w0 = (0x32 << 24) | (1 << 12) | ((slot + 1) << 1)
        cmds += struct.pack("<IIII", w0, idx * 16, vh >> 32, vh & 0xFFFFFFFF)
    cmds += struct.pack("<II", 0x05000000 | (0 << 16) | (2 << 8) | 4, 0)
    if switched:
        appends_sw[dl][m] += cmds
        n_switched += 1
    else:
        appends[dl] += cmds
    tris_added += 1
placement_lost += nontri
for dl, per_mat in appends_sw.items():
    for m, cmds in per_mat.items():
        appends[dl] += switch_block(dl, m) + cmds     # plain triangles first, then each texture switch

# ---------------------------------------------------------------- 5. build the output files
out = {}

# vertex files: patches + appended vertices
touched = defaultdict(list)
for k in patch:
    fn, local = file_of(k)
    touched[fn].append((local, k))
for fn in set(touched) | set(new_vdata):
    data = bytearray(z.read(fn))
    t, cnt = struct.unpack_from("<II", data, 0x40)
    if t != 0x19 or len(data) != 0x48 + 16 * cnt:
        raise RuntimeError("unexpected layout in " + fn + "; nothing written")
    for local, k in touched.get(fn, []):
        off = 0x48 + 16 * local
        x, y, zz, flag, s, t_, r, g, b, a = struct.unpack_from("<hhhHhhBBBB", data, off)
        p = patch[k]
        if "pos" in p:
            x, y, zz = p["pos"]
        if "uv" in p:
            s, t_ = p["uv"]
        struct.pack_into("<hhhHhhBBBB", data, off, x, y, zz, flag, s, t_, r, g, b, a)
    extra = new_vdata.get(fn, [])
    for rec in extra:
        data += rec
    struct.pack_into("<I", data, 0x44, cnt + len(extra))
    out[fn] = bytes(data)

# display lists: neutralise deleted triangles, append new ones
neut = defaultdict(list)
for fi in deleted:
    dl, pos_, half = face_src[fi]
    neut[dl].append((pos_, half))
n_neut = 0
for dl in set(neut) | set(appends):
    data = bytearray(z.read(dl))
    for pos_, half in neut.get(dl, []):
        w0, w1 = struct.unpack_from("<II", data, pos_)
        op = w0 >> 24
        if op not in (0x05, 0x06, 0x07):
            raise RuntimeError("expected a triangle command at %s+0x%X; nothing written" % (dl, pos_))
        if half == 0:
            a = (w0 >> 16) & 0xFF
            w0 = (w0 & 0xFF000000) | (a << 16) | (a << 8) | a
        else:
            a = (w1 >> 16) & 0xFF
            w1 = (a << 16) | (a << 8) | a
        struct.pack_into("<II", data, pos_, w0, w1)
        n_neut += 1
    if dl in appends:
        if struct.unpack_from("<II", data, len(data) - 8) != (0xDF000000, 0):
            raise RuntimeError(dl + " does not end with a plain END; nothing written")
        data = data[:-8] + appends[dl] + data[-8:]
    out[dl] = bytes(data)

# ---------------------------------------------------------------- 6. report and write
n_pos = sum(1 for p in patch.values() if "pos" in p)
n_uv = sum(1 for p in patch.values() if "uv" in p)
n_newv = sum(len(v) for v in new_vdata.values())
lines = ["write-back (all) on %s" % COLL,
         "original vertices moved: %d | UV changed: %d" % (n_pos, n_uv),
         "original triangles deleted: %d (of %d)" % (len(deleted), total_tris),
         "triangles added: %d (%d reuse only existing vertices) | new vertices: %d" % (tris_added, flipped_or_reused, n_newv)]
if n_switched:
    lines.append("  of those, %d placed with a copied texture switch" % n_switched)
holes = placement_lost > 0.05 * max(1, len(deleted)) and len(deleted) > 0
if holes:
    lines.append("WOULD LEAVE HOLES: %d triangles could not be placed while %d originals are deleted" % (placement_lost, len(deleted)))
if conflicts or out_of_range:
    lines.append("skipped edits: %d conflicting, %d out of int16 range" % (conflicts, out_of_range))
for why, c in sorted(skips.items()):
    lines.append("skipped %d: %s" % (c, why))
for w in warnings[:3]:
    lines.append("WARNING " + w)
if not out:
    lines.append("nothing to write")
elif DRY_RUN:
    lines.append("DRY RUN: nothing written")
elif holes and not FORCE:
    lines.append("NOT WRITTEN: would leave holes (set FORCE = True to override)")
else:
    os.makedirs(os.path.dirname(MOD), exist_ok=True)
    with zipfile.ZipFile(MOD, "w", zipfile.ZIP_STORED) as zo:
        for name, data in out.items():
            zo.writestr(name, data)
    lines.append("wrote " + MOD)
print("\n".join(lines))
for w in warnings:
    print("WARNING", w)

def draw(self, context):
    for l in lines:
        self.layout.label(text=l)
bpy.context.window_manager.popup_menu(draw, title="Write-back (all)", icon="INFO")
