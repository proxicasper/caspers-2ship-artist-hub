# Import the scene's ORIGINAL collision into Blender as an editable mesh.
# Run in Blender's Text Editor (Alt+P). Creates the collection Z2_CLOCKTOWER_col.
#
# Each face is one collision polygon. Its surface type is shown by its material
# (col_type_NN, one colour per type): to change a face's type, give it another col_type_NN material.
# Faces also carry an integer attribute col_flags (the three flag bits that sit above the vertex
# indices: ignore-camera, ignore-entity and so on). New faces start with 0.
# Same coordinate mapping as the visual mesh, so the two line up.
import bpy, colorsys, os, struct, zipfile

HOME = os.path.expanduser("~")
GAME_DIR = os.environ.get("SHIP_GAME_DIR", os.path.join(HOME, "2s2h"))  # 2S2H folder with mm.o2r and mods/
WORK_DIR = os.environ.get("SHIP_WORK_DIR", os.path.join(HOME, "2s2h_work"))  # JSON/PNG cache
SCENE = "Z2_CLOCKTOWER"
O2R = GAME_DIR + "/mm.o2r"
COLL = SCENE + "_col"
S = 0.01

z = zipfile.ZipFile(O2R)
name = next(n for n in z.namelist() if n.startswith("scenes/nonmq/%s/" % SCENE) and "CollisionHeader" in n)
d = z.read(name)
p = 0x40
def u(fmt):
    global p
    v = struct.unpack_from("<" + fmt, d, p)
    p += struct.calcsize("<" + fmt)
    return v
u("6h")
verts = [u("3h") for _ in range(u("I")[0])]
polys = [u("4H3hh") for _ in range(u("I")[0])]
ntypes = u("I")[0]

coords = [(v[0] * S, -v[2] * S, v[1] * S) for v in verts]       # game (x, y up, z) -> Blender (x, -z, y)
faces, ptype, pflags = [], [], []
for t, a, b, c, nx, ny, nz, dist in polys:
    faces.append((a & 0x1FFF, b & 0x1FFF, c & 0x1FFF))
    ptype.append(t)
    pflags.append((a >> 13) | ((b >> 13) << 3) | ((c >> 13) << 6))

mesh = bpy.data.meshes.new(COLL)
mesh.from_pydata(coords, [], faces)
mesh.update()
for i in range(ntypes):
    mat = bpy.data.materials.new("col_type_%02d" % i)
    r, g, b = colorsys.hsv_to_rgb((i * 0.61803) % 1.0, 0.65, 0.95)
    mat.diffuse_color = (r, g, b, 1.0)
    mesh.materials.append(mat)
attr = mesh.attributes.new("col_flags", "INT", "FACE")
for poly in mesh.polygons:
    poly.material_index = min(ptype[poly.index], ntypes - 1)
attr.data.foreach_set("value", pflags)
ref = mesh.attributes.new("col_poly", "INT", "FACE")
ref.data.foreach_set("value", list(range(len(faces))))   # original polygon number, for reference only

obj = bpy.data.objects.new(COLL, mesh)
coll = bpy.data.collections.new(COLL)
bpy.context.scene.collection.children.link(coll)
coll.objects.link(obj)

lines = ["collision imported: %d vertices, %d polygons, %d surface types" % (len(verts), len(faces), ntypes),
         "collection %s, object %s" % (COLL, COLL)]
print("\n".join(lines))
def draw(self, context):
    for l in lines:
        self.layout.label(text=l)
bpy.context.window_manager.popup_menu(draw, title="Collision import", icon="INFO")
