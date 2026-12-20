"""
CollisionHeader binary packer/unpacker and quantized plane math.

Ported from col_inspect.py and col_write_back.py.
Handles the exact binary format used by OTRExporter for collision data.
"""

import struct
import math
from typing import List, Tuple, Dict, Any, Optional, Sequence
from dataclasses import dataclass, field


# Collision format constants
COL_HEADER_SIZE = 0x40
MAX_VERTICES = 0x1FFF  # 8191 - vertex index limit (13 bits)
MAX_POLYGONS = 0xFFFF  # 65535

# Surface type classification thresholds (matching game logic)
FLOOR_THRESHOLD = 0.5    # ny > 0.5 -> floor
CEILING_THRESHOLD = -0.8 # ny < -0.8 -> ceiling
MOST_LEAN = 8.0  # walls that lean less than this from top to bottom are made upright
# else -> wall

# Quantization constants
NORMAL_SCALE = 32767.0
DIST_SCALE = 1.0
WATER_BOX_STRUCT = struct.Struct("<5hI")


def s16(v: int) -> int:
    """Convert unsigned 16-bit to signed."""
    return v - 65536 if v >= 32768 else v


def u16(v: int) -> int:
    """Convert signed 16-bit to unsigned."""
    return v & 0xFFFF


def quantize_normal(nx: float, ny: float, nz: float) -> Tuple[int, int, int]:
    """Quantize float normal to 16-bit signed integers."""
    return (
        max(-32767, min(32767, int(round(nx * NORMAL_SCALE)))),
        max(-32767, min(32767, int(round(ny * NORMAL_SCALE)))),
        max(-32767, min(32767, int(round(nz * NORMAL_SCALE))))
    )


def quantize_dist(dist: float) -> int:
    """Quantize plane distance to 16-bit signed integer."""
    return max(-32768, min(32767, int(round(dist))))


def compute_plane_normal(v0: Tuple[float, float, float], 
                         v1: Tuple[float, float, float], 
                         v2: Tuple[float, float, float]) -> Tuple[float, float, float]:
    """Compute unit normal from three vertices (CCW winding)."""
    u = (v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2])
    v = (v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2])
    
    nx = u[1] * v[2] - u[2] * v[1]
    ny = u[2] * v[0] - u[0] * v[2]
    nz = u[0] * v[1] - u[1] * v[0]
    
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if length < 1e-6:
        return (0.0, 1.0, 0.0)
    
    return (nx / length, ny / length, nz / length)


def compute_plane_dist(normal: Tuple[float, float, float], point: Tuple[float, float, float]) -> float:
    """Compute plane distance from normal and point on plane."""
    return -(normal[0] * point[0] + normal[1] * point[1] + normal[2] * point[2])


def upright_wall(corners, normal):
    """The ``(normal, plane distance)`` of a wall that leans a little, as if it stood upright, or None if it leans too
    much. The game takes a leaning wall for ground as well: up to 1 unit past its upper edge it carries on the slope,
    which can hold Link up 20 units or more above the rock. And Link only climbs walls that are upright. The plane goes
    through the highest corner, where Link climbs over."""
    across = math.hypot(normal[0], normal[2])
    heights = [corner[1] for corner in corners]
    if across < 1e-6 or (max(heights) - min(heights)) * abs(normal[1]) > MOST_LEAN * across:
        return None
    upright = (normal[0] / across, 0.0, normal[2] / across)
    top = max(heights)
    offsets = [compute_plane_dist(upright, corner) for corner in corners if corner[1] == top]
    return upright, sum(offsets) / len(offsets)


@dataclass
class CollisionVertex:
    """A single collision vertex (16-bit signed coordinates)."""
    x: int
    y: int
    z: int
    
    def to_tuple(self) -> Tuple[int, int, int]:
        return (self.x, self.y, self.z)
    
    @classmethod
    def from_tuple(cls, t: Tuple[int, int, int]) -> 'CollisionVertex':
        return cls(t[0], t[1], t[2])
    
    def to_game_units(self, scale: float = 0.01) -> Tuple[float, float, float]:
        """Convert to game units (Blender coordinate system)."""
        return (self.x * scale, self.y * scale, self.z * scale)
    
    @classmethod
    def from_game_units(cls, x: float, y: float, z: float, scale: float = 0.01) -> 'CollisionVertex':
        """Create from game units (Blender coordinate system)."""
        return cls(
            int(round(x / scale)),
            int(round(y / scale)),
            int(round(z / scale))
        )


@dataclass
class CollisionPolygon:
    """A collision polygon (triangle) with plane data and surface type."""
    surface_type: int
    a: int
    b: int
    c: int
    nx: int
    ny: int
    nz: int
    dist: int
    
    def vertex_indices(self) -> Tuple[int, int, int]:
        return (self.a & 0x1FFF, self.b & 0x1FFF, self.c & 0x1FFF)
    
    def flags(self) -> Tuple[int, int, int]:
        return (
            (self.a >> 13) & 7,
            (self.b >> 13) & 7,
            (self.c >> 13) & 7
        )
    
    def normal_float(self) -> Tuple[float, float, float]:
        return (self.nx / NORMAL_SCALE, self.ny / NORMAL_SCALE, self.nz / NORMAL_SCALE)
    
    def dist_float(self) -> float:
        return self.dist / DIST_SCALE
    
    def kind(self) -> int:
        ny = self.ny / NORMAL_SCALE
        if ny > FLOOR_THRESHOLD:
            return 0
        elif ny < CEILING_THRESHOLD:
            return 2
        return 1


@dataclass
class SurfaceType:
    word0: int
    word1: int
    
    def to_bytes(self) -> bytes:
        return struct.pack("<II", self.word0, self.word1)
    
    @classmethod
    def from_bytes(cls, data: bytes, offset: int = 0) -> 'SurfaceType':
        w0, w1 = struct.unpack_from("<II", data, offset)
        return cls(w0, w1)


@dataclass
class CameraData:
    cam_type: int
    num_data: int
    index: int
    
    def to_bytes(self) -> bytes:
        return struct.pack("<HhI", self.cam_type, self.num_data, self.index)
    
    @classmethod
    def from_bytes(cls, data: bytes, offset: int = 0) -> 'CameraData':
        ct, nd, idx = struct.unpack_from("<HhI", data, offset)
        return cls(ct, nd, idx)


@dataclass
class CameraPosition:
    x: int
    y: int
    z: int
    
    def to_bytes(self) -> bytes:
        return struct.pack("<3h", self.x, self.y, self.z)
    
    @classmethod
    def from_bytes(cls, data: bytes, offset: int = 0) -> 'CameraPosition':
        x, y, z = struct.unpack_from("<3h", data, offset)
        return cls(x, y, z)


@dataclass
class WaterBox:
    x1: int
    y1: int
    z1: int
    x2: int
    y2: int
    pad: int
    
    def to_bytes(self) -> bytes:
        return WATER_BOX_STRUCT.pack(self.x1, self.y1, self.z1, self.x2, self.y2, self.pad)
    
    @classmethod
    def from_bytes(cls, data: bytes, offset: int = 0) -> 'WaterBox':
        x1, y1, z1, x2, y2, pad = WATER_BOX_STRUCT.unpack_from(data, offset)
        return cls(x1, y1, z1, x2, y2, pad)


@dataclass
class CollisionHeader:
    bounds_min: Tuple[int, int, int]
    bounds_max: Tuple[int, int, int]
    vertices: List[CollisionVertex]
    polygons: List[CollisionPolygon]
    surface_types: List[SurfaceType]
    camera_data: List[CameraData]
    camera_positions: List[CameraPosition]
    water_boxes: List[WaterBox]
    tail_bytes: bytes = field(default_factory=bytes)
    
    def vertex_count(self) -> int:
        return len(self.vertices)
    
    def polygon_count(self) -> int:
        return len(self.polygons)
    
    def surface_type_count(self) -> int:
        return len(self.surface_types)
    
    def to_bytes(self) -> bytes:
        out = bytearray()
        out += struct.pack("<3h", *self.bounds_min)
        out += struct.pack("<3h", *self.bounds_max)
        out += struct.pack("<I", len(self.vertices))
        for v in self.vertices:
            out += struct.pack("<3h", v.x, v.y, v.z)
        out += struct.pack("<I", len(self.polygons))
        for p in self.polygons:
            out += struct.pack("<4H3hh", 
                p.surface_type, p.a, p.b, p.c, p.nx, p.ny, p.nz, p.dist)
        out += struct.pack("<I", len(self.surface_types))
        for st in self.surface_types:
            out += st.to_bytes()
        out += struct.pack("<I", len(self.camera_data))
        for cd in self.camera_data:
            out += cd.to_bytes()
        out += struct.pack("<I", len(self.camera_positions))
        for cp in self.camera_positions:
            out += cp.to_bytes()
        out += struct.pack("<I", len(self.water_boxes))
        for wb in self.water_boxes:
            out += wb.to_bytes()
        out += self.tail_bytes
        return bytes(out)


def parse_collision_header(data: bytes) -> CollisionHeader:
    """
    Parse a CollisionHeader from binary data.
    
    This matches the exact format from col_inspect.py.
    """
    if len(data) < COL_HEADER_SIZE:
        raise ValueError(f"Data too short for collision header: {len(data)} < {COL_HEADER_SIZE}")
    
    p = COL_HEADER_SIZE
    
    def u(fmt: str):
        nonlocal p
        size = struct.calcsize("<" + fmt)
        if p + size > len(data):
            raise ValueError(
                f"Truncated collision header while reading {fmt} at 0x{p:X}: "
                f"need {size} bytes, have {len(data) - p}"
            )
        v = struct.unpack_from("<" + fmt, data, p)
        p += size
        return v

    def require_records(count: int, record_size: int, label: str):
        size = count * record_size
        if p + size > len(data):
            raise ValueError(
                f"Truncated collision header {label} at 0x{p:X}: "
                f"need {size} bytes, have {len(data) - p}"
            )
    
    bounds_min = u("3h")
    bounds_max = u("3h")
    
    n_verts = u("I")[0]
    vertices = [CollisionVertex(*u("3h")) for _ in range(n_verts)]
    
    n_polys = u("I")[0]
    polygons = []
    for _ in range(n_polys):
        t, a, b, c, nx, ny, nz, dist = u("4H3hh")
        polygons.append(CollisionPolygon(t, a, b, c, nx, ny, nz, dist))
    
    n_types = u("I")[0]
    require_records(n_types, 8, "surface types")
    surface_types = [SurfaceType.from_bytes(data, p + i * 8) for i in range(n_types)]
    p += n_types * 8
    
    n_cam = u("I")[0]
    require_records(n_cam, 8, "camera data")
    camera_data = [CameraData.from_bytes(data, p + i * 8) for i in range(n_cam)]
    p += n_cam * 8
    
    n_campos = u("I")[0]
    require_records(n_campos, 6, "camera positions")
    camera_positions = [CameraPosition.from_bytes(data, p + i * 6) for i in range(n_campos)]
    p += n_campos * 6
    
    n_water = u("I")[0]
    require_records(n_water, WATER_BOX_STRUCT.size, "water boxes")
    water_boxes = [
        WaterBox.from_bytes(data, p + i * WATER_BOX_STRUCT.size)
        for i in range(n_water)
    ]
    p += n_water * WATER_BOX_STRUCT.size
    
    tail = data[p:]
    
    return CollisionHeader(
        bounds_min=bounds_min,
        bounds_max=bounds_max,
        vertices=vertices,
        polygons=polygons,
        surface_types=surface_types,
        camera_data=camera_data,
        camera_positions=camera_positions,
        water_boxes=water_boxes,
        tail_bytes=tail
    )


def validate_collision(header: CollisionHeader) -> Dict[str, Any]:
    """
    Validate collision header by recomputing normals and distances.
    
    Returns dict with validation results.
    """
    results = {
        "vertices": len(header.vertices),
        "polygons": len(header.polygons),
        "surface_types": len(header.surface_types),
        "camera_entries": len(header.camera_data),
        "camera_positions": len(header.camera_positions),
        "water_boxes": len(header.water_boxes),
        "normal_agreement": 0,
        "distance_agreement": 0,
        "polygon_classes": {"floor": 0, "wall": 0, "ceiling": 0},
        "flag_bits": {},
        "warnings": []
    }
    
    checked = 0
    normal_agree = 0
    dist_agree = 0
    
    for poly in header.polygons:
        ia, ib, ic = poly.vertex_indices()
        if max(ia, ib, ic) >= len(header.vertices):
            results["warnings"].append(f"Polygon vertex index out of range: {ia}, {ib}, {ic}")
            continue
        
        A = header.vertices[ia].to_tuple()
        B = header.vertices[ib].to_tuple()
        C = header.vertices[ic].to_tuple()
        
        computed = compute_plane_normal(A, B, C)
        stored = poly.normal_float()
        
        dot = sum(computed[i] * stored[i] for i in range(3))
        if dot > 0.98:
            normal_agree += 1
        
        dist_calc = compute_plane_dist(stored, A)
        if abs(dist_calc - poly.dist_float()) < 2.5:
            dist_agree += 1
        
        kind = poly.kind()
        if kind == 0:
            results["polygon_classes"]["floor"] += 1
        elif kind == 1:
            results["polygon_classes"]["wall"] += 1
        else:
            results["polygon_classes"]["ceiling"] += 1
        
        flags = poly.flags()
        results["flag_bits"][flags] = results["flag_bits"].get(flags, 0) + 1
        
        checked += 1
    
    results["normal_agreement"] = normal_agree
    results["distance_agreement"] = dist_agree
    results["polygons_checked"] = checked
    
    return results


def build_collision_from_mesh(
    vertices: List[Tuple[float, float, float]],
    triangles: Sequence[Sequence[int]],
    surface_types: List[int],
    flags: List[int],
    original_header: Optional[CollisionHeader] = None,
    bounds_margin: int = 50
) -> CollisionHeader:
    """
    Build a new CollisionHeader from mesh data.
    
    Args:
        vertices: List of (x, y, z) in game units
        triangles: List of (a, b, c) vertex indices
        surface_types: Surface type index per triangle
        flags: Collision flags per triangle (9 bits packed as 3x3)
        original_header: Original header for surface type fallback
        bounds_margin: Margin to add to bounds
        
    Returns:
        New CollisionHeader
    """
    result = build_collision_from_mesh_with_stats(
        vertices, triangles, surface_types, flags, original_header, bounds_margin
    )
    return result[0]


def build_collision_from_mesh_with_stats(
    vertices: Sequence[Tuple[float, float, float]],
    triangles: Sequence[Sequence[int]],
    surface_types: Sequence[Optional[int]],
    flags: Sequence[int],
    original_header: Optional[CollisionHeader] = None,
    bounds_margin: int = 50
) -> Tuple[CollisionHeader, Dict[str, int]]:
    """Build a CollisionHeader and report faces skipped or assigned fallback types."""
    if len(triangles) != len(surface_types) or len(triangles) != len(flags):
        raise ValueError("triangles, surface_types, and flags must have equal lengths")
    if bounds_margin < 0:
        raise ValueError("bounds_margin must be non-negative")
    for tri in triangles:
        if any(index < 0 or index >= len(vertices) for index in tri):
            raise ValueError(f"Triangle vertex index out of range: {tuple(tri)}")

    stats = {
        "nontri": 0,
        "dropped_degenerate": 0,
        "out_of_range": 0,
        "used_fallback": 0,
        "bad_surface_type": 0,
    }

    quantized_points = []
    vert_map = {}
    new_vertices = []
    
    for v in vertices:
        if len(v) != 3 or not all(math.isfinite(c) for c in v):
            raise ValueError(f"Invalid collision vertex: {v}")
        qv = (int(round(v[0])), int(round(v[1])), int(round(v[2])))
        quantized_points.append(qv)
    
    new_polygons = []
    
    orig_info = []
    untouched = set()  # the game's own faces, which stay exactly as they are
    if original_header:
        for poly in original_header.polygons:
            ia, ib, ic = poly.vertex_indices()
            if max(ia, ib, ic) < len(original_header.vertices):
                A = original_header.vertices[ia].to_tuple()
                B = original_header.vertices[ib].to_tuple()
                C = original_header.vertices[ic].to_tuple()
                untouched.add(tuple(sorted((A, B, C))))
                cen = (
                    (A[0] + B[0] + C[0]) / 3.0,
                    (A[1] + B[1] + C[1]) / 3.0,
                    (A[2] + B[2] + C[2]) / 3.0
                )
                orig_info.append((cen, poly.kind(), poly.surface_type))
    
    def fallback_type(centroid: Tuple[float, float, float], kind: int) -> int:
        best = None
        for cen, k, t in orig_info:
            dd = (cen[0] - centroid[0])**2 + (cen[1] - centroid[1])**2 + (cen[2] - centroid[2])**2
            key = (0 if k == kind else 1, dd)
            if best is None or key < best[0]:
                best = (key, t)
        return best[1] if best else 0
    
    n_types = len(original_header.surface_types) if original_header else max(
        1,
        max((st for st in surface_types if st is not None and st >= 0), default=-1) + 1,
    )

    for tri, st, flag in zip(triangles, surface_types, flags):
        if len(tri) != 3:
            stats["nontri"] += 1
            continue
        a, b, c = tri
        if a == b or b == c or a == c:
            stats["dropped_degenerate"] += 1
            continue
        
        qva, qvb, qvc = (quantized_points[index] for index in (a, b, c))
        if any(abs(value) > 32767 for point in (qva, qvb, qvc) for value in point):
            stats["out_of_range"] += 1
            continue
        edge_a = tuple(qvb[i] - qva[i] for i in range(3))
        edge_b = tuple(qvc[i] - qva[i] for i in range(3))
        cross = (
            edge_a[1] * edge_b[2] - edge_a[2] * edge_b[1],
            edge_a[2] * edge_b[0] - edge_a[0] * edge_b[2],
            edge_a[0] * edge_b[1] - edge_a[1] * edge_b[0],
        )
        length = math.sqrt(sum(component * component for component in cross))
        if length < 1e-6:
            stats["dropped_degenerate"] += 1
            continue
        normal = tuple(component / length for component in cross)
        
        kind = 0 if normal[1] > FLOOR_THRESHOLD else (2 if normal[1] < CEILING_THRESHOLD else 1)
        raw_dist = compute_plane_dist(normal, qva)
        if kind == 1 and tuple(sorted((qva, qvb, qvc))) not in untouched:
            normal, raw_dist = upright_wall((qva, qvb, qvc), normal) or (normal, raw_dist)
        nx, ny, nz = quantize_normal(*normal)
        if abs(raw_dist) > 32767:
            stats["out_of_range"] += 1
            continue
        dist = quantize_dist(raw_dist)

        if st is None or not (0 <= st < n_types):
            if st is not None:
                stats["bad_surface_type"] += 1
            centroid = (
                (qva[0] + qvb[0] + qvc[0]) / 3.0,
                (qva[1] + qvb[1] + qvc[1]) / 3.0,
                (qva[2] + qvb[2] + qvc[2]) / 3.0,
            )
            st = fallback_type(centroid, kind)
            stats["used_fallback"] += 1
        
        f0 = flag & 7
        f1 = (flag >> 3) & 7
        f2 = (flag >> 6) & 7
        
        indices = []
        for point in (qva, qvb, qvc):
            if point not in vert_map:
                if len(new_vertices) >= MAX_VERTICES:
                    raise RuntimeError(f"Too many collision vertices (max {MAX_VERTICES})")
                vert_map[point] = len(new_vertices)
                new_vertices.append(CollisionVertex(*point))
            indices.append(vert_map[point])

        ia = indices[0] | (f0 << 13)
        ib = indices[1] | (f1 << 13)
        ic = indices[2] | (f2 << 13)
        
        new_polygons.append(CollisionPolygon(st, ia, ib, ic, nx, ny, nz, dist))
    
    if not new_polygons:
        raise RuntimeError("No valid triangles in collision mesh")
    
    if len(new_polygons) > MAX_POLYGONS:
        raise RuntimeError(f"Too many collision polygons (max {MAX_POLYGONS})")
    
    all_coords = [vertex.to_tuple() for vertex in new_vertices]
    
    if original_header:
        omin = original_header.bounds_min
        omax = original_header.bounds_max
        bmin = (
            max(-32768, min(omin[0], min(v[0] for v in all_coords) - bounds_margin)),
            max(-32768, min(omin[1], min(v[1] for v in all_coords) - bounds_margin)),
            max(-32768, min(omin[2], min(v[2] for v in all_coords) - bounds_margin)),
        )
        bmax = (
            min(32767, max(omax[0], max(v[0] for v in all_coords) + bounds_margin)),
            min(32767, max(omax[1], max(v[1] for v in all_coords) + bounds_margin)),
            min(32767, max(omax[2], max(v[2] for v in all_coords) + bounds_margin)),
        )
    else:
        bmin = (
            max(-32768, min(vertex[0] for vertex in all_coords) - bounds_margin),
            max(-32768, min(vertex[1] for vertex in all_coords) - bounds_margin),
            max(-32768, min(vertex[2] for vertex in all_coords) - bounds_margin),
        )
        bmax = (
            min(32767, max(vertex[0] for vertex in all_coords) + bounds_margin),
            min(32767, max(vertex[1] for vertex in all_coords) + bounds_margin),
            min(32767, max(vertex[2] for vertex in all_coords) + bounds_margin),
        )
    
    surface_types_list = original_header.surface_types if original_header else [SurfaceType(0, 0)] * n_types
    camera_data = original_header.camera_data if original_header else []
    camera_positions = original_header.camera_positions if original_header else []
    water_boxes = original_header.water_boxes if original_header else []
    tail = original_header.tail_bytes if original_header else b''
    
    header = CollisionHeader(
        bounds_min=bmin,
        bounds_max=bmax,
        vertices=new_vertices,
        polygons=new_polygons,
        surface_types=surface_types_list,
        camera_data=camera_data,
        camera_positions=camera_positions,
        water_boxes=water_boxes,
        tail_bytes=tail
    )
    return header, stats


def write_collision_mod(
    input_o2r_path: str,
    output_o2r_path: str,
    scene_name: str,
    collision_header: CollisionHeader
):
    """
    Write a collision mod .o2r archive.
    
    Args:
        input_o2r_path: Path to base mm.o2r
        output_o2r_path: Path for output mod .o2r
        scene_name: Scene name (e.g., "Z2_CLOCKTOWER")
        collision_header: New CollisionHeader to write
    """
    import zipfile
    
    with zipfile.ZipFile(input_o2r_path, 'r') as zin:
        col_name = None
        for name in zin.namelist():
            if name.startswith(f"scenes/nonmq/{scene_name}/") and "CollisionHeader" in name:
                col_name = name
                break
        
        if not col_name:
            raise ValueError(f"CollisionHeader not found for scene {scene_name}")
        
        original_data = zin.read(col_name)
    
    new_data = bytearray(original_data[:COL_HEADER_SIZE])
    new_data += collision_header.to_bytes()
    
    with zipfile.ZipFile(output_o2r_path, 'w', zipfile.ZIP_STORED) as zout:
        zout.writestr(col_name, bytes(new_data))


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) > 1:
        with open(sys.argv[1], 'rb') as f:
            data = f.read()
        
        header = parse_collision_header(data)
        print(f"Parsed collision header:")
        print(f"  Bounds: {header.bounds_min} -> {header.bounds_max}")
        print(f"  Vertices: {len(header.vertices)}")
        print(f"  Polygons: {len(header.polygons)}")
        print(f"  Surface types: {len(header.surface_types)}")
        print(f"  Camera entries: {len(header.camera_data)}")
        print(f"  Camera positions: {len(header.camera_positions)}")
        print(f"  Water boxes: {len(header.water_boxes)}")
        print(f"  Tail bytes: {len(header.tail_bytes)}")
        
        results = validate_collision(header)
        print(f"\nValidation:")
        print(f"  Normal agreement: {results['normal_agreement']}/{results['polygons_checked']}")
        print(f"  Distance agreement: {results['distance_agreement']}/{results['polygons_checked']}")
        print(f"  Polygon classes: {results['polygon_classes']}")
        print(f"  Flag bits: {results['flag_bits']}")
        if results['warnings']:
            print(f"  Warnings: {results['warnings']}")