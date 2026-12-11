import re, os, sys, struct, zipfile, collections

HOME = os.path.expanduser("~")
GAME_DIR = os.environ.get("SHIP_GAME_DIR", os.path.join(HOME, "2s2h"))  # 2S2H folder with mm.o2r and mods/
WORK_DIR = os.environ.get("SHIP_WORK_DIR", os.path.join(HOME, "2s2h_work"))  # JSON/PNG cache
GAME = GAME_DIR
SCENE = sys.argv[1] if len(sys.argv) > 1 else "Z2_CLOCKTOWER"
MODPATH = GAME + "/mods/9_clocktown_edit.o2r"
if not os.path.exists(MODPATH):
    sys.exit("not found: " + MODPATH)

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

base_z = zipfile.ZipFile(GAME + "/mm.o2r")
mod_z = zipfile.ZipFile(MODPATH)
all_names = base_z.namelist()
base_names = set(all_names)

# 1. what did the edit archive change, vertex by vertex?
FMT = "<hhhHhhBBBB"
changed = {}
n_vtx = n_other = n_new = 0
notes = []
for n in mod_z.namelist():
    if n not in base_names:
        n_new += 1
        continue
    if "Vtx_" not in n:
        n_other += 1
        continue
    a, b = base_z.read(n), mod_z.read(n)
    n_vtx += 1
    if len(a) != len(b) or a[:0x48] != b[:0x48]:
        notes.append("header or size differs: " + n.split("/")[-1])
        continue
    cnt = struct.unpack_from("<I", a, 0x44)[0]
    if len(a) != 0x48 + 16 * cnt:
        notes.append("unexpected layout: " + n.split("/")[-1])
        continue
    for i in range(cnt):
        o = 0x48 + 16 * i
        if a[o:o + 16] != b[o:o + 16]:
            changed[(n, i)] = (struct.unpack_from(FMT, a, o), struct.unpack_from(FMT, b, o))

# 2. walk the scene's display lists, tracking matrix state at vertex-load time
by_hash = {crc64(n): n for n in all_names}
pre = "scenes/nonmq/%s/" % SCENE
dl_names = sorted(n for n in all_names if n.startswith(pre) and "DL_" in n)
data = {n: base_z.read(n) for n in dl_names}
BIG = {0x20, 0x31, 0x32, 0x33, 0x35, 0x36, 0x42}   # the 16-byte commands in the reader
CALLS = {0x31, 0x35}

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
roots = [n for n in dl_names if crc64(n) not in called]

seen = {}
slots = {}
st = {"depth": 0, "ops": 0, "idx_calls": 0, "capped": False, "plain": 0, "mtx": 0}
mtx_used = collections.Counter()

def tri3(w):
    return ((w >> 16) & 0xFF) // 2, ((w >> 8) & 0xFF) // 2, (w & 0xFF) // 2

def run(name, cdepth):
    if cdepth > 16:
        return
    d = data[name]
    pos = 0x48
    while pos + 8 <= len(d):
        st["ops"] += 1
        if st["ops"] > 3000000:
            st["capped"] = True
            return
        w0, w1 = struct.unpack_from("<II", d, pos)
        op = w0 >> 24
        if op == 0xDF:
            return
        if op in BIG:
            if pos + 16 > len(d):
                return
            w2, w3 = struct.unpack_from("<II", d, pos + 8)
            h = (w2 << 32) | w3
            if op == 0x32:
                n = (w0 >> 12) & 0xFF
                v0 = ((w0 >> 1) & 0x7F) - n
                vn = by_hash.get(h)
                flag = 1 if st["depth"] > 0 else 2
                if v0 >= 0:
                    for k in range(n):
                        idx = w1 // 16 + k
                        slots[v0 + k] = flag
                        if (vn, idx) in changed:
                            seen[(vn, idx)] = seen.get((vn, idx), 0) | flag
            elif op in CALLS:
                t = by_hash.get(h)
                if t in data:
                    run(t, cdepth + 1)
            elif op == 0x36:
                mtx_used[by_hash.get(h, "hash %016x" % h)] += 1
            pos += 16
            continue
        if op == 0xDA:
            st["depth"] += 1
        elif op == 0xD8:
            st["depth"] = max(0, st["depth"] - 1)
        elif op == 0xDE:
            st["idx_calls"] += 1
        elif op in (5, 6, 7):
            groups = [tri3(w0)] if op == 5 else [tri3(w0), tri3(w1)]
            for g in groups:
                fl = [slots.get(s) for s in g]
                if None in fl:
                    continue
                st["mtx" if 1 in fl else "plain"] += 1
        pos += 8

for r in roots:
    slots.clear()
    st["depth"] = 0
    run(r, 0)

# 3. report
LABEL = {0: "never loaded", 1: "UNDER MATRIX", 2: "plain", 3: "BOTH"}
print("mod:", os.path.basename(MODPATH), "| vertex files:", n_vtx, "| other overrides:", n_other, "| new files:", n_new)
for x in notes:
    print("  note:", x)
print("changed vertices:", len(changed))
print("  position changed:", sum(1 for o, w in changed.values() if o[:3] != w[:3]),
      "(only y changed: %d)" % sum(1 for o, w in changed.values() if o[0] == w[0] and o[2] == w[2] and o[1] != w[1]))
print("  UV changed:", sum(1 for o, w in changed.values() if o[4:6] != w[4:6]))
print("  color/normal bytes changed:", sum(1 for o, w in changed.values() if o[6:10] != w[6:10]))
print("  flag changed:", sum(1 for o, w in changed.values() if o[3] != w[3]))
print("  how the scene draws them:", dict(collections.Counter(LABEL[seen.get(k, 0)] for k in changed)))
for (n, i), (o, w) in sorted(changed.items())[:12]:
    print("   %s[%d] d=(%d,%d,%d) uv %s->%s rgba %s->%s %s" % (
        n.rsplit("_", 1)[-1], i, w[0] - o[0], w[1] - o[1], w[2] - o[2],
        o[4:6], w[4:6], o[6:10], w[6:10], LABEL[seen.get((n, i), 0)]))
print()
print("scene %s: %d lists, %d roots, triangle draws: %d plain, %d under a matrix" % (
    SCENE, len(dl_names), len(roots), st["plain"], st["mtx"]))
print("calls by index (0xDE) not followed:", st["idx_calls"], "| capped:", st["capped"])
print("matrix loads:", sum(mtx_used.values()), "| distinct matrix resources:", len(mtx_used))
for nm, c in mtx_used.most_common(2):
    print("  %dx %s" % (c, nm))
    if nm in base_names:
        b = base_z.read(nm)
        print("  size", len(b))
        for i in range(0, min(len(b), 0x90), 16):
            print("   %04x  %s" % (i, b[i:i + 16].hex(" ")))
