import re, os, sys, struct, zipfile, json
HOME = os.path.expanduser("~")
GAME_DIR = os.environ.get("SHIP_GAME_DIR", os.path.join(HOME, "2s2h"))  # 2S2H folder with mm.o2r and mods/
WORK_DIR = os.environ.get("SHIP_WORK_DIR", os.path.join(HOME, "2s2h_work"))  # JSON/PNG cache
O2R = GAME_DIR + "/mm.o2r"
SCENE = "Z2_CLOCKTOWER"
WANT = ["013000","01F380","01FB80","01BB80","01B180","017780","01C200","01C600",
        "01C800","01CA00","016000","016800","016900","016980","016A00","016C00"]
src = open(HOME + "/2ship2harkinian/libultraship/src/ship/utils/StrHash64.cpp").read()
start = src.index("CRC64_Table[256]")
table = [int(x, 16) for x in re.findall(r"0x[0-9A-Fa-f]{16}", src[start:src.index("};", start)])]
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
dls = sorted(n for n in names if n.startswith(pre) and "DL_" in n)
STD8 = {0x00,0x03,0x05,0x06,0x07,0xD7,0xD8,0xD9,0xDA,0xDB,0xE2,0xE3,0xE6,0xE7,0xE8,0xE9,
        0xF0,0xF2,0xF3,0xF4,0xF5,0xF7,0xF8,0xF9,0xFA,0xFB,0xFC,0xFD}
BIG = {0x20,0x31,0x32,0x33,0x35,0x36,0x42}
STATE = {0xE2,0xE3,0xFA,0xFB,0xFC,0xD9,0xD7,0xD8,0xF8,0xF9}
EXPECT = [0xE7,0x20,0xF5,0xE6,0xF3,0xE7,0xF5,0xF2]
def parse(d):
    cmds, pos = [], 0x48
    while pos + 8 <= len(d):
        op = struct.unpack_from("<I", d, pos)[0] >> 24
        if op in BIG:
            if pos + 16 > len(d): break
            cmds.append((pos, op, d[pos:pos+16])); pos += 16
        elif op in STD8 or op == 0xDF:
            cmds.append((pos, op, d[pos:pos+8])); pos += 8
            if op == 0xDF: break
        else:
            cmds.append((pos, op, None)); break
    return cmds
def skey(op, raw):
    return (op, raw[:4]) if op in (0xE2, 0xE3, 0xD9) else (op,)
def diff(a, b):
    return [v for k, v in b.items() if a.get(k) != v]
short = lambda n: n.split("/")[-1]
plan = {}
for n in dls:
    cmds = parse(z.read(n))
    state, cur, blocks, snap, ntri, order = {}, None, {}, {}, {}, []
    trunc = False
    for i, (pos, op, raw) in enumerate(cmds):
        if raw is None:
            trunc = True; break
        if op in STATE:
            state[skey(op, raw)] = raw
        elif op == 0x20:
            w2, w3 = struct.unpack_from("<II", raw, 8)
            tn = by_hash.get((w2 << 32) | w3)
            if tn and "Tex_" in tn:
                cur = tn
                s = i - 1 if i > 0 and cmds[i-1][1] == 0xE7 else i
                e = i
                while e < len(cmds) and e < i + 8 and cmds[e][1] != 0xF2:
                    e += 1
                blk = cmds[s:e+1]
                if cur not in blocks:
                    lead = [] if blk[0][1] == 0xE7 else [0xE7]; blocks[cur] = (bytes.fromhex("E700000000000000") * len(lead) + b"".join(c[2] for c in blk if c[2]), lead + [c[1] for c in blk])
                    order.append(cur)
        elif op in (5, 6, 7) and cur:
            snap.setdefault(cur, dict(state))
            ntri[cur] = ntri.get(cur, 0) + (1 if op == 5 else 2)
    hits = [t for t in order if t[-6:] in WANT and t in snap]
    if not hits:
        continue
    final, final_tex = dict(state), cur
    plain_end = bool(cmds) and cmds[-1][1] == 0xDF
    print("== %s  (%d bytes, final tex %s, plain END: %s%s)" % (
        short(n), len(z.read(n)), (final_tex or "-")[-6:], plain_end, ", TRUNCATED by unknown op" if trunc else ""))
    run, groups, total = dict(final), [], 0
    for t in hits:
        d = diff(run, snap[t]); run.update(snap[t])
        blen = len(blocks[t][0]); cost = 8 * len(d) + blen; total += cost
        ok = "ok" if blocks[t][1] == EXPECT else "UNEXPECTED SEQ " + " ".join("%02X" % o for o in blocks[t][1])
        print("   tex %s  orig tris %3d  state cmds to emit %d  block %d bytes (%s)  +%d bytes" % (
            t[-6:], ntri.get(t, 0), len(d), blen, ok, cost))
        groups.append({"tex": short(t), "orig_tris": ntri.get(t, 0),
                       "state": [v.hex() for v in snap[t].values()], "block": blocks[t][0].hex()})
    rest = diff(run, final)
    fb = blocks.get(final_tex)
    rc = 8 * len(rest) + (len(fb[0]) if fb else 0)
    print("   restore final state: %d state cmds + final block %d bytes = +%d" % (
        len(rest), len(fb[0]) if fb else 0, rc))
    print("   total added (excluding VTX/TRI): %d bytes\n" % (total + rc))
    plan[short(n)] = {"final_tex": short(final_tex) if final_tex else None,
                      "final_state": [v.hex() for v in final.values()],
                      "final_block": fb[0].hex() if fb else None, "groups": groups}
os.makedirs(WORK_DIR, exist_ok=True)
json.dump(plan, open(WORK_DIR + "/tex_insert_plan.json", "w"), indent=1)
print("lists planned:", len(plan), "-> $SHIP_WORK_DIR/tex_insert_plan.json")
