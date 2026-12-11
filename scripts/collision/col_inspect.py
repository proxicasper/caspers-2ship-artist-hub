# Read-only. Run in a terminal:  python3 ~/col_inspect.py Z2_CLOCKTOWER
# Parses the scene's collision header exactly as OTRExporter writes it and checks it against the
# real file: every byte must be accounted for, and the stored plane data should agree with the
# plane recomputed from each polygon's vertices.
import math, os, struct, sys, zipfile
from collections import Counter

HOME = os.path.expanduser("~")
GAME_DIR = os.environ.get("SHIP_GAME_DIR", os.path.join(HOME, "2s2h"))  # 2S2H folder with mm.o2r and mods/
WORK_DIR = os.environ.get("SHIP_WORK_DIR", os.path.join(HOME, "2s2h_work"))  # JSON/PNG cache
SCENE = sys.argv[1] if len(sys.argv) > 1 else "Z2_CLOCKTOWER"
PATH = len(sys.argv) > 2 and sys.argv[2] or GAME_DIR + "/mm.o2r"
z = zipfile.ZipFile(PATH)
name = next(n for n in z.namelist() if n.startswith("scenes/nonmq/%s/" % SCENE) and "CollisionHeader" in n)
d = z.read(name)
print(name, len(d), "bytes")

def parse_collision(d):
    p = 0x40
    def u(fmt):
        nonlocal p
        v = struct.unpack_from("<" + fmt, d, p)
        p += struct.calcsize("<" + fmt)
        return v
    col = {}
    col["min"] = u("3h"); col["max"] = u("3h")
    n = u("I")[0]
    col["verts"] = [u("3h") for _ in range(n)]
    n = u("I")[0]
    col["polys"] = [u("8H") for _ in range(n)]            # type, a, b, c, nx, ny, nz (signed), dist (signed)
    n = u("I")[0]
    col["types"] = [u("2I") for _ in range(n)]
    n = u("I")[0]
    col["cam"] = [u("HhI") for _ in range(n)]              # cameraSType, numData, index
    n = u("I")[0]
    col["campos"] = [u("3h") for _ in range(n)]
    n = u("I")[0]
    col["water"] = [u("5hI") for _ in range(n)]
    col["end"] = p
    return col

c = parse_collision(d)
print("bytes parsed: %d of %d -> %s" % (c["end"], len(d), "EXACT MATCH" if c["end"] == len(d) else "MISMATCH (my reading of the format is off)"))
print("bounds:", c["min"], c["max"])
print("vertices %d | polygons %d | surface types %d | camera entries %d | camera positions %d | water boxes %d" % (
    len(c["verts"]), len(c["polys"]), len(c["types"]), len(c["cam"]), len(c["campos"]), len(c["water"])))

def s16(v): return v - 65536 if v >= 32768 else v
floors = walls = ceil = 0
agree = bad_dist = checked = 0
flagbits = Counter()
type_use = Counter()
worst = 0.0
for t, a, b, cc, nx, ny, nz, dist in c["polys"]:
    flagbits[(a >> 13, b >> 13, cc >> 13)] += 1
    type_use[t] += 1
    ia, ib, ic = a & 0x1FFF, b & 0x1FFF, cc & 0x1FFF
    n = (s16(nx) / 32767.0, s16(ny) / 32767.0, s16(nz) / 32767.0)
    if n[1] > 0.5: floors += 1
    elif n[1] < -0.8: ceil += 1
    else: walls += 1
    if max(ia, ib, ic) >= len(c["verts"]):
        print("polygon with a vertex index out of range:", (t, ia, ib, ic)); continue
    A, B, C = c["verts"][ia], c["verts"][ib], c["verts"][ic]
    u_ = [B[i] - A[i] for i in range(3)]; v_ = [C[i] - A[i] for i in range(3)]
    cr = (u_[1]*v_[2] - u_[2]*v_[1], u_[2]*v_[0] - u_[0]*v_[2], u_[0]*v_[1] - u_[1]*v_[0])
    ln = math.sqrt(sum(x*x for x in cr))
    if ln == 0:
        continue
    cn = tuple(x / ln for x in cr)
    checked += 1
    dot = sum(cn[i] * n[i] for i in range(3))
    worst = min(worst, dot) if worst else dot
    if dot > 0.98: agree += 1
    d_calc = -(n[0]*A[0] + n[1]*A[1] + n[2]*A[2])
    if abs(d_calc - s16(dist)) > 2.5: bad_dist += 1
print("polygon classes by stored normal: %d floor-like, %d wall-like, %d ceiling-like" % (floors, walls, ceil))
print("stored normal agrees with (B-A)x(C-A) of the vertices: %d of %d (a mismatch means the winding or my cross-product sign differs)" % (agree, checked))
print("stored dist agrees with -(n . A): %d of %d" % (checked - bad_dist, checked))
print("flag bits above the vertex indices (a,b,c) -> polygons:", dict(flagbits.most_common(6)))
print("surface type indices used: %d distinct of %d" % (len(type_use), len(c["types"])))
print("first polygon:", c["polys"][0] if c["polys"] else None)
print("first surface type words: %s" % (["%08X %08X" % t for t in c["types"][:3]]))
