# Read-only. Run in a terminal:  python3 ~/diag_tex_blocks.py Z2_CLOCKTOWER
# For every texture that no display list ends with, shows where the original game uses it and the
# commands that set it up (the stretch just before its first triangles). That tells us whether a
# "texture switch" block can be copied in safely.
import json, os, re, struct, sys, zipfile
from collections import Counter, defaultdict

HOME = os.path.expanduser("~")
GAME_DIR = os.environ.get("SHIP_GAME_DIR", os.path.join(HOME, "2s2h"))  # 2S2H folder with mm.o2r and mods/
WORK_DIR = os.environ.get("SHIP_WORK_DIR", os.path.join(HOME, "2s2h_work"))  # JSON/PNG cache
SCENE = sys.argv[1] if len(sys.argv) > 1 else "Z2_CLOCKTOWER"
GAME = GAME_DIR
P = json.load(open(WORK_DIR + "/%s_prov.json" % SCENE))
src = open(HOME + "/2ship2harkinian/libultraship/src/ship/utils/StrHash64.cpp").read()
start = src.index("CRC64_Table[256]")
table = [int(x, 16) for x in re.findall(r"0x[0-9A-Fa-f]{16}", src[start:src.index("};", start)])]
M64 = (1 << 64) - 1
def crc64(s):
    c = M64
    for b in s.encode():
        c = table[((c >> 56) ^ b) & 0xFF] ^ ((c << 8) & M64)
    return c

z = zipfile.ZipFile(GAME + "/mm.o2r")
names = z.namelist()
by_hash = {crc64(n): n for n in names}
pre = "scenes/nonmq/%s/" % SCENE
BIG = {0x20, 0x31, 0x32, 0x33, 0x35, 0x36, 0x42}

def parse(dl):
    data = z.read(dl)
    cmds, pos = [], 0x48
    while pos + 8 <= len(data):
        w0, w1 = struct.unpack_from("<II", data, pos)
        op = w0 >> 24
        if op in BIG and pos + 16 <= len(data):
            w2, w3 = struct.unpack_from("<II", data, pos + 8)
            cmds.append((pos, op, 16, by_hash.get((w2 << 32) | w3), w0, w1))
            pos += 16
        else:
            cmds.append((pos, op, 8, None, w0, w1))
            pos += 8
        if op == 0xDF:
            break
    return cmds

# which materials have no display list ending with their texture?
direct = {}
for dn in names:
    if dn.startswith(pre) and "DL_" in dn:
        tex = pal = None
        for pos, op, n, tgt, w0, w1 in parse(dn):
            if op == 0x20 and tgt:
                if "TLUT_" in tgt: pal = tgt.split("/")[-1]
                elif "Tex_" in tgt: tex = tgt.split("/")[-1]
        direct[dn] = (tex, pal)
ends = set()
for dn, (t, p) in direct.items():
    if dn in P["root_final"]:
        rt, rp = P["root_final"][dn]
        t, p = (rt.split("/")[-1] if rt else None, rp.split("/")[-1] if rp else None)
    ends.add((t, p))
mats = P["materials"]
missing = [i for i, m in enumerate(mats) if m["texture"] and not any(t == m["texture"] and (not m["palette"] or p == m["palette"]) for t, p in ends)]
print("materials with no display list ending in their texture: %d of %d" % (len(missing), len(mats)))

for m in missing:
    uses = Counter(P["face_src"][i][0] for i, f in enumerate(P["faces"]) if f[3] == m)
    print("\n== %s (%d original triangles)" % (mats[m]["texture"], sum(uses.values())))
    for dl, c in uses.most_common(4):
        print("   used in %s: %d triangles" % (dl.split("/")[-1], c))
    dl = uses.most_common(1)[0][0]
    cmds = parse(dl)
    first = min(P["face_src"][i][1] for i, f in enumerate(P["faces"]) if f[3] == m and P["face_src"][i][0] == dl)
    ti = next(i for i, c in enumerate(cmds) if c[0] == first)
    print("   the 14 commands up to and including its first triangle in %s:" % dl.split("/")[-1])
    for c in cmds[max(0, ti - 13):ti + 1]:
        label = ("-> " + c[3].split("/")[-1]) if c[3] else "w0=%08X w1=%08X" % (c[4], c[5])
        print("     0x%02X %s" % (c[1], label))
