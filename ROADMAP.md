# Roadmap

What Casper's 2Ship Artist Hub can do today, and what's planned. Items are roughly in the order they'll be worked on,
but the order can change. Ideas and help are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md).

## Done

- Scan `mm.o2r` and browse scenes, rooms, characters, objects and single meshes.
- Import scenes with collision, static objects, and characters with a rigged T-pose skeleton and swappable parts
  (hands, swords, shields).
- Exact UVs, including the game's clamp/mirror/repeat texture modes.
- Character editing and export: move, add or delete geometry, reweight to other bones, change UVs. Verified in the
  game.
- Eye and mouth expression preview.
- Texture painting: export textures as PNGs, paint them in any app (any size), reload, export. Verified in the game.
- Normal maps for any lit mesh (needs the normal-map engine patch, OpenGL renderer). Verified in the game.
- Brand-new materials with your own images on characters. Verified in the game.
- Animation preview: play the game's animations on an imported character in Blender.
- Scene visual and collision export.
- Project folders, a progress bar while importing, and an export confirmation.

## Next

1. **Animation editing and export.** Edit the game's animations, or make new ones, in Blender and write them back into a
   mod so the game plays the edited versions.
2. **Brand-new materials on scenes and static objects**, not only characters.
3. **Normal maps on brand-new materials.**
4. **Normal maps on every renderer**: DirectX 11 (Windows), Metal (macOS), Vulkan, and any other renderer 2S2H
   supports, not only OpenGL. Also packaging the normal-map engine changes so they're easy to install.
5. **Testing on Windows, macOS and Blender 4.2**, and confirming the scene export path in the game.

## Later

- Characters built from "skin" or "curve" limbs (such as Epona).
- Vertices blended between two bones.
- Changing a character's skeleton (adding or moving bones). This depends on animation export, because the game's
  animations address bones by number.
- Collision water boxes and camera data.
- Master Quest scene folders.
- Viewport overlays for collision surface types.
