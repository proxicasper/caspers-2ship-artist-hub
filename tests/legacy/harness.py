import os, sys, re, json, struct, zipfile, shutil, subprocess, types, random
from types import SimpleNamespace as NS
from collections import Counter

ROOT = "/tmp/wb/home"
shutil.rmtree(ROOT, ignore_errors=True)
def mkhome(h):
    os.makedirs(h + "/2ship2harkinian/libultraship/src/ship/utils", exist_ok=True)
    os.makedirs(h + "/2s2h/mods", exist_ok=True)
    os.makedirs(h + "/2s2h_work", exist_ok=True)
    # any consistent 256-entry table works for the test
    tab = []
    for i in range(256):
        c = i << 56
        for _ in range(8):
            c = ((c << 1) ^ 0x42F0E1EBA9EA3693) & ((1 << 64) - 1) if c & (1 << 63) else (c << 1) & ((1 << 64) - 1)
        tab.append(c)
    open(h + "/2ship2harkinian/libultraship/src/ship/utils/StrHash64.cpp", "w").write(
        "uint64_t CRC64_Table[256] = {\n" + ",\n".join("0x%016X" % c for c in tab) + "\n};\n")
    return tab
tab = mkhome(ROOT)
M64 = (1 << 64) - 1
def crc64(s):
    c = M64
    for b in s.encode():
        c = tab[((c >> 56) ^ b) & 0xFF] ^ ((c << 8) & M64)
    return c

SC = "Z2_TEST"
pre = "scenes/nonmq/%s/" % SC
VTX = pre + "Z2_TEST_room_00Vtx_000000"
TEX1 = pre + "Z2_TEST_room_00Tex_000010"
TEX2 = pre + "Z2_TEST_room_00Tex_000020"
ROOTDL = pre + "Z2_TEST_room_00DL_000100"
SUBDL = pre + "Z2_TEST_room_00DL_000200"

verts = [(0,0,0),(100,0,0),(0,0,100),(100,0,100),(0,0,200),(100,0,200),(300,0,0),(400,0,0),(300,0,100)]
def vrec(i, p): return struct.pack("<hhhHhhBBBB", p[0], p[1], p[2], 0, p[0], p[2], 10+i, 20, 30, 255)
vtxfile = bytes(0x40) + struct.pack("<II", 0x19, len(verts)) + b"".join(vrec(i, p) for i, p in enumerate(verts))
def texfile(t, w, h):
    return bytes(0x40) + struct.pack("<IIII", t, w, h, w*h*2) + bytes(0x10 - 16 + 0) + bytes(w*h*2)
def big(op, w0low, w1, name):
    h = crc64(name)
    return struct.pack("<IIII", (op << 24) | w0low, w1, h >> 32, h & 0xFFFFFFFF)
def tri1(a,b,c): return struct.pack("<II", 0x05000000 | (a*2<<16) | (b*2<<8) | c*2, 0)
def tri2(t1, t2):
    return struct.pack("<II", 0x06000000 | (t1[0]*2<<16)|(t1[1]*2<<8)|t1[2]*2, (t2[0]*2<<16)|(t2[1]*2<<8)|t2[2]*2)
END = struct.pack("<II", 0xDF000000, 0)
def op8(op, w1=0): return struct.pack("<II", op << 24, w1)
def setup(tex):
    return (op8(0xE7) + big(0x20,0,0,tex) + op8(0xF5,0x07054150) + op8(0xE6) + op8(0xF3,0x073FF100) + op8(0xE7)
            + op8(0xF5,0x00054150) + op8(0xF2,0x0007C07C) + op8(0xFA,0xFFFFFFFF) + op8(0xD9,0x00230405))
root = bytes(0x48) + setup(TEX1) + big(0x32,(6<<12)|(6<<1),0,VTX) + struct.pack('<II',0xDA380003,0x0D0001C1) + tri1(0,1,2) + tri1(1,3,2) + tri2((2,3,4),(3,5,4)) + big(0x31,0,0,SUBDL) + END
sub  = bytes(0x48) + setup(TEX2) + big(0x32,(3<<12)|(3<<1),6*16,VTX) + tri1(0,1,2) + END
entries = {VTX: vtxfile, TEX1: texfile(2,8,8), TEX2: texfile(2,8,8), ROOTDL: root, SUBDL: sub}
GAME = ROOT + "/2s2h"
with zipfile.ZipFile(GAME + "/mm.o2r", "w") as zo:
    for n, d in entries.items(): zo.writestr(n, d)

def run_exporter(script, home, scene):
    env = dict(os.environ, HOME=home)
    r = subprocess.run([sys.executable, script, scene], env=env, capture_output=True, text=True)
    if r.returncode: print(r.stdout, r.stderr); raise SystemExit("exporter failed")
    return r.stdout
shutil.copy("/tmp/exporter_orig.py", "/tmp/wb/exporter_orig.py")
print(run_exporter("/tmp/wb/exporter_orig.py", ROOT, SC).splitlines()[0])
print(run_exporter("/mnt/user-data/outputs/clocktown_export_prov.py", ROOT, SC).splitlines()[0])
D = json.load(open(ROOT + "/2s2h_work/Z2_TEST.json"))
P = json.load(open(ROOT + "/2s2h_work/Z2_TEST_prov.json"))
assert D["faces"] == P["faces"]
print("faces:", P["faces"]); print("src:", P["face_src"]); print("root_final:", P["root_final"])
json.dump({"ROOT": ROOT}, open("/tmp/wb/ctx.json", "w"))
