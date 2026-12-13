# Developer handoff

Technical notes for anyone continuing work on this repository: how the pieces fit, what the game data looks like,
what has been verified, and what is left. For using the extension, see the [README](../README.md).

## Repository layout

| Path | Contents |
|---|---|
| `ship_scene_modder/` | The Blender extension (Blender 4.2+ extension format, `blender_manifest.toml`). |
| `ship_scene_modder/core/` | Pure Python, no `bpy`. Archive access, parsers, writers, codecs. Unit-testable outside Blender. |
| `ship_scene_modder/operators/` | Blender operators: scan, import, export (scene, collision, character), expression preview, texture painting. |
| `ship_scene_modder/ui/` | The 3D Viewport N-panel ("2Ship Artist Hub" tab). |
| `ship_scene_modder/paths.py` | Where the game archive, mods folder, project folder and output live (extension preferences + the saved .blend's folder). |
| `ship_scene_modder/tests/` | `test_reference_pipeline.py`, built on small synthetic archives (no game data). |
| `engine/normal-maps/` | The normal-maps-only engine patches from v0.1.1 (the full engine is the `caspers-artist-hub` branch of `proxicasper/2ship2harkinian`) (`libultraship.patch`, `2ship2harkinian.patch`, against 2S2H `99a989d7`) and how to build them. |
| `engine/patchers/` | `swap_shader.py` puts a changed `default.shader.glsl` into a copy of `2ship.o2r` for testing. |
| `scripts/` | The original standalone scripts the extension replaced (CLI exporters, Blender text-editor scripts, diagnostics). Kept for reference. They read `SHIP_GAME_DIR` (2S2H folder with `mm.o2r` and `mods/`, default `~/2s2h`) and `SHIP_WORK_DIR` (JSON/PNG cache, default `~/2s2h_work`). |
| `tests/legacy/` | The original synthetic test harnesses and a standalone C++ test for the tangent-space lighting helper. |

Run the extension tests from the repository root:

```sh
python3 -m unittest ship_scene_modder.tests.test_reference_pipeline
```

## Game data primer

### Archives and resources

- `.o2r` files are ZIP archives. A mod archive overrides base resources with the same path. 2S2H loads every `.o2r`
  under `mods/`, **including subfolders** (`ModMenu.cpp`, `recursive_directory_iterator`); load order is managed in
  *Settings → Mod Menu*.
- New paths in a mod resolve too: archives are indexed by the CRC64 of each file path (`Archive::IndexFile`).
- Every resource starts with a 0x40-byte header: byte 0 endianness, **byte 1 IsCustom**, bytes 4-7 a type tag
  (`TLDO` display list, `RRAO` array/vertices, `XETO` texture, `LKSO` skeleton, `BLSO` limb, `MNAO` animation,
  `LOCO` collision).
- Display lists: header, an 8-byte ucode word at 0x40, commands from 0x48. There is no command count. Most commands
  are 8 bytes; `0x20 0x31 0x32 0x33 0x35 0x36 0x42` are 16 bytes and carry a CRC64 path hash in the last 8 bytes.
- Vertex arrays: `(0x19, count)` at 0x40, then 16-byte records `<hhhHhhBBBB>` (x, y, z, flag, s, t, r, g, b, a).
  For lit surfaces `r, g, b` are a signed normal; for unlit (pre-lit) surfaces they are a colour.
- Textures: `(type, width, height, size)` at 0x40, pixels at 0x50. Types 1 RGBA32, 2 RGBA16, 3 CI4, 4 CI8, 5 I4,
  6 I8, 7 IA4, 8 IA8, 9 IA16. Version 1 texture resources add flags and horizontal/vertical scale factors
  (`TEX_FLAG_LOAD_AS_RAW`), which is how high-resolution replacements work.
- Name conventions are unreliable (`gLinkHumanEarTex` has no `Tex_`), so the catalog and parser classify resources by
  their type tag and fall back to names only for untagged synthetic archives.

### Display-list commands that matter

| Opcode | Meaning |
|---|---|
| `0x32` | Load vertices by hash: count `(w0 >> 12) & 0xFF`, first slot `((w0 >> 1) & 0x7F) - count`, byte offset `w1`. |
| `0x05` / `0x06` / `0x07` | One triangle / two triangles / quad; vertex slots stored ×2. |
| `0x20` | Set texture or palette by hash. |
| `0xFD` | Set texture by **segment address**: runtime-swapped textures such as eyes (segment 8) and mouths (segment 9). |
| `0xDA` | Load a matrix. `0D000000 + slot * 0x40 + 1` is a limb matrix of a flexible skeleton. |
| `0x36` / `0xD8` | Push a matrix by hash / pop it (used to place sheathed swords and back shields). |
| `0x31` / `0x35` | Call / branch to another list by hash. `0xDE` calls a segment list (for example the cull list in segment 0x0C). |
| `0x33` | Marker; lists begin with one carrying their own path hash. |
| `0x3D` | `G_DL_INDEX`, a runtime segment call. |
| `0xD9`, `0xB6`, `0xB7` | Geometry mode; bit `0x20000` = lighting, `0x40000` = texture generation. |
| `0xD7`, `0xF5`, `0xF2` | Texture scale, tile settings (wrap/mirror/clamp, mask, shift) and tile bounds. |

### Coordinates

Game space is +Y up, +Z forward, +X the character's left. Blender space is
`(x, y, z)_blender = (x, -z, y)_game * 0.01`, a proper rotation that keeps winding.

### UVs

The renderer (libultraship `Interpreter`) computes texture coordinates as: stored `s, t` × `G_TEXTURE` scale, ÷ 32,
the tile shift, minus the tile origin, ÷ the wrap period, then per-axis clamp/mirror/wrap (wrap with mask 0 acts as
clamp). Texture-generated surfaces ignore stored coordinates. `core/uv_mapping.py` keeps the linear part in Blender's
UV layer (exactly invertible) and the importer rebuilds the non-linear addressing in material nodes. Every textured
vertex use in the base archive (766,263) round-trips through 32-bit UVs exactly.

### Skeletons and animation

- Flexible skeletons draw limbs depth-first. Each limb that has a mesh gets the next matrix slot in segment 0x0D, and
  its own matrix is loaded before its list runs. Lists load other limbs' matrices to join parts; every slot is
  valid, because the whole frame's command list (with all matrices) is built before the GPU runs it.
- Animations store one rotation per limb plus the root translation (`z_skelanime.c`); limb lengths come from the
  skeleton's joint positions. Changing joints therefore changes how every animation looks, and root height comes
  from the animation.
- All five player forms use the same 21-limb layout (`PLAYER_LIMB_*`), because the player animations are shared.
- 2S2H treats a player skeleton with the IsCustom header byte set as a custom model (`Player_IsCustomLinkModel`):
  always the high-detail LOD, no waist swap. Hands, sheath and shields are still chosen from tables of display-list
  paths (`z_player_lib.c`), so rewriting those paths changes them.
- Eyes and mouths: the head list draws segment 8/9; the player code points those segments at one of 8 eye / 4 mouth
  textures each frame. All expressions share the face UVs, size and format.

### Collision

`CollisionHeader` (`LOCO`): bounds, vertices, 16-byte polygons `(type, vA, vB, vC, nx, ny, nz, dist)` with three flag
bits in the top of each vertex index (max 8,191 vertices), then surface types, camera data and water boxes.
`normal = normalize((B - A) × (C - A)) * 32767`, `dist = -(n · A)`.

## Pipeline

### Paths and projects (`paths.py`, `operators/op_project.py`)

The game archive and mods folder are add-on preferences (`AddonPreferences`, shared by all .blend files); the scene
property `base_o2r` is a hidden per-file fallback used when the module is registered without preferences (tests,
scripts). A project is the saved .blend's folder with `textures/`, `images/` and `output/`; the default export is
`output/<blend name>.o2r`, optionally copied into the mods folder. Export refuses to write `mm.o2r`/`2ship.o2r`.

### Scan (`core/asset_catalog.py`, `operators/op_scan_o2r.py`)

Reads each resource's header tag (about 1.5 s for the full archive). Produces records of kind `scene`, `room`,
`character` (one per skeleton; curve skeletons are marked unsupported), `object` (static parts; objects
with any skeleton are listed only as characters, because a static import piles their limbs at the origin) and
`mesh` (single uncalled display lists). Room numbers are decimal (`_room_NN`); a hex pattern used to split
`room_00DL_...` into a fake `room_00D`.

Scenes, rooms, static objects and meshes export through the same scene writer: the export re-parses exactly what was
imported (folder and root lists). Static parses pass `merge_identical_roots=True`, so byte-identical root copies
(alternate room setups) are walked once and the writer copies the edited list to each `twin_lists` entry. For a
partial parse (room or mesh) new triangles only go into lists that draw parsed faces, and a list that already draws
a triangle's original vertices wins over a nearer one (objects such as West Clock Town keep separate day and night
vertex copies at the same positions).

### Parse (`core/f3d_parser.py`)

Walks root display lists, following calls, and returns vertices, faces, materials (texture, palette, palette bank,
lighting, runtime segment), per-face UV modes, per-face source `(list, byte offset)` and per-corner matrix references.
Runtime segment textures get a default from the same object (eyes: "Open", mouth: "Closed") and a list of all
candidates (`segment_textures`).

### Import (`operators/op_import_scene.py`)

- Scenes: one visual collection plus `<SCENE>_Collision` (materials `col_type_NN`, face attribute `col_flags`).
- Characters: an armature in a generated T-pose (`core/tpose_retarget.py`, from frame 0 of the object's idle
  animation, player or normal format; limbs without a recognised role keep that idle rotation). Facing comes from the
  named Left/Right upper arms and thighs, then the toes; with neither, the game's own +Z forward. One object per limb
  deformed by vertex groups, a hidden `…_Attachments` collection (parts not referenced by limbs, placed by name, then
  by their matrix loads, then on the root; `core/character_parts.py`) and a hidden `…_FarLOD` collection.
  Human Link also gets the 24 worn masks (`PLAYER_MASKS`, the order of `D_801C0B20` in `z_player_lib.c`) on the head
  limb in a hidden `…_Masks` collection (source `mask`, which uses the head's matrix context on export). The parser's
  `follow_folders` loads vertex arrays and walks calls inside other folders: `objects/gameplay_keep/` always (the
  Kokiri and Razor Swords), plus each mask's own folder. Items the game places in code (`HELD_ITEMS`: Deku Stick,
  bottle, bowstring, hookshot tip/chain, first-person hands, bombs, Bombchu) go in a hidden `…_Items` collection;
  `placement_matrix` rebuilds the game's Translate · RotateZYX · Scale, the Blender-space result is stored as
  `ship_part_placement`, folded into the bone's pose on import and inverted on export (source `held`).
- Stored for export: pose matrices, bone names and matrix-slot order on the armature; per face `ship_src_dl` and
  `ship_src_offset`; per vertex `orig_index` and `ship_explicit_matrix`; per material the texture, palette, lighting,
  segment, UV mode (JSON), size and expression candidates. Vertex colours are written through `color_srgb` so bytes
  survive exactly (the linear channel changes 73 of 256 values).

### Scene export (`core/f3d_writer.py`)

Patch mode edits vertices in place, neutralises deleted triangles and injects new ones into the nearest display list
with the same material (copying a texture-switch block when needed). An original triangle whose material changed to
another of the scene's materials is treated as deleted and redrawn. Rebuild mode treats the Blender collection as
the whole scene. Both refuse writes that would leave holes.

New image materials (`new_materials=`, built by `_new_scene_materials` in `operators/op_export_scene.py` from
materials without `ship_texture_path` that have a Base Color image) work like the character version below, with the
texture at `scenes/nonmq/<scene>/shipTex_<crc64(image name)>`. Their triangles go to the nearest display list that
ends plainly and loads its own textures (lists that also set their own combiner first). Each such list gets one
appended section: our combiner and `G_TEXTURE` (only if the list sets them), per image an RGBA16 load and its
triangles, then `_texture_restore`: the list's last load group for each render tile, in their original order, plus
its last `0xFC` and `0xD7`. Original vertices are copied with their own colour bytes; new vertices take the nearest
original colour when the list ends pre-lit (`uses_vertex_colors` of its last face) and the face normal when it is lit.

### Character export (`operators/op_export_character.py`, `core/character_writer.py`)

1. Skeleton lock: bone count, names, order and joint positions must match the import.
2. Each vertex follows its strongest vertex group (bones without a matrix slot fall back to the part's own bone) and
   is un-posed through that bone's stored pose matrix into game units.
3. Normals are recomputed only for moved lit vertices; UVs go through `uv_to_raw`.
4. A display list is rewritten only if its triangles differ from the original. The writer copies every non-geometry
   command and regenerates each geometry run ("section") from the triangles with the same material, in batches of up
   to 32 vertices, loading limb matrices as needed. Vertices go to a new `shipVtx_<hash>` resource.
5. The skeleton is written with IsCustom set.

### Texture painting (`operators/op_paint.py`, `core/tex_codec.py`)

The asset's textures are the images of its materials plus every expression candidate (decoded on demand, kept with a
fake user). Images are tagged with texture path, palette path and palette index. *Export Textures for Painting*
writes PNGs to `textures/<visual collection without _Visual>/` (palette suffix only when one texture appears with
several palettes; existing files are kept) and remaps each image to its file. On mod export, an image whose size or
pixels differ from the decoded original becomes a version-1 texture resource at the original path: type RGBA32,
`TEX_FLAG_LOAD_AS_RAW`, `HByteScale = new_width * 4 / (original_width * original_bytes_per_pixel)`,
`VPixelScale = new_height / original_height`. The engine's raw import path then uploads it directly (palettes and
format are ignored), and `LoadBlock` byte counts are scaled by the same factors. Two different paints of one texture
(two palettes) are refused.

### Normal maps (`operators/op_paint.py`, `operators/op_export_scene.py`)

*Add Normal Map* writes a flat `<texture>_nrm.png` (diffuse size) into the asset's textures folder if missing, loads
it as Non-Color, tags it `ship_normal_for`, and connects Image Texture → Normal Map → Principled Normal (reusing
existing nodes). Export packs every image on a Principled Normal input as an RGBA32 version-0 texture at
`<diffuse path>_nrm`, which the patched engine loads for lit default-shader draws. Pre-lit
(`ship_uses_vertex_colors`) materials and runtime-segment (expression) materials get a warning: the engine ignores
the first and only pairs the second with the default expression.

### Material maps (`core/material_map.py`, `operators/op_material_map.py`)

`<diffuse path>_orm`, an RGBA32 version-0 texture: red occlusion, green roughness, blue metal, alpha 255 minus glow.
(255, 255, 0, 255) changes nothing, and the engine uses it for textures without a map. `packed_material_map` reads the
Principled BSDF: Metallic, Roughness and Emission Strength (times Emission Color, unless that is the texture itself),
each a slider or an image, optionally through Separate Color, Invert, RGB to BW or Math (add, subtract, multiply);
any other node is refused by name. Occlusion has no socket: it is an image node named or labelled `Occlusion`.
Channels of different sizes are scaled to the largest; a map without images is 1x1, and one that changes nothing is
not written.

A material counts once *Add Material Map* set `ship_material_map` on it, an image feeds one of the channels, or a
slider left Blender's start values (roughness 0.5, metal 0, no glow). Images the hub makes for a texture (normal maps
and these channels) carry `ship_normal_for`, which keeps the texture pickers from mistaking them for the texture.

The engine side is in the Artist Hub fork: `Interpreter::ImportTextureMap` loads the maps, and `materialColor` in the
default shaders lights them.

### Node materials (`core/node_shader.py`, `operators/op_nodes.py`)

The **Materials** export option (on by default) handles every material a face uses. `needs_program` picks one of three
outcomes: untouched materials write nothing; changes that fit `_nrm`/`_orm` write those; anything else becomes a
`<texture path>_nodes` program. `_game_axis` recognises the importer's own UV nodes, so imports count as untouched.

`NodeShader` walks the tree from the Material Output and emits straight-line statements in the language the engine's
GLSL, HLSL and Metal shaders share. Surfaces are `Closure`s (colour, normal, roughness, metal, lit share, glow,
clearness), which is how Mix Shader, Add Shader and Shader to RGB work. Nodes it can't show raise `NodeShaderError`
naming the node; the export reports it and that material keeps its texture. Node images are written as
`shipNode_<crc64(image name)>` (RGBA32). Heights for Bump read `nodeTextureSoft`, the texture without pixel edges.

The file is text: `SHIPNODES 1`, up to 8 `image <path> repeat|clamp|mirror` lines, `---`, then the program. In the
engine, `NodeMaterials.cpp` reads them all at start and refuses anything but plain statements (no loops, comments or
preprocessor), and the program is pasted into the default shader (`@{node_code}`), which documents what it can read
and set. A program that doesn't compile is logged and switched off, and the material is drawn without it. Node
materials need three more vertex attributes, so a draw that already uses many stays plain (`CCFeaturesUseNodes`).

### New materials on characters (`core/character_writer.py`, `operators/op_export_character.py`)

A material without `ship_uv_mode` is new. Its Base Color image becomes `objects/<object>/shipTex_<crc64(material
name)>` (a plain colour becomes a 32x32 image): a version-1 raw RGBA32 texture whose "original" is an RGBA16 virtual texture of a power-of-two size with
the image's aspect and at most 1024 texels (`virtual_texture_size`). UVs use `new_material_mode` (repeat, masks =
log2 of the virtual size). The material key is `(path, None, 0, uses_vertex_colors, None, ("ship_new",))`, where
lighting follows the list's last original face. `rebuild_display_list` draws new-material triangles just before
`0xDF`: our combiner (`TEXEL0 * SHADE`, alpha `TEXEL0`; only when the list sets its own combiner), `G_TEXTURE` on
(only when the list sets it), an RGBA16 `LOADBLOCK` into tile 0, the geometry, then the list's last texture-load group
(the `0x20`/`0xFD` ... `0xF2` run containing `0xF3`/`0xF4`), last `0xFC` and last `0xD7` again, so lists drawn later
see the same state. Lists that never load a texture are refused, because their texture state is inherited and could
not be restored. The `RebuildResult.kept_combiner` flag reports lists where the inherited combiner is kept.

### Animations (`core/skeleton_parser.py`, `core/animation_pose.py`, `core/animation_writer.py`, `operators/op_animation.py`)

`list_animations` finds animations that fit a skeleton: the object's own normal (type 0) animations whose index
table has `limbs + 1` entries, plus every `objects/gameplay_keep/gPlayerAnim_*` player animation (type 1) for
`object_link_*`. `parse_animation` decodes all frames of either kind (normal: `values[i]` if `i < limit`, else
`values[i + frame]`). `frame_pose` runs the frame through the same forward kinematics as the T-pose
(`tpose_retarget.pose`, Euler order stored on the armature as `ship_tpose_euler_order`). For each bone the move
`D = animated @ tpose^-1` (both in Blender armature space) becomes `matrix_basis = local^-1 @ D_parent^-1 @ D @ local`,
keyed as location + quaternion on a new action at 20 fps. A constant lift matches the idle pose's lowest joint to the
T-pose's (stored on the action as `ship_ground_lift`). The preview poses with the joints as edited in Blender
(`edited_skeleton`). Only the pose changes; mesh export reads undeformed mesh data and rest bones.

Export inverts this. Each action stores its target (`ship_animation_path`, one action per target). For every frame
of the action's range, `animated = pose_bone.matrix @ bone.matrix_local^-1 @ tpose`, converted to game space; local
rotations `R_parent^T @ R` become Euler angles in the game's order (`Matrix_TranslateRotateZYX` = `T Rz Ry Rx`,
our `"XYZ"`). `animation_writer.matrix_euler` picks between the two Euler solutions (and splits gimbal-locked X/Z)
using the original animation's frame at the same point, so untouched limbs come back with their exact values;
unchanged actions write nothing. Player animations keep their `MNAO` header and `MAPO` data path and the per-frame
face value; normal animations store constant channels once below the static limit and one run per animated channel.
Non-root bone translation and scale can't be stored and are reported.

Helper bones (`core/bone_helpers.py`): any armature bone not in `ship_bone_names`. Game bones must all exist and keep
their nearest game ancestor; helpers may sit anywhere, including between game bones or above the root. Vertex groups
of a helper count toward the nearest game bone above it (root if none), weights summed per game bone. Animation
loading and sampling use the nearest game ancestor as each bone's parent; sampling reads evaluated `pose_bone.matrix`,
so constraints driven by helpers are baked in.

New moving bones (`operators/op_moving_bones.py`, engine `mm/2s2h/ExtraBones/` on the fork's `caspers-artist-hub`
branch): growing the real skeleton would overflow fixed joint buffers on stock 2S2H (`PLAYER_LIMB_BUF_SIZE`), so new
bones live in companion Blob resources. `<skeleton>_extra` ("XBN1": count; per bone s16 parent (>= 0 game limb,
< 0 new bone -(p+1), parents first), s16 position[3], s16 rest rotation[3], u32-prefixed display-list path) and
`<animation>_extra` ("XBA1": u16 bones, u16 frames, s16 rotation[frame][bone][3]). The rest rotation is the
artist's saved resting pose (`Bone["ship_resting_pose"]`, a pose quaternion; `MovingBones.resting`), held in
animations without data.

Engine: every `SkelAnime_Init*` records its skeleton path (`ExtraBones_RegisterSkelAnime`; 2S2H's own registry only
holds Player). New-bone rotations are kept per frame-table pointer and follow the game's own pose operations:
`SkelAnime_GetFrameData` and `AnimTaskQueue_AddLoadPlayerFrame` (load the animation's `_extra` frame, or rest),
`SkelAnime_InterpFrameTable` (blend; a side without data counts as rest), `SkelAnime_CopyFrameTable`,
`CopyFrameTableTrue/False` and the player `AnimTask_Copy`/`CopyUsingMap(Inverted)` (each new bone follows its game
ancestor's map entry). Every SkelAnime draw (Lod, FlexLod, Opa, FlexOpa, TransformFlexOpa, Draw, DrawFlex) calls
`ExtraBones_Begin` with the table being drawn and draws new bones after their parent limb. Flexible skeletons get
`dListCount + new bones` matrix slots; rigid skeletons get a table the engine fills (one slot per limb, by limb
number, then the new bones) with segment 0x0D pointed at it, so the exporter uses slot = limb number there.
Exporter: bones with `Bone.ship_moves`; a new bone's frame takes its parent's orientation (rest rotation 0, keeping
animated angles away from gimbal lock); new (non-imported) objects become one display list per owning new bone,
rebuilt from a template part list with every vertex on an explicit 0x0D slot.

Blended vertices: each vertex keeps its two strongest bones (`core/bone_helpers.two_strongest`; the second needs a
matrix slot and at least a 2% share). The vertex record is written in the first bone's rest space as before; the
second bone goes in `<skeleton>_blend` ("XBL1": u32 resource count; per vertex resource a u32-prefixed path, u32
entry count, then `<HHBx3h>` entries: vertex index, second bone's 0x0D slot, weight /255, pad, position in that
bone's rest space). The engine (`ExtraBones` `LoadBlends`, on skeleton registration) keeps each listed vertex
resource loaded and registers its address with libultraship (`Fast::RegisterVertexBlends`). `GfxSpVertex` looks up
the array holding the loaded vertices and, for blended ones, lerps the clip-space position toward the second bone's
placement (matrix read from segment 0x0D through `ReadMatrix`, so frame interpolation applies). Lighting and normals
stay with the first bone. Display lists run after the whole frame is built, so every limb matrix is ready.

### Skin characters (`core/skin.py`, `operators/op_export_skin.py`)

Epona (`object_horse_link_child/gEponaSkel`, skeleton type 0, limb type 3) is the only skin character. A skin limb's
segment type 11 draws a plain list with the limb's matrix; type 4 is an animated mesh: a buffer of `totalVtxCount`
vertices the game fills every frame (loaded by the list with G_VTX `0x01` from segment 8), described by
modifications. Each modification is one position shared by several buffer records (index, s, t, normal, alpha):
`sum(weight / 100 * limbMatrix @ offset)` over its transforms (limb, offset, weight %; a single transform counts
fully); normals turn with the limb of `transforms[main]`. Limb matrices are built like SkelAnime's (ZYX + joint
position). Import (`parse_skin_limb`, `f3d_parser` `segment_vertices`) places each vertex at the weighted mix of the
posed bones and gives it real multi-bone vertex groups. Export (`SkinPartExport`) writes one modification per Blender
vertex (whole-percent weights, offsets in each bone's rest space), keeps unmoved and unreweighted vertices' original
data (an untouched Epona writes nothing), rebuilds the list with segment-8 loads (`rebuild_display_list(...,
vertex_segment=8)`) and rewrites the limb resource (`skin_limb_resource`). New moving bones are refused on skin
skeletons (the skin draw path isn't hooked).

Engine (smooth skin): stock 2S2H interpolates limb matrices at high frame rates, but skin vertices are computed on
the CPU once per game frame, so the body steps at 20 Hz. The Artist Hub engine registers each skin buffer's weights
with libultraship (`ExtraBones_RegisterSkin` → `Fast::RegisterSkinVertices`), writes each limb's model matrix as an
interpolated `Mtx` table at segment 0x0D, and flags the buffer's vertices (`flag = 0x5348`). `GfxSpVertex` places a
flagged vertex at `sum(w * pos * M_limb * P) + (1 - sum(w)) * origin`, matching the game's formula (three of Epona's
positions sum to 99 or 101 %).

### Collision export (`core/col_codec.py`)

Recomputes normals, distances and bounds, deduplicates vertices, keeps flags and the surface/camera/water tail
byte-for-byte, and gives untyped faces the type of the nearest original face of the same kind.

## Verification status

| Area | Status |
|---|---|
| Unit tests | 50 passing. |
| New moving bones | In the game: Human Link's tail (resting pose, smooth idle/walk/run blends), Bomber kid and Business Scrub tails (flexible skeletons), Mad Scrub snout horn (rigid skeleton). Blender: new-bone poses rebuilt from the exported values match within 0.009 BU. |
| Epona | In the game: bigger head exported (body skin mesh), smooth at high frame rates with the Artist Hub engine. Untouched export writes nothing; exported positions read back within 0.006 BU. |
| Blended vertices | In the game: Human Link's tail blended waist → tail bones, and his elbows (game parts) blended with the upper arms. |
| Catalog scan of the full base archive | 101 scenes, 298 rooms, 214 characters, 278 objects, 7,358 meshes. |
| UV round trip | All textured vertex uses exact. |
| Character writer | All 181 display lists of the five Link objects rebuild and re-parse to identical triangles. |
| Character round trip in Blender | Importing and exporting all five Link forms unedited writes nothing. |
| Character edit in the game | A scaled-head Human Link loads as a custom model; head stays attached; face textures intact. |
| Texture painting in Blender | Human Link: 48 PNGs (all expressions); unedited export writes nothing; edited and 4x upscaled RGBA16 and CI8 textures export as scaled raw RGBA32. |
| Texture painting in the game | 4x replacements of palette (CI8) and RGBA16 textures on Human Link render at full resolution. |
| Normal maps in the game | Exaggerated `_nrm` maps on 15 Human Link textures render as lit bumps with the patched OpenGL engine. DirectX 11 and Metal: C++ compiles on CI; shaders not yet run (they compile at runtime). |
| Material maps | Blender: untouched materials write nothing; sliders, painted channels and refusals checked on Human Link. Hidden game runs (OpenGL, Linux) show metal, gloss, glow and occlusion, with and without cel shading; without maps the shader's output is identical to before. DirectX 11 matches OpenGL on 300 random materials (Wine, Microsoft's compiler). Metal only type-checked. |
| Node materials | 713 programs (every supported node and option, plus 23 imported toon materials) compile on OpenGL, and type-check for Metal. 96 of 97 procedural, maths and colour nodes match Cycles' pixels; White Noise differs. Hidden game runs (OpenGL, Linux): toon shader on Human Link, moving glow, bump and stripes in Clock Town, view-angle colours on baked-light scenery. Untouched Human Link, `Z2_CLOCKTOWER` and `Z2_24KEMONOMITI` write nothing. |
| New materials in the game | A new checker image on Human Link's tunic renders untinted; parts drawn afterwards are unaffected. |
| New materials on scenes | Blender: new images on 94 lit faces of `Z2_CLOCKTOWER` and 1,080 pre-lit faces of `Z2_YOUSEI_IZUMI` export and re-parse with no missing faces and no parser problems. Verified in the game: both render with the correct shading and the surrounding geometry is unaffected. |
| New materials on rooms and objects | `Z2_CLOCKTOWER` room 0 and `object_market_obj` (West Clock Town): checker on the clock tower base and the bank frames shows in the game by day and by night; no other room's lists are written. |
| Normal maps on new materials and scenery | Checker on the `Z2_CLOCKTOWER` room 0 clock tower base with an exaggerated `shipTex_<hash>_nrm`, and `_nrm` maps on two Clock Town game textures, all render as lit bumps in the game (OpenGL). |
| Animation preview | Link idle/run/sword animations pose correctly (renders); NPC normal animations load (Armos, chest-shop owner). 210 of 214 skeletons parse; 504 sampled NPC animations decode. |
| Animation export | Unedited round trips exact for 75 Link and 349 NPC animations; an edited Link action decodes to Blender's pose within 0.02 game units. In the game: a 40° head tilt on Link's idles plays. |
| Joint edits | Raising Human Link's head joint rewrites only that limb; verified in the game. |
| Helper bones | Blender: five helpers (master above the root, pivot between head and hat, weighting bones, unparented IK target) export nothing; a master rotation and a constraint-driven head export as root and head rotations only; helper-weighted vertices follow the game bone above. |
| Collision round trip | `Z2_CLOCKTOWER` collision parses and serialises byte-identically. |
| Scene edits in the game | Earlier script-based write-backs verified; the extension's scene export path is not yet verified in the game. |
| Blender 4.2 | Not tested (developed on 5.3). |

## Known gaps and next steps

1. **Normal maps on DirectX 11 and Metal need testing on Windows and macOS.** Each shader program decides whether
   it takes the extra vertex data (`CCFeaturesUseNormals`: default shader, at least one colour input, and at most 16
   vertex attributes in total); the interpreter asks `GfxRenderingAPI::ShaderUsesNormals(prg)`. There is no Vulkan
   renderer in 2S2H.
2. **The engine's effects, cel shading and material maps on DirectX 11 and Metal** need testing on real Windows and
   macOS machines.
3. Curve skeletons and new moving bones on skin characters; collision water boxes and camera data. (Majora's Mask has
   no Master Quest scenes; the archive only has `scenes/nonmq`.)
4. `tests/legacy/` harnesses still expect the sandbox paths they were written in (`/tmp/wb`, `/mnt/user-data/outputs`)
   and need adapting before they run.
