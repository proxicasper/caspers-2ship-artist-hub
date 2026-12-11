# Normal-map engine patch

Stock 2 Ship 2 Harkinian ignores normal maps. These two patches add normal-map support to its **OpenGL** renderer.
Nothing else changes: a texture without a normal map looks exactly as it does in stock 2S2H, and the DirectX 11 and
Metal renderers behave like stock.

Most people don't need these files: complete ready-made builds for Windows, macOS and Linux are on this project's
**Releases** page. If you build it yourself, always use the program and the `2ship.o2r` from the same build; mixing
them with another 2S2H version breaks rendering.

## What the patches do

- **`libultraship.patch`** (apply inside `2ship2harkinian/libultraship`): for lit surfaces, the renderer looks for a
  texture resource named `<diffuse texture path>_nrm` (RGBA32). If it finds one, it binds it to texture slot 6 and
  passes each vertex's normal and the scene's two directional lights, in tangent space, to the shader. If it finds
  none, it binds a flat 1×1 normal map, which leaves the lighting unchanged.
- **`2ship2harkinian.patch`**: the same normal-map lighting in 2S2H's own copy of the OpenGL shader.

Renderers opt in with `GfxRenderingAPI::SupportsNormalMaps()`. Only OpenGL returns `true` for now; DirectX 11 and
Metal support are planned (see [ROADMAP.md](../../ROADMAP.md)).

## Building it yourself

The patches are made against 2S2H `develop` at commit `99a989d7` (libultraship `7f9b86a5`).

```sh
git clone --recursive https://github.com/2ship2harkinian/2ship2harkinian.git
cd 2ship2harkinian
git checkout 99a989d7 && git submodule update --init --recursive
git -C libultraship apply /path/to/libultraship.patch
git apply /path/to/2ship2harkinian.patch
```

Then build 2S2H as its own documentation describes, including its `2ship.o2r`.

## Testing a shader change without rebuilding everything

`../patchers/swap_shader.py <path to default.shader.glsl>` puts a changed shader into a **copy** of your installed
`2ship.o2r` (written to `~/2ship_normals.o2r`; set `SHIP_GAME_DIR` to your 2S2H folder). Nothing in the game folder is
changed.
