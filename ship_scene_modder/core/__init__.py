"""
Core modules for ship_scene_modder.

Pure-Python libraries with no bpy dependencies:
- crc64: CRC64 hashing matching StrHash64.cpp
- o2r: High-level .o2r archive reader/writer
- tex_codec: N64/OTR texture decoders (RGBA, CI4/8, I, IA)
- col_codec: CollisionHeader parser/packer and mesh write-back
- f3d_parser: Fast3D scene parsing with triangle provenance
- skeleton_parser: Binary Standard/LOD skeleton and limb resources
- tpose_retarget: Pure-Python idle-pose analysis and T-pose retargeting
- f3d_writer: Fast3D patch/rebuild write-back
"""

from .crc64 import crc64, crc64_update, crc64_final, CRC64_TABLE, INITIAL_CRC64
from .o2r import O2RArchive, O2REntry, open_o2r, ASSET_TYPE_VTX, ASSET_TYPE_TEX, OTR_HEADER_SIZE
from .tex_codec import (
    decode_texture,
    decode_palette,
    decode_rgba32,
    decode_rgba16,
    decode_ci4,
    decode_ci8,
    decode_i4,
    decode_i8,
    decode_ia4,
    decode_ia8,
    decode_ia16,
    has_meaningful_alpha,
    has_soft_alpha,
    encode_replacement_texture,
    encode_new_texture,
    parse_texture_resource,
    replacement_scales,
    texture_resource_header,
    encode_rgba32_resource,
    write_png_rgba,
    TextureDecoder,
    TEXTURE_FORMAT_NAMES,
    BITS_PER_PIXEL,
)
from .col_codec import (
    CollisionHeader,
    CollisionVertex,
    CollisionPolygon,
    SurfaceType,
    CameraData,
    CameraPosition,
    WaterBox,
    parse_collision_header,
    validate_collision,
    build_collision_from_mesh,
    build_collision_from_mesh_with_stats,
    write_collision_mod,
    quantize_normal,
    quantize_dist,
    compute_plane_normal,
    compute_plane_dist,
    FLOOR_THRESHOLD,
    CEILING_THRESHOLD,
    MAX_VERTICES,
    MAX_POLYGONS,
)
from .f3d_parser import parse_scene
from .skeleton_parser import (
    Skeleton,
    SkeletonAnimationFrame,
    SkeletonLimb,
    parse_object_skeleton,
    parse_player_animation_frame,
    parse_skeleton_rest_pose,
)
from .f3d_writer import (
    MeshVertex,
    MeshPolygon,
    MeshInput,
    WriteBackResult,
    write_back_scene,
)

__all__ = [
    # crc64
    "crc64",
    "crc64_update", 
    "crc64_final",
    "CRC64_TABLE",
    "INITIAL_CRC64",
    # o2r
    "O2RArchive",
    "O2REntry",
    "open_o2r",
    "ASSET_TYPE_VTX",
    "ASSET_TYPE_TEX",
    "OTR_HEADER_SIZE",
    # tex_codec
    "decode_texture",
    "decode_palette",
    "decode_rgba32",
    "decode_rgba16",
    "decode_ci4",
    "decode_ci8",
    "decode_i4",
    "decode_i8",
    "decode_ia4",
    "decode_ia8",
    "decode_ia16",
    "has_meaningful_alpha",
    "has_soft_alpha",
    "encode_replacement_texture",
    "encode_new_texture",
    "parse_texture_resource",
    "replacement_scales",
    "texture_resource_header",
    "encode_rgba32_resource",
    "write_png_rgba",
    "TextureDecoder",
    "TEXTURE_FORMAT_NAMES",
    "BITS_PER_PIXEL",
    # col_codec
    "CollisionHeader",
    "CollisionVertex",
    "CollisionPolygon",
    "SurfaceType",
    "CameraData",
    "CameraPosition",
    "WaterBox",
    "parse_collision_header",
    "validate_collision",
    "build_collision_from_mesh",
    "build_collision_from_mesh_with_stats",
    "write_collision_mod",
    "quantize_normal",
    "quantize_dist",
    "compute_plane_normal",
    "compute_plane_dist",
    "FLOOR_THRESHOLD",
    "CEILING_THRESHOLD",
    "MAX_VERTICES",
    "MAX_POLYGONS",
    # f3d parser
    "parse_scene",
    "Skeleton",
    "SkeletonAnimationFrame",
    "SkeletonLimb",
    "parse_object_skeleton",
    "parse_player_animation_frame",
    "parse_skeleton_rest_pose",
    # f3d writer
    "MeshVertex",
    "MeshPolygon",
    "MeshInput",
    "WriteBackResult",
    "write_back_scene",
]