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
- Normal maps for any lit mesh (needs the normal-map engine build). Verified in the game with OpenGL; DirectX 11
  (Windows) and Metal (macOS) are implemented and waiting for testers.
- Brand-new materials with your own images on characters and scenes. Verified in the game.
- Animation preview: play the game's animations on an imported character in Blender.
- Scene visual and collision export.
- Project folders, a progress bar while importing, and an export confirmation.

## Next

1. **Brand-new materials on single rooms and static objects.** (Characters and full scenes already work.)
2. **Animation editing and export.** Edit the game's animations, or make new ones, in Blender and write them back into a
   mod so the game plays the edited versions.
3. **Normal maps on brand-new materials.**
4. **Testing on Windows, macOS and Blender 4.2**, including normal maps on DirectX 11 and Metal, and confirming the scene export path in the game.

## Later

- Characters built from "skin" or "curve" limbs (such as Epona).
- Vertices blended between two bones.
- Changing a character's skeleton (adding or moving bones). This depends on animation export, because the game's
  animations address bones by number.
- Collision water boxes and camera data.
- Master Quest scene folders.
- Viewport overlays for collision surface types.
