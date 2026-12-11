# Put the new default.shader.glsl into a COPY of your installed 2ship.o2r. Nothing in the game folder is changed.
#   python3 engine/patchers/swap_shader.py [path/to/default.shader.glsl]   -> writes ~/2ship_normals.o2r
#   Reads 2ship.o2r from $SHIP_GAME_DIR (default ~/2s2h). Without an argument it uses the
#   2ship2harkinian checkout next to this repo.
import os, sys, zipfile

HOME = os.path.expanduser("~")
GAME_DIR = os.environ.get("SHIP_GAME_DIR", os.path.join(HOME, "2s2h"))  # 2S2H folder with mm.o2r and mods/
SRC_ARCHIVE = GAME_DIR + "/2ship.o2r"
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SHADER = sys.argv[1] if len(sys.argv) > 1 else os.path.join(REPO, "2ship2harkinian/mm/assets/custom/shaders/opengl/default.shader.glsl")
OUT = HOME + "/2ship_normals.o2r"

new = open(SHADER, "rb").read()
if b"o_normals" not in new:
    sys.exit("the shader file does not contain o_normals - is stage 1 applied? Nothing written.")
zin = zipfile.ZipFile(SRC_ARCHIVE)
cands = [i for i in zin.infolist() if i.filename.endswith("default.shader.glsl")]
if len(cands) > 1:
    cands = [i for i in cands if "opengl" in i.filename] or cands
if len(cands) != 1:
    print("expected exactly one default.shader.glsl in the archive, found:")
    for i in cands: print("  ", i.filename, i.file_size)
    sys.exit("Nothing written.")
target = cands[0]
print("replacing %s (%d bytes) with your shader (%d bytes)" % (target.filename, target.file_size, len(new)))
with zipfile.ZipFile(OUT, "w") as zout:
    for info in zin.infolist():
        data = new if info.filename == target.filename else zin.read(info.filename)
        zi = zipfile.ZipInfo(info.filename, info.date_time)
        zi.compress_type = info.compress_type
        zi.external_attr = info.external_attr
        zout.writestr(zi, data)
print("wrote", OUT, "with", len(zin.infolist()), "entries (same as the original)")
