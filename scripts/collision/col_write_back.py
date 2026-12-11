# Write the edited collision mesh back to the game. Run in Blender's Text Editor (Alt+P).
# Reads collection Z2_CLOCKTOWER_col (made by col_import.py) and writes mods/9_clocktown_col.o2r
# holding a replacement collision header. mm.o2r is never modified; delete the mod file to undo.
#
# Replaced: vertices, polygons (plane normal and distance are recomputed), world bounds.
# Kept byte for byte: surface type table, camera data, water boxes.
# Surface type of a face = its material col_type_NN; a face without one gets the type of the
# nearest original polygon of the same kind (floor / wall / ceiling).
# Only triangles are written. Select all and press Ctrl+T first.
import bpy, math, os, re, struct, zipfile

HOME = os.path.expanduser("~")
GAME_DIR = os.environ.get("SHIP_GAME_DIR", os.path.join(HOME, "2s2h"))  # 2S2H folder with mm.o2r and mods/
WORK_DIR = os.environ.get("SHIP_WORK_DIR", os.path.join(HOME, "2s2h_work"))  # JSON/PNG cache
SCENE = "Z2_CLOCKTOWER"
COLL = SCENE + "_col"
GAME = GAME_DIR
O2R = GAME + "/mm.o2r"
MOD = GAME + "/mods/9_clocktown_col.o2r"
DRY_RUN = True
S = 0.01
BOUNDS_MARGIN = 50          # game units added around the new geometry

z = zipfile.ZipFile(O2R)
name = next(n for n in z.namelist() if n.startswith("scenes/nonmq/%s/" % SCENE) and "CollisionHeader" in n)
d = z.read(name)
p = 0x40
def u(fmt):
    global p
    v = struct.unpack_from("<" + fmt, d, p)
    p += struct.calcsize("<" + fmt)
    return v
omin, omax = u("3h"), u("3h")
overts = [u("3h") for _ in range(u("I")[0])]
opolys = [u("4H3hh") for _ in range(u("I")[0])]
tail_at = p
tail = d[tail_at:]                       # surface types, camera data, water boxes: copied unchanged
ntypes = struct.unpack_from("<I", tail, 0)[0]

def kind(ny):                            # same thresholds as the game uses for floor / ceiling / wall
    return 0 if ny > 0.5 else (2 if ny < -0.8 else 1)

orig_info = []                           # (centroid, kind, type)
for t, a, b, c, nx, ny, nz, dist in opolys:
    vs = [overts[i & 0x1FFF] for i in (a, b, c)]
    cen = tuple(sum(v[i] for v in vs) / 3.0 for i in range(3))
    orig_info.append((cen, kind(ny / 32767.0), t))

def fallback_type(cen, k):
    best = None
    for c2, k2, t in orig_info:
        dd = (c2[0] - cen[0]) ** 2 + (c2[1] - cen[1]) ** 2 + (c2[2] - cen[2]) ** 2
        key = (0 if k2 == k else 1, dd)
        if best is None or key < best[0]:
            best = (key, t)
    return best[1]

vindex, new_verts, new_polys = {}, [], []
dropped_degenerate = nontri = out_of_range = used_fallback = bad_mat = 0
kinds = [0, 0, 0]
objs = [o for o in bpy.data.collections[COLL].all_objects if o.type == "MESH"]
for o in objs:
    me = o.data
    M = o.matrix_world
    fattr = me.attributes.get("col_flags")
    for poly in me.polygons:
        if len(poly.vertices) != 3:
            nontri += 1
            continue
        g = []
        for v in poly.vertices:
            w = M @ me.vertices[v].co
            g.append((int(round(w.x / S)), int(round(w.z / S)), int(round(-w.y / S))))
        if any(abs(c) > 32767 for pt in g for c in pt):
            out_of_range += 1
            continue
        A, B, C = g
        uu = [B[i] - A[i] for i in range(3)]
        vv = [C[i] - A[i] for i in range(3)]
        cr = (uu[1] * vv[2] - uu[2] * vv[1], uu[2] * vv[0] - uu[0] * vv[2], uu[0] * vv[1] - uu[1] * vv[0])
        ln = math.sqrt(cr[0] ** 2 + cr[1] ** 2 + cr[2] ** 2)
        if ln < 1e-6:
            dropped_degenerate += 1
            continue
        n = tuple(c / ln for c in cr)
        nq = tuple(max(-32767, min(32767, int(round(c * 32767)))) for c in n)
        dist = int(round(-(n[0] * A[0] + n[1] * A[1] + n[2] * A[2])))
        if abs(dist) > 32767:
            out_of_range += 1
            continue
        k = kind(n[1])
        kinds[k] += 1
        mat = me.materials[poly.material_index] if poly.material_index < len(me.materials) else None
        mm = re.search(r"col_type_(\d+)", mat.name) if mat else None
        t = int(mm.group(1)) if mm else -1
        if not (0 <= t < ntypes):
            if mat is not None:
                bad_mat += 1
            cen = tuple(sum(pt[i] for pt in g) / 3.0 for i in range(3))
            t = fallback_type(cen, k)
            used_fallback += 1
        flags = fattr.data[poly.index].value if fattr is not None else 0
        idx = []
        for pt in g:
            if pt not in vindex:
                vindex[pt] = len(new_verts)
                new_verts.append(pt)
            idx.append(vindex[pt])
        if len(new_verts) > 0x1FFF:
            raise RuntimeError("more than 8191 collision vertices; the index flag bits would be overwritten. Nothing written.")
        a = idx[0] | ((flags & 7) << 13)
        b = idx[1] | (((flags >> 3) & 7) << 13)
        c = idx[2] | (((flags >> 6) & 7) << 13)
        new_polys.append((t, a, b, c) + nq + (dist,))

if not new_polys:
    raise RuntimeError("no usable triangles in collection %s. Nothing written." % COLL)
if len(new_polys) > 0xFFFF:
    raise RuntimeError("more than 65535 collision polygons. Nothing written.")

lo = [min(v[i] for v in new_verts) - BOUNDS_MARGIN for i in range(3)]
hi = [max(v[i] for v in new_verts) + BOUNDS_MARGIN for i in range(3)]
bmin = tuple(max(-32768, min(omin[i], lo[i])) for i in range(3))
bmax = tuple(min(32767, max(omax[i], hi[i])) for i in range(3))

out = bytearray(d[:0x40])
out += struct.pack("<3h", *bmin) + struct.pack("<3h", *bmax)
out += struct.pack("<I", len(new_verts)) + b"".join(struct.pack("<3h", *v) for v in new_verts)
out += struct.pack("<I", len(new_polys)) + b"".join(struct.pack("<4H3hh", *q) for q in new_polys)
out += tail

lines = ["collision write-back from %s" % COLL,
         "polygons: %d original -> %d | vertices: %d -> %d" % (len(opolys), len(new_polys), len(overts), len(new_verts)),
         "new polygons by normal: %d floor-like, %d wall-like, %d ceiling-like" % tuple(kinds)]
if used_fallback:
    lines.append("%d faces had no col_type material: type copied from the nearest original polygon of the same kind" % used_fallback)
if nontri:
    lines.append("SKIPPED %d polygons that are not triangles (Ctrl+T)" % nontri)
if dropped_degenerate or out_of_range:
    lines.append("skipped %d zero-area triangles, %d out of 16-bit range" % (dropped_degenerate, out_of_range))
if DRY_RUN:
    lines.append("DRY RUN: nothing written")
else:
    os.makedirs(os.path.dirname(MOD), exist_ok=True)
    with zipfile.ZipFile(MOD, "w", zipfile.ZIP_STORED) as zo:
        zo.writestr(name, bytes(out))
    lines.append("wrote " + MOD)
print("\n".join(lines))
def draw(self, context):
    for l in lines:
        self.layout.label(text=l)
bpy.context.window_manager.popup_menu(draw, title="Collision write-back", icon="INFO")
