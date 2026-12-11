import bpy, json, os

HOME = os.path.expanduser("~")
GAME_DIR = os.environ.get("SHIP_GAME_DIR", os.path.join(HOME, "2s2h"))  # 2S2H folder with mm.o2r and mods/
WORK_DIR = os.environ.get("SHIP_WORK_DIR", os.path.join(HOME, "2s2h_work"))  # JSON/PNG cache
SCENE = "Z2_CLOCKTOWER"
JSON_PATH = WORK_DIR + "/%s.json" % SCENE
TEXDIR = WORK_DIR + "/textures/%s/" % SCENE
S = 0.01
COLL = "Z2_CLOCKTOWER.001"   # collection to read

d = json.load(open(JSON_PATH))
V = d["vertices"]
mats = d["materials"]
parts = d["parts"]

bl_mats, missing = [], 0
for i, m in enumerate(mats):
    mat = bpy.data.materials.new("%s_mat%02d_%s" % (SCENE, i, (m["texture"] or "none")[-6:]))
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if m["png"]:
        path = TEXDIR + m["png"]
        if os.path.exists(path) and bsdf:
            img = bpy.data.images.load(path, check_existing=True)
            tex = mat.node_tree.nodes.new("ShaderNodeTexImage")
            tex.image = img
            tex.interpolation = "Closest"
            mat.node_tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
            mat.node_tree.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
            mat.surface_render_method = 'DITHERED'
        else:
            missing += 1
    bl_mats.append(mat)

by_part = {}
for f, p in zip(d["faces"], d["face_part"]):
    a, b, c, m = f
    if a == b or b == c or a == c:
        continue
    by_part.setdefault(p, []).append((a, b, c, m))

coll = bpy.data.collections.new(COLL)
bpy.context.scene.collection.children.link(coll)

for p, fl in sorted(by_part.items()):
    used = sorted(set(x for f in fl for x in f[:3]))
    remap = {o: n for n, o in enumerate(used)}
    coords = [(V[o][0] * S, -V[o][2] * S, V[o][1] * S) for o in used]
    faces = [(remap[a], remap[b], remap[c]) for a, b, c, m in fl]
    mesh = bpy.data.meshes.new(parts[p])
    mesh.from_pydata(coords, [], faces)
    mesh.update()
    if len(mesh.vertices) != len(used) or len(mesh.polygons) != len(faces):
        raise RuntimeError("Blender changed counts for " + parts[p])
    mat_ids = sorted(set(f[3] for f in fl))
    slot = {m: i for i, m in enumerate(mat_ids)}
    for m in mat_ids:
        mesh.materials.append(bl_mats[m])
    uv = mesh.uv_layers.new(name="UVMap")
    for poly in mesh.polygons:
        gm = fl[poly.index][3]
        poly.material_index = slot[gm]
        w, h = mats[gm]["w"], mats[gm]["h"]
        if not (w and h):
            continue
        for li in poly.loop_indices:
            v = V[used[mesh.loops[li].vertex_index]]
            uv.data[li].uv = (v[3] / 32.0 / w, 1.0 - v[4] / 32.0 / h)
    attr = mesh.attributes.new("orig_index", "INT", "POINT")
    attr.data.foreach_set("value", used)
    obj = bpy.data.objects.new(parts[p], mesh)
    coll.objects.link(obj)

lines = ["parts: %d" % len(by_part), "materials: %d (%d textures missing)" % (len(mats), missing)]
print(lines)
def draw(self, context):
    for l in lines:
        self.layout.label(text=l)
bpy.context.window_manager.popup_menu(draw, title="Tower import", icon="INFO")
