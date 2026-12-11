# Read-only diagnostic. Run in Blender's Text Editor (Alt+P). Changes nothing.
# Question it answers: does a mesh contain several vertices with the same orig_index,
# and are those copies sitting at the SAME position (import made them) or at
# DIFFERENT positions (an extrusion or other edit made them)?
import bpy

COLL = "Z2_CLOCKTOWER.001"
TOL = 0.001   # Blender units (0.1 game units)

coll = bpy.data.collections[COLL]
rows = []
tot = {"objects": 0, "verts": 0, "same": 0, "diff": 0, "shared": 0, "noattr": 0}
for o in coll.all_objects:
    if o.type != "MESH":
        continue
    tot["objects"] += 1
    if len(o.users_collection) > 1:
        tot["shared"] += 1
    me = o.data
    attr = me.attributes.get("orig_index")
    if attr is None:
        tot["noattr"] += 1
        continue
    first = {}
    same = diff = 0
    for v in me.vertices:
        k = attr.data[v.index].value
        if k not in first:
            first[k] = v.co.copy()
        elif (v.co - first[k]).length < TOL:
            same += 1
        else:
            diff += 1
    tot["verts"] += len(me.vertices)
    tot["same"] += same
    tot["diff"] += diff
    if same or diff:
        rows.append((same + diff, o.name, len(me.vertices), same, diff))

rows.sort(reverse=True)
lines = ["%s: %d mesh objects, %d vertices" % (COLL, tot["objects"], tot["verts"]),
         "repeat orig_index at the SAME position: %d" % tot["same"],
         "repeat orig_index at a DIFFERENT position: %d" % tot["diff"],
         "objects also linked in another collection: %d" % tot["shared"],
         "objects without an orig_index attribute: %d" % tot["noattr"]]
for n, name, nv, same, diff in rows[:6]:
    lines.append("%s: %d verts, %d same, %d diff" % (name[-34:], nv, same, diff))
print("\n".join(lines))
for n, name, nv, same, diff in rows:
    print("  %s | verts %d | same %d | diff %d" % (name, nv, same, diff))

def draw(self, context):
    for l in lines:
        self.layout.label(text=l)
bpy.context.window_manager.popup_menu(draw, title="orig_index check", icon="INFO")
