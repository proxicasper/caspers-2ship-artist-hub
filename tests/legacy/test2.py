import os, sys, re, json, struct, zipfile, shutil, subprocess, types
from types import SimpleNamespace as NS
from collections import Counter
exec(open("/tmp/wb/harness.py").read().split("def run_exporter")[0])   # fake archive + helpers (rebuilds home)
shutil.copy("/tmp/wb/exporter_da.py", "/tmp/wb/exporter_orig.py")
def run_exporter(script, home, scene):
    env = dict(os.environ, HOME=home)
    r = subprocess.run([sys.executable, script, scene], env=env, capture_output=True, text=True)
    if r.returncode: print(r.stdout, r.stderr); raise SystemExit("exporter failed")
    return r.stdout
run_exporter("/tmp/wb/exporter_orig.py", ROOT, SC)
run_exporter("/mnt/user-data/outputs/clocktown_export_prov.py", ROOT, SC)
P = json.load(open(ROOT + "/2s2h_work/Z2_TEST_prov.json"))
mats = P["materials"]; V = P["vertices"]
S = 0.01

class V3:
    def __init__(s, x, y, z): s.x, s.y, s.z = x, y, z
    def __sub__(s, o): return V3(s.x-o.x, s.y-o.y, s.z-o.z)
class Ident:
    def __matmul__(s, v): return V3(v.x, v.y, v.z)
    def to_3x3(s): return Ident()
def to_bl(p): return V3(p[0]*S, -p[2]*S, p[1]*S)

def build(vspec, pspec, name="Z2_TEST_room_00DL_000100"):
    """vspec: list of (orig_index, game_pos); pspec: list of (vertex ids, material, [raw uv per corner])"""
    verts = [NS(co=to_bl(p), index=i, normal=V3(0, 0, 1)) for i, (o, p) in enumerate(vspec)]
    polys, uvdata = [], []
    for pi, (vs, m, uvs) in enumerate(pspec):
        lis = list(range(len(uvdata), len(uvdata) + len(vs)))
        for (s_, t_) in uvs:
            w, h = mats[m]["w"], mats[m]["h"]
            uvdata.append(NS(uv=NS(x=s_ / 32.0 / w, y=1.0 - t_ / 32.0 / h)))
        polys.append(NS(vertices=list(vs), loop_indices=lis, material_index=m, normal=V3(0, 0, 1)))
    me = NS(vertices=verts, polygons=polys,
            attributes=NS(get=lambda n, d=[NS(value=o) for o, p in vspec]: NS(data=d) if n == "orig_index" else None),
            uv_layers=NS(active=NS(data=uvdata)),
            materials=[NS(name="Z2_TEST_mat%02d_x" % i) for i in range(len(mats))])
    return NS(type="MESH", name=name, data=me, matrix_world=Ident())

def run_script(objs, dry, force=True, rebuild=False):
    bpy = types.ModuleType("bpy")
    bpy.data = NS(collections={"Z2_TEST.001": NS(all_objects=objs)})
    bpy.context = NS(window_manager=NS(popup_menu=lambda *a, **k: None))
    sys.modules["bpy"] = bpy
    text = open("/mnt/user-data/outputs/write_back_all.py").read()
    text = text.replace('SCENE = "Z2_CLOCKTOWER"', 'SCENE = "Z2_TEST"').replace('COLL = "Z2_CLOCKTOWER.001"', 'COLL = "Z2_TEST.001"')
    text = text.replace("DRY_RUN = True", "DRY_RUN = %s" % dry).replace("FORCE = False", "FORCE = %s" % force).replace("REBUILD = False", "REBUILD = %s" % rebuild)
    ns = {"__name__": "wb"}
    os.environ["HOME"] = ROOT
    exec(compile(text, "write_back_all.py", "exec"), ns)
    return ns

def vuv(i): return (V[i][3], V[i][4])
def vpos(i): return (V[i][0], V[i][1], V[i][2])
clean_v = [(i, vpos(i)) for i in range(len(V))]
clean_p = [([f[0], f[1], f[2]], f[3], [vuv(f[0]), vuv(f[1]), vuv(f[2])]) for f in P["faces"]]

print("=== scenario 0: untouched import (dry run) ===")
ns = run_script([build(clean_v, clean_p)], True)
print("\n".join(ns["lines"]))
assert "original triangles deleted: 0 (of 5)" in ns["lines"]
assert "original vertices moved: 0 | UV changed: 0" in ns["lines"]
assert any(l.startswith("triangles added: 0") for l in ns["lines"])
assert "nothing to write" in ns["lines"]

print("=== scenario 1: edits, written ===")
# vertices: drop original 5 (its only face is deleted); v3 moved +50 x; N1 inherits deleted index 5; N2 index 0
vs = [(i, vpos(i)) for i in range(9) if i != 5]
vs = [(o, (p[0] + 50, p[1], p[2]) if o == 3 else p) for o, p in vs]
idx = {o: n for n, (o, p) in enumerate(vs)}
n1 = len(vs); vs.append((5, (50, 0, 50)))
n2 = len(vs); vs.append((0, (50, 30, 50)))
ps = [
 ([idx[0], idx[1], idx[2]], 0, [vuv(0), vuv(1), vuv(2)]),                 # face 0 kept
 ([idx[2], idx[3], idx[4]], 0, [vuv(2), vuv(3), vuv(4)]),                 # face 2 kept (v3 moved)
 ([idx[6], idx[8], idx[7]], 1, [vuv(6), vuv(8), vuv(7)]),                 # face 4 flipped
 ([idx[0], idx[1], n1], 1, [vuv(0), vuv(1), (25, 25)]),                    # new, all corners reuse/new
 ([idx[1], n2, n1], 1, [(999, 999), (40, 40), (25, 25)]),                 # new, v1 corner UV differs -> copy
 ([idx[0], idx[1], n2], 0, [vuv(0), vuv(1), (40, 40)]),                    # new but wrong texture -> skipped
 ([idx[0], idx[1], idx[3], idx[2]], 1, [vuv(0), vuv(1), vuv(3), vuv(2)]), # quad -> skipped
]
ns = run_script([build(vs, ps)], False)
print("\n".join(ns["lines"]))
assert "original triangles deleted: 3 (of 5)" in ns["lines"], ns["lines"]
assert "original vertices moved: 1 | UV changed: 0" in ns["lines"], ns["lines"]
assert any(l.startswith("triangles added: 4 (1 reuse only existing vertices) | new vertices: 3") for l in ns["lines"]), ns["lines"]

# ---- independent check: let the game-side parser read the result
H2 = "/tmp/wb/home2"; shutil.rmtree(H2, ignore_errors=True); mkhome(H2)
merged = {}
for n in zipfile.ZipFile(GAME + "/mm.o2r").namelist(): merged[n] = zipfile.ZipFile(GAME + "/mm.o2r").read(n)
mod = zipfile.ZipFile(GAME + "/mods/9_clocktown_all.o2r")
for n in mod.namelist(): merged[n] = mod.read(n)
G2 = H2 + "/2s2h"
with zipfile.ZipFile(G2 + "/mm.o2r", "w") as zo:
    for n, d in merged.items(): zo.writestr(n, d)
run_exporter("/tmp/wb/exporter_orig.py", H2, SC)
R = json.load(open(H2 + "/2s2h_work/Z2_TEST.json"))
def cyc(t):
    m = min(range(3), key=lambda i: t[i]); return t[m:] + t[:m]
got = Counter()
for a, b, c, m in R["faces"]:
    if a == b or b == c or a == c: continue
    pts = [tuple(R["vertices"][i][:3]) for i in (a, b, c)]
    got[(tuple(cyc(pts)), m)] += 1
def P_(i, dx=0): p = vpos(i); return (p[0] + dx, p[1], p[2])
want = Counter({
  (tuple(cyc([P_(0), P_(1), P_(2)])), 0): 1,
  (tuple(cyc([P_(2), P_(3, 50), P_(4)])), 0): 1,
  (tuple(cyc([P_(6), P_(8), P_(7)])), 1): 1,
  (tuple(cyc([P_(0), P_(1), (50, 0, 50)])), 1): 1,
  (tuple(cyc([P_(1), (50, 30, 50), (50, 0, 50)])), 1): 1,
  (tuple(cyc([P_(0), P_(1), (50, 30, 50)])), 0): 1,
})
print("decoded triangles:", sum(got.values()), "| expected:", sum(want.values()))
assert got == want, (got, want)
print("vertex count in result:", len(R["vertices"]), "(9 original + 3 new)")
assert len(R["vertices"]) == 12
print("ALL CHECKS PASSED")

print("=== scenario 2: new triangles on an object named after a CALLED display list ===")
shutil.rmtree(ROOT + "/2s2h/mods", ignore_errors=True)
os.makedirs(ROOT + "/2s2h/mods")
root_obj = build([(i, vpos(i)) for i in range(6)],
                 [([f[0], f[1], f[2]], f[3], [vuv(f[0]), vuv(f[1]), vuv(f[2])]) for f in P["faces"][:4]])
vs2 = [(6, vpos(6)), (7, vpos(7)), (8, vpos(8)), (7, (350, 20, 50))]     # last one is new (repeats index 7)
ps2 = [
 ([0, 1, 2], 1, [vuv(6), vuv(7), vuv(8)]),      # original triangle, kept
 ([0, 1, 3], 1, [vuv(6), vuv(7), (30, 30)]),    # new, texture matches what the called list loads
 ([1, 2, 3], 1, [vuv(7), vuv(8), (30, 30)]),    # new, same
 ([0, 2, 3], 0, [vuv(6), vuv(8), (30, 30)]),    # new, other texture -> skipped
]
sub_obj = build(vs2, ps2, name="Z2_TEST_room_00DL_000200.001")
ns = run_script([root_obj, sub_obj], False)
print("\n".join(ns["lines"]))
assert "original triangles deleted: 0 (of 5)" in ns["lines"], ns["lines"]
assert any(l.startswith("triangles added: 3 (0 reuse only existing vertices) | new vertices: 1") for l in ns["lines"]), ns["lines"]

H3 = "/tmp/wb/home3"; shutil.rmtree(H3, ignore_errors=True); mkhome(H3)
merged = {n: zipfile.ZipFile(GAME + "/mm.o2r").read(n) for n in zipfile.ZipFile(GAME + "/mm.o2r").namelist()}
mod = zipfile.ZipFile(GAME + "/mods/9_clocktown_all.o2r")
for n in mod.namelist(): merged[n] = mod.read(n)
with zipfile.ZipFile(H3 + "/2s2h/mm.o2r", "w") as zo:
    for n, d in merged.items(): zo.writestr(n, d)
run_exporter("/tmp/wb/exporter_orig.py", H3, SC)
R = json.load(open(H3 + "/2s2h_work/Z2_TEST.json"))
got = Counter()
for a, b, c, m in R["faces"]:
    if a == b or b == c or a == c: continue
    got[(tuple(cyc([tuple(R["vertices"][i][:3]) for i in (a, b, c)])), m)] += 1
N3 = (350, 20, 50)
want = Counter({(tuple(cyc([P_(f[0]), P_(f[1]), P_(f[2])])), f[3]): 1 for f in P["faces"]})
want[(tuple(cyc([P_(6), P_(7), N3])), 1)] += 1
want[(tuple(cyc([P_(7), P_(8), N3])), 1)] += 1
want[(tuple(cyc([P_(6), P_(8), N3])), 0)] += 1
assert got == want, (got, want)
assert len(R["vertices"]) == 10
print("SCENARIO 2 PASSED")


print("=== scenario 3: REBUILD (orig_index ignored, everything replaced) ===")
shutil.rmtree(ROOT + "/2s2h/mods", ignore_errors=True)
os.makedirs(ROOT + "/2s2h/mods")
vs3 = [(0, vpos(6)), (0, vpos(7)), (0, vpos(8)), (0, (350, 20, 50))]       # garbage orig_index on purpose
ps3 = [([0, 1, 2], 1, [vuv(6), vuv(7), vuv(8)]), ([0, 1, 3], 1, [vuv(6), vuv(7), (30, 30)])]
obj3 = build(vs3, ps3, name="WER_room_00DL_006370.002")      # name matches no display list
ns = run_script([obj3], False, force=False, rebuild=True)
print("\n".join(ns["lines"]))
assert "original triangles deleted: 5 (of 5)" in ns["lines"], ns["lines"]
assert any(l.startswith("triangles added: 2") and l.endswith("new vertices: 4") for l in ns["lines"]), ns["lines"]
assert not any("HOLES" in l for l in ns["lines"])
H4 = "/tmp/wb/home4"; shutil.rmtree(H4, ignore_errors=True); mkhome(H4)
merged = {n: zipfile.ZipFile(GAME + "/mm.o2r").read(n) for n in zipfile.ZipFile(GAME + "/mm.o2r").namelist()}
mod = zipfile.ZipFile(GAME + "/mods/9_clocktown_all.o2r")
for n in mod.namelist(): merged[n] = mod.read(n)
with zipfile.ZipFile(H4 + "/2s2h/mm.o2r", "w") as zo:
    for n, d in merged.items(): zo.writestr(n, d)
run_exporter("/tmp/wb/exporter_orig.py", H4, SC)
R = json.load(open(H4 + "/2s2h_work/Z2_TEST.json"))
got = Counter()
for a, b, c, m in R["faces"]:
    if a == b or b == c or a == c: continue
    got[(tuple(cyc([tuple(R["vertices"][i][:3]) for i in (a, b, c)])), m)] += 1
want = Counter({(tuple(cyc([P_(6), P_(7), P_(8)])), 1): 1, (tuple(cyc([P_(6), P_(7), (350, 20, 50)])), 1): 1})
assert got == want, (got, want)
print("SCENARIO 3 PASSED")

print("=== scenario 4: REBUILD with untriangulated polygons -> holes, nothing written ===")
shutil.rmtree(ROOT + "/2s2h/mods", ignore_errors=True)
os.makedirs(ROOT + "/2s2h/mods")
ps4 = [([0, 1, 2], 1, [vuv(6), vuv(7), vuv(8)]), ([0, 1, 3, 2], 1, [vuv(6), vuv(7), (30, 30), vuv(8)]), ([1, 2, 3, 0], 1, [vuv(7), vuv(8), (30, 30), vuv(6)])]
ns = run_script([build(vs3, ps4, name="x")], False, force=False, rebuild=True)
print("\n".join(ns["lines"]))
assert any("WOULD LEAVE HOLES" in l for l in ns["lines"]) and any(l.startswith("NOT WRITTEN") for l in ns["lines"])
assert not os.path.exists(ROOT + "/2s2h/mods/9_clocktown_all.o2r")
print("SCENARIO 4 PASSED")

print("=== scenario 5: REBUILD where a texture is only used mid-list -> copied texture switch ===")
shutil.rmtree(ROOT + "/2s2h/mods", ignore_errors=True)
os.makedirs(ROOT + "/2s2h/mods")
vs5 = [(0, vpos(0)), (0, vpos(1)), (0, vpos(2)), (0, vpos(6)), (0, vpos(7)), (0, vpos(8))]
ps5 = [([0, 1, 2], 0, [vuv(0), vuv(1), vuv(2)]),      # tex1: no list ends with it -> switch block
       ([3, 4, 5], 1, [vuv(6), vuv(7), vuv(8)]),      # tex2: placed normally
       ([0, 2, 1], 0, [vuv(0), vuv(2), vuv(1)])]      # tex1 again
ns = run_script([build(vs5, ps5, name="joined_object")], False, force=False, rebuild=True)
print("\n".join(ns["lines"]))
assert "original triangles deleted: 5 (of 5)" in ns["lines"], ns["lines"]
assert any(l.startswith("triangles added: 3") for l in ns["lines"]), ns["lines"]
assert any("2 placed with a copied texture switch" in l for l in ns["lines"]), ns["lines"]
assert not any("HOLES" in l for l in ns["lines"])
H5 = "/tmp/wb/home5"; shutil.rmtree(H5, ignore_errors=True); mkhome(H5)
merged = {n: zipfile.ZipFile(GAME + "/mm.o2r").read(n) for n in zipfile.ZipFile(GAME + "/mm.o2r").namelist()}
mod = zipfile.ZipFile(GAME + "/mods/9_clocktown_all.o2r")
for n in mod.namelist(): merged[n] = mod.read(n)
with zipfile.ZipFile(H5 + "/2s2h/mm.o2r", "w") as zo:
    for n, d in merged.items(): zo.writestr(n, d)
run_exporter("/tmp/wb/exporter_orig.py", H5, SC)
R = json.load(open(H5 + "/2s2h_work/Z2_TEST.json"))
got = Counter()
for a, b, c, m in R["faces"]:
    if a == b or b == c or a == c: continue
    got[(tuple(cyc([tuple(R["vertices"][i][:3]) for i in (a, b, c)])), m)] += 1
want = Counter({(tuple(cyc([P_(0), P_(1), P_(2)])), 0): 1, (tuple(cyc([P_(0), P_(2), P_(1)])), 0): 1,
                (tuple(cyc([P_(6), P_(7), P_(8)])), 1): 1})
assert got == want, (got, want)
print("SCENARIO 5 PASSED (textures decoded by the game-side parser: material 0 = tex1, 1 = tex2)")
