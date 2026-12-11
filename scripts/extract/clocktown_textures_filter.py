import os, sys, struct, zlib, zipfile

HOME = os.path.expanduser("~")
GAME_DIR = os.environ.get("SHIP_GAME_DIR", os.path.join(HOME, "2s2h"))  # 2S2H folder with mm.o2r and mods/
WORK_DIR = os.environ.get("SHIP_WORK_DIR", os.path.join(HOME, "2s2h_work"))  # JSON/PNG cache
O2R = GAME_DIR + "/mm.o2r"
SCENE = sys.argv[1] if len(sys.argv) > 1 else "Z2_BACKTOWN"
SWAP = "swap" in sys.argv[2:]
import json
USED = None
if "used" in sys.argv[2:]:
    j = json.load(open(WORK_DIR + "/%s.json" % SCENE))
    USED = set((m["texture"], m["palette"]) for m in j["materials"] if m["texture"])
OUT = WORK_DIR + "/textures/" + SCENE
os.makedirs(OUT, exist_ok=True)
BITS = {1: 32, 2: 16, 4: 8, 3: 4, 5: 4, 6: 8, 8: 8, 9: 16}

def write_png(path, w, h, px):
    raw = b"".join(b"\x00" + bytes(px[y * w * 4:(y + 1) * w * 4]) for y in range(h))
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        f.write(chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)))
        f.write(chunk(b"IDAT", zlib.compress(raw, 9)))
        f.write(chunk(b"IEND", b""))

def u16(d, i):
    a, b = d[2 * i], d[2 * i + 1]
    return ((b << 8) | a) if SWAP else ((a << 8) | b)

def e5(v):
    return (v << 3) | (v >> 2)

def px16(v):
    return (e5((v >> 11) & 31), e5((v >> 6) & 31), e5((v >> 1) & 31), 255 if v & 1 else 0)

def nib(d, i):
    b = d[i // 2]
    return (b >> 4) if i % 2 == 0 else (b & 15)

def decode(t, w, h, d, pal=None):
    out = bytearray()
    for i in range(w * h):
        if t == 1:
            out += d[4 * i:4 * i + 4]
        elif t == 2:
            out += bytes(px16(u16(d, i)))
        elif t == 3:
            out += bytes(pal[nib(d, i)])
        elif t == 4:
            out += bytes(pal[d[i]] if d[i] < len(pal) else (0, 0, 0, 0))
        elif t == 5:
            v = nib(d, i) * 17
            out += bytes((v, v, v, 255))
        elif t == 6:
            out += bytes((d[i], d[i], d[i], 255))
        elif t == 8:
            v = (d[i] >> 4) * 17
            out += bytes((v, v, v, (d[i] & 15) * 17))
        elif t == 9:
            out += bytes((d[2 * i], d[2 * i], d[2 * i], d[2 * i + 1]))
    return out

z = zipfile.ZipFile(O2R)
pre = "objects/%s/" % SCENE
names = sorted(n for n in z.namelist() if n.startswith(pre))

def load(n):
    d = z.read(n)
    t, w, h, size = struct.unpack_from("<IIII", d, 0x40)
    return t, w, h, d[0x50:0x50 + size]

pals = {}
for n in names:
    if n.endswith("TLUT"):
        t, w, h, data = load(n)
        if t == 2:
            p = [px16(u16(data, i)) for i in range(len(data) // 2)]
            pals[n.split("/")[-1]] = (p + [(0, 0, 0, 0)] * 16)[:max(16, len(p))]

done = skipped = 0
for n in names:
    if not n.endswith("Tex"):
        continue
    t, w, h, data = load(n)
    base = n.split("/")[-1]
    if USED is not None and not any(u[0] == base for u in USED):
        continue
    if t not in BITS or len(data) < w * h * BITS[t] // 8:
        print("skipped", base, "type", t, w, h)
        skipped += 1
        continue
    if t in (3, 4):
        for pk, pal in pals.items():
            if USED is not None and (base, pk) not in USED:
                continue
            write_png(OUT + "/%s__pal%s.png" % (base, pk), w, h, decode(t, w, h, data, pal))
            done += 1
    else:
        write_png(OUT + "/%s.png" % base, w, h, decode(t, w, h, data))
        done += 1
print("palettes:", len(pals), " PNGs written:", done, " skipped:", skipped)
print("folder:", OUT, " byte-swap mode:", SWAP)
