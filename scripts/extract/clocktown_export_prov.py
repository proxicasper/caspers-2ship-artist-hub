# Provenance exporter. Same parsing as clocktown_export.py (so the faces come out identical
# to the Blender import), but it also records, for every triangle, which display list and byte
# offset it came from, and what texture state each root list ends in.
# Writes $SHIP_WORK_DIR/<SCENE>_prov.json and leaves <SCENE>.json alone.
import re, os, sys, json, zipfile, struct, collections

HOME = os.path.expanduser("~")
GAME_DIR = os.environ.get("SHIP_GAME_DIR", os.path.join(HOME, "2s2h"))  # 2S2H folder with mm.o2r and mods/
WORK_DIR = os.environ.get("SHIP_WORK_DIR", os.path.join(HOME, "2s2h_work"))  # JSON/PNG cache
O2R = GAME_DIR + "/mm.o2r"
SCENE = sys.argv[1] if len(sys.argv) > 1 else "Z2_BACKTOWN"
OUTDIR = WORK_DIR

src = open(HOME + "/2ship2harkinian/libultraship/src/ship/utils/StrHash64.cpp").read()
start = src.index("CRC64_Table[256]")
table = [int(x, 16) for x in re.findall(r"0x[0-9A-Fa-f]{16}", src[start:src.index("};", start)])]
assert len(table) == 256
M = (1 << 64) - 1
def crc64(s):
    c = M
    for b in s.encode():
        c = table[((c >> 56) ^ b) & 0xFF] ^ ((c << 8) & M)
    return c

z = zipfile.ZipFile(O2R)
pre = "scenes/nonmq/%s/" % SCENE
all_names = z.namelist()
by_hash = {crc64(n): n for n in all_names}
scene_files = [n for n in all_names if n.startswith(pre)]

vtx_names = sorted(n for n in scene_files if "Vtx_" in n)
verts, base, total = {}, {}, 0
for n in vtx_names:
    d = z.read(n)
    t, cnt = struct.unpack_from("<II", d, 0x40)
    assert t == 0x19 and len(d) == 0x48 + 16 * cnt, n
    verts[n] = [struct.unpack_from("<hhhHhhBBBB", d, 0x48 + 16 * i) for i in range(cnt)]
    base[n] = total
    total += cnt

tex_info = {}
for n in scene_files:
    if "Tex_" in n or "TLUT_" in n:
        d = z.read(n)
        t, w, h, size = struct.unpack_from("<IIII", d, 0x40)
        tex_info[n] = (t, w, h)

STD8 = {0x00, 0x03, 0x05, 0x06, 0x07, 0xD7, 0xD8, 0xD9, 0xDA, 0xDB, 0xE2, 0xE3, 0xE6, 0xE7, 0xE8, 0xE9,
        0xF0, 0xF2, 0xF3, 0xF4, 0xF5, 0xF7, 0xF8, 0xF9, 0xFA, 0xFB, 0xFC, 0xFD}
BIG = {0x20, 0x31, 0x32, 0x33, 0x35, 0x36, 0x42}
CALLS = {0x31, 0x35}

dl_names = sorted(n for n in scene_files if "DL_" in n)
data = {n: z.read(n) for n in dl_names}
hash_of = {n: crc64(n) for n in dl_names}

called = set()
for d in data.values():
    pos = 0x48
    while pos + 8 <= len(d):
        w0, w1 = struct.unpack_from("<II", d, pos)
        op = w0 >> 24
        if op == 0xDF:
            break
        if op in BIG:
            if op in CALLS and pos + 16 <= len(d):
                w2, w3 = struct.unpack_from("<II", d, pos + 8)
                called.add((w2 << 32) | w3)
            pos += 16
        else:
            pos += 8
roots = [n for n in dl_names if hash_of[n] not in called]

st = {"tex": None, "pal": None}
mat_index, materials = {}, []
faces = []
src = []                  # per face: [display list path, byte offset, 0/1 = first/second triangle of the command]
ctx = [None, 0, 0]
root_final = {}          # per root list: [texture, palette] left active when it ends
buf = {}
expanded = set()
problems = collections.Counter()
unknown_ops = collections.Counter()
examples = {}
external = collections.Counter()
repeat_calls = [0]

def png_name(tex, pal):
    if tex is None:
        return None
    b = tex.split("/")[-1]
    if tex_info[tex][0] == 3:
        return ("%s__pal%s.png" % (b, pal.split("_")[-1])) if pal else None
    return b + ".png"

def get_mat(tex, pal):
    key = (tex, pal)
    if key not in mat_index:
        mat_index[key] = len(materials)
        if tex is None:
            materials.append({"texture": None, "palette": None, "type": None, "w": 0, "h": 0, "png": None})
        else:
            t, w, h = tex_info[tex]
            materials.append({"texture": tex.split("/")[-1], "palette": pal.split("/")[-1] if pal else None,
                              "type": t, "w": w, "h": h, "png": png_name(tex, pal)})
    return mat_index[key]

def add(a, b, c):
    idx = []
    for s in (a // 2, b // 2, c // 2):
        e = buf.get(s)
        if e is None:
            problems["triangle uses an unloaded buffer slot"] += 1
            return
        idx.append(base[e[0]] + e[1])
    tex, pal = st["tex"], st["pal"]
    if tex is not None and tex_info[tex][0] != 3:
        pal = None
    if tex is not None and tex_info[tex][0] == 3 and pal is None:
        problems["palette texture drawn with no palette loaded"] += 1
    faces.append([idx[0], idx[1], idx[2], get_mat(tex, pal)])
    src.append(list(ctx))

def run(name, depth):
    if depth > 16:
        problems["call depth over 16"] += 1
        return
    d = data[name]
    short = name.split("/")[-1]
    pos = 0x48
    while pos + 8 <= len(d):
        w0, w1 = struct.unpack_from("<II", d, pos)
        op = w0 >> 24
        if op == 0xDF:
            return
        if op in BIG:
            if pos + 16 > len(d):
                problems["truncated 16-byte command"] += 1
                return
            w2, w3 = struct.unpack_from("<II", d, pos + 8)
            h = (w2 << 32) | w3
            if op == 0x32:
                n = (w0 >> 12) & 0xFF
                v0 = ((w0 >> 1) & 0x7F) - n
                vn = by_hash.get(h)
                if vn is None or vn not in verts:
                    problems["vertex hash not among this scene's vertex arrays"] += 1
                elif v0 < 0 or w1 % 16 or w1 // 16 + n > len(verts[vn]):
                    problems["vertex load out of range"] += 1
                else:
                    for k in range(n):
                        buf[v0 + k] = (vn, w1 // 16 + k)
            elif op in CALLS:
                target = by_hash.get(h)
                if target is None:
                    problems["call hash not found in archive"] += 1
                elif target in data:
                    if target in expanded:
                        repeat_calls[0] += 1
                    else:
                        expanded.add(target)
                        run(target, depth + 1)
                else:
                    external[target.rsplit("/", 1)[0]] += 1
            elif op == 0x20:
                nm = by_hash.get(h)
                if nm is None:
                    problems["texture hash not found in archive"] += 1
                elif nm in tex_info:
                    if "TLUT_" in nm:
                        st["pal"] = nm
                    else:
                        st["tex"] = nm
                else:
                    problems["texture or palette outside this scene"] += 1
                    external[nm.rsplit("/", 1)[0]] += 1
            pos += 16
            continue
        if op in STD8:
            if op == 0x05:
                ctx[:] = [name, pos, 0]
                add((w0 >> 16) & 0xFF, (w0 >> 8) & 0xFF, w0 & 0xFF)
            elif op in (0x06, 0x07):
                ctx[:] = [name, pos, 0]
                add((w0 >> 16) & 0xFF, (w0 >> 8) & 0xFF, w0 & 0xFF)
                ctx[:] = [name, pos, 1]
                add((w1 >> 16) & 0xFF, (w1 >> 8) & 0xFF, w1 & 0xFF)
            pos += 8
            continue
        unknown_ops[op] += 1
        examples.setdefault(op, "%s @0x%X" % (short, pos))
        return

for r in roots:
    expanded.add(r)
    buf.clear()
    st["tex"] = st["pal"] = None
    run(r, 0)
    root_final[r] = [st["tex"], st["pal"]]

os.makedirs(OUTDIR, exist_ok=True)
flat = []
for n in vtx_names:
    for v in verts[n]:
        flat.append([v[0], v[1], v[2], v[4], v[5], v[6], v[7], v[8], v[9]])
with open(OUTDIR + "/%s_prov.json" % SCENE, "w") as f:
    json.dump({"scene": SCENE,
               "vertex_files": [[n, base[n], len(verts[n])] for n in vtx_names],
               "vertices": flat, "faces": faces, "materials": materials,
               "face_src": src, "root_final": root_final}, f)

used = collections.Counter(f[3] for f in faces)
print("scene:", SCENE, " triangles:", len(faces), " materials:", len(materials))
print("problems:", dict(problems))
print("call targets reached more than once (their state may differ per call):", repeat_calls[0])
for op, c in sorted(unknown_ops.items()):
    print("unknown opcode 0x%02X: %d lists, first seen %s" % (op, c, examples[op]))
for p, c in external.most_common(5):
    print("references outside the scene:", c, "->", p)
print()
for mi, c in used.most_common():
    m = materials[mi]
    print("%5d tris  tex %-6s pal %-6s type %s %sx%s" % (
        c, (m["texture"] or "-")[-6:], (m["palette"] or "-")[-6:], m["type"], m["w"], m["h"]))
used_tex = set(m["texture"] for m in materials if m["texture"])
unused = sorted(n.split("/")[-1][-6:] for n in tex_info if "Tex_" in n and n.split("/")[-1] not in used_tex)
print()
print("textures never used by a triangle:", len(unused), unused)
missing = [m["png"] for m in materials if m["png"] and
           not os.path.exists(OUTDIR + "/textures/" + SCENE + "/" + m["png"])]
print("material PNGs missing from the textures folder:", len(missing))
print("wrote", OUTDIR + "/%s_prov.json" % SCENE)