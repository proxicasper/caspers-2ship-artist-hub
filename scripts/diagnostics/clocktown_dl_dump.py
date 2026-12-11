import re, os, sys, struct, zipfile

HOME = os.path.expanduser("~")
GAME_DIR = os.environ.get("SHIP_GAME_DIR", os.path.join(HOME, "2s2h"))  # 2S2H folder with mm.o2r and mods/
WORK_DIR = os.environ.get("SHIP_WORK_DIR", os.path.join(HOME, "2s2h_work"))  # JSON/PNG cache
O2R = GAME_DIR + "/mm.o2r"
SCENE = "Z2_CLOCKTOWER"
VTX = sys.argv[1] if len(sys.argv) > 1 else "002A90"
MAXLISTS = 4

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
names = z.namelist()
by_hash = {crc64(n): n for n in names}
pre = "scenes/nonmq/%s/" % SCENE
BIG = {0x20, 0x31, 0x32, 0x33, 0x35, 0x36, 0x42}

def short(n):
    return n.split("/")[-1] if n else "(hash not in archive)"

def t3(w):
    return tuple(((w >> s) & 0xFF) // 2 for s in (16, 8, 0))

vt = [n for n in names if n.startswith(pre) and ("Vtx_" + VTX) in n]
if not vt:
    sys.exit("no vertex file ending in " + VTX)
vname = vt[0]
vd = z.read(vname)
print("vertex file:", short(vname), "| vertices:", struct.unpack_from("<I", vd, 0x44)[0])

def walk(d):
    pos = 0x48
    while pos + 8 <= len(d):
        w0, w1 = struct.unpack_from("<II", d, pos)
        op = w0 >> 24
        if op in BIG:
            if pos + 16 > len(d):
                return
            w2, w3 = struct.unpack_from("<II", d, pos + 8)
            yield pos, op, w0, w1, by_hash.get((w2 << 32) | w3)
            pos += 16
        else:
            yield pos, op, w0, w1, None
            if op == 0xDF:
                return
            pos += 8

shown = total = 0
for dn in sorted(n for n in names if n.startswith(pre) and "DL_" in n):
    d = z.read(dn)
    if not any(op == 0x32 and tgt == vname for _, op, _, _, tgt in walk(d)):
        continue
    total += 1
    if shown >= MAXLISTS:
        continue
    shown += 1
    print("\n== %s (%d bytes)" % (short(dn), len(d)))
    for pos, op, w0, w1, tgt in walk(d):
        if op == 0x32:
            n = (w0 >> 12) & 0xFF
            print("  %04x VTX  n=%d slot=%d idx=%d..%d  %s" % (pos, n, ((w0 >> 1) & 0x7F) - n, w1 // 16, w1 // 16 + n - 1, short(tgt)))
        elif op == 0x20:
            print("  %04x TEX/PAL  %s" % (pos, short(tgt)))
        elif op in (0x31, 0x35):
            print("  %04x CALL  %s" % (pos, short(tgt)))
        elif op == 0x05:
            print("  %04x TRI  %s" % (pos, t3(w0)))
        elif op in (0x06, 0x07):
            print("  %04x TRI  %s %s" % (pos, t3(w0), t3(w1)))
        elif op == 0xDF:
            print("  %04x END" % pos)
        else:
            print("  %04x op 0x%02X %08x %08x%s" % (pos, op, w0, w1, ("  -> " + short(tgt)) if tgt else ""))
print("\nlists that load this vertex file: %d (showed %d)" % (total, shown))
