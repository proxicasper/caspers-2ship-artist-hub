import os, sys, math, struct, zipfile, types, shutil
from types import SimpleNamespace as NS
from collections import Counter
HOME = "/tmp/wb/home_col"; shutil.rmtree(HOME, ignore_errors=True)
GAME = HOME + "/2s2h"; os.makedirs(GAME + "/mods"); os.environ["HOME"] = HOME
V = [(0,0,0),(100,0,0),(100,0,100),(0,0,100),(0,50,0),(100,50,0),(100,50,100),(0,50,100)]
quads = [(0,3,2,1),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)]
def plane(A,B,C):
    u=[B[i]-A[i] for i in range(3)]; v=[C[i]-A[i] for i in range(3)]
    cr=(u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0]); ln=math.sqrt(sum(x*x for x in cr))
    n=[x/ln for x in cr]; return tuple(int(round(x*32767)) for x in n), int(round(-sum(n[i]*A[i] for i in range(3))))
polys=[]; k=0
for q in quads:
    for tri in ((q[0],q[1],q[2]),(q[0],q[2],q[3])):
        nq,dist=plane(*[V[i] for i in tri])
        a=tri[0]|((1 if k==3 else 0)<<13); b=tri[1]|((4 if k==5 else 0)<<13)
        polys.append((k%2,a,b,tri[2])+nq+(dist,)); k+=1
tail = struct.pack("<I",2)+struct.pack("<2I",0x1234,0x5678)+struct.pack("<2I",0x9ABC,0xDEF0)+struct.pack("<I",1)+struct.pack("<HhI",1,2,0)+struct.pack("<I",0)+struct.pack("<I",1)+struct.pack("<5hI",1,2,3,4,5,6)
b=bytearray(b"HDR_"*16)
b+=struct.pack("<6h",0,0,0,100,50,100)+struct.pack("<I",len(V))+b"".join(struct.pack("<3h",*v) for v in V)
b+=struct.pack("<I",len(polys))+b"".join(struct.pack("<4H3hh",*p) for p in polys)+tail
NAME="scenes/nonmq/Z2_TEST/Z2_TESTCollisionHeader_000000"
with zipfile.ZipFile(GAME+"/mm.o2r","w") as zo: zo.writestr(NAME,bytes(b))
S=0.01
class Ident:
    def __matmul__(s,v): return NS(x=v.x,y=v.y,z=v.z)
def bl(p): return NS(x=p[0]*S,y=-p[2]*S,z=p[1]*S)
def mesh(verts, faces):   # faces: (vertex ids, type or None, flags)
    mats=[NS(name="col_type_%02d"%i) for i in range(2)]+[NS(name="Material.001")]
    polys=[]
    for i,(vs,t,fl) in enumerate(faces):
        polys.append(NS(vertices=list(vs),material_index=(2 if t is None else t),index=i))
    me=NS(vertices=[NS(co=bl(p)) for p in verts],polygons=polys,materials=mats,
          attributes=NS(get=lambda n,d=[NS(value=f[2]) for f in faces]: NS(data=d) if n=="col_flags" else None))
    return NS(type="MESH",data=me,matrix_world=Ident(),name="Z2_TEST_col")
def run(obj, dry=False):
    bpy=types.ModuleType("bpy"); bpy.data=NS(collections={"Z2_TEST_col":NS(all_objects=[obj])})
    bpy.context=NS(window_manager=NS(popup_menu=lambda *a,**k:None)); sys.modules["bpy"]=bpy
    t=open("/mnt/user-data/outputs/col_write_back.py").read().replace('SCENE = "Z2_CLOCKTOWER"','SCENE = "Z2_TEST"').replace("DRY_RUN = True","DRY_RUN = %s"%dry)
    ns={"__name__":"t"}; exec(compile(t,"col_write_back.py","exec"),ns); return ns
def parse(d):
    p=0x40
    def u(f):
        nonlocal p; v=struct.unpack_from("<"+f,d,p); p+=struct.calcsize("<"+f); return v
    mn,mx=u("3h"),u("3h"); vs=[u("3h") for _ in range(u("I")[0])]; ps=[u("4H3hh") for _ in range(u("I")[0])]
    return mn,mx,vs,ps,d[p:]
def sem(vs,ps):   # polygons as (type, flags, canonical coordinates, normal, dist)
    out=Counter()
    for t,a,b,c,nx,ny,nz,dist in ps:
        idx=[a&0x1FFF,b&0x1FFF,c&0x1FFF]; pts=[vs[i] for i in idx]; m=min(range(3),key=lambda i:pts[i]); pts=pts[m:]+pts[:m]
        out[(t,(a>>13,b>>13,c>>13),tuple(pts),(nx,ny,nz),dist)]+=1
    return out
omn,omx,ovs,ops,otail=parse(bytes(b))
# 1. unedited round trip (what the importer produces)
faces=[((q[1]&0x1FFF,q[2]&0x1FFF,q[3]&0x1FFF),q[0],(q[1]>>13)|((q[2]>>13)<<3)|((q[3]>>13)<<6)) for q in [(p[0],p[1],p[2],p[3]) for p in ops]]
ns=run(mesh(ovs,faces)); print("\n".join(ns["lines"]))
nmn,nmx,nvs,nps,ntail=parse(ns["out"])
assert sem(nvs,nps)==sem(ovs,ops) and ntail==otail and len(nvs)==8 and not ns["used_fallback"]
print("round trip identical (types, flags, planes) and tail bytes untouched")
# 2. edits: delete one wall polygon, add a ramp face with no col_type material, an explicit type-1 face, a quad, a zero-area triangle
vs2=list(ovs)+[(50,25,50),(150,25,50),(100,25,0),(100,25,100)]
faces2=faces[1:]+[((8,9,10),None,0),((8,9,11),1,0),((8,9,10,11),0,0),((8,8,9),0,0)]
ns=run(mesh(vs2,faces2)); print("\n".join(ns["lines"]))
nmn,nmx,nvs,nps,ntail=parse(ns["out"])
assert len(nps)==len(ops)-1+2 and ns["used_fallback"]==1 and ns["nontri"]==1 and ns["dropped_degenerate"]==1 and ntail==otail
for t,a,b,c,nx,ny,nz,dist in nps:       # every stored plane must match its own vertices
    P=[nvs[i&0x1FFF] for i in (a,b,c)]; q,dd=plane(*P); assert (q,dd)==((nx,ny,nz),dist),(q,dd,nx,ny,nz,dist)
assert nmn[0]<=0 and nmx[0]>=150
removed=sem(ovs,ops)-sem(nvs,nps)
assert sum(removed.values())==1
print("edit test OK: 1 removed, 2 added, planes consistent, bounds widened, 1 non-triangle and 1 zero-area dropped")
