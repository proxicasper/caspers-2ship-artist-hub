# Roadmap

What Casper's 2Ship Artist Hub can do today, and what's planned. Items are roughly in the order they'll be worked on,
but the order can change. Ideas and help are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md).

## Done

- Scan `mm.o2r` and browse scenes, rooms, characters, objects and single meshes.
- Import scenes with collision, static objects, and characters with a rigged T-pose skeleton and swappable parts
  (hands, swords, shields).
- Link's equipment: shields, swords (Kokiri and Razor included), all 24 masks and hand-held items (Deku Stick,
  bottle, bow, hookshot, bombs, Bombchus) can be edited. Verified in the game.
- Exact UVs, including the game's clamp/mirror/repeat texture modes.
- Character editing and export: move, add or delete geometry, reweight to other bones, change UVs. Verified in the
  game.
- Eye and mouth expression preview.
- Texture painting: export textures as PNGs, paint them in any app (any size), reload, export. Verified in the game.
- Normal maps for any lit mesh (needs the Artist Hub engine build). Verified in the game with OpenGL; DirectX 11
  (Windows) and Metal (macOS) are implemented and waiting for testers.
- Normal maps on brand-new materials, and on scenery. Verified in the game.
- Brand-new materials with your own images on characters, scenes, single rooms and static objects. Verified in the
  game, including day and night versions.
- Animation editing: load the game's animations in Blender, edit them (or make new ones) and export them over the
  game's. Verified in the game.
- Longer or shorter bones: move a character's joints and every animation follows. Verified in the game.
- Helper bones: add control, IK and weighting bones to a character's rig; they're merged away on export.
- New moving bones (tails, ears, extra joints) on Link and other characters, with a resting pose, blending between
  animations and Link's upper-body animations; drawn by the Artist Hub engine. Verified in the game.
- Characters other than Link import standing in their own idle pose, facing forward.
- Vertices blended between two bones, on new parts and on the game's own parts; drawn by the Artist Hub engine.
  Verified in the game.
- Epona: import, and mesh and weight export of her skin body; smooth at any frame rate with the Artist Hub
  engine. Verified in the game.
- Scene visual and collision export.
- Project folders, a progress bar while importing, and an export confirmation.
- Blender materials in the game: normal maps, metal, roughness, glow, procedural textures, toon shading and most other
  shader nodes, on game textures and brand-new materials. In the Artist Hub engine and the extension; waiting for
  testers.
- Optional effects in the engine: bloom, ambient occlusion, haze, colour grading, cel shading, a modern sky and godlight
  (beams of sunlight past trees and buildings), each with its own in-game switch. Checked on Linux; DirectX 11 and Metal are waiting for testers.

## Next

1. **Testing on Windows, macOS and Blender 4.2**, including normal maps on DirectX 11 and Metal, and confirming the scene export path in the game.

2. **Your controller's buttons on the HUD:** the HUD shows the buttons of whichever controller you have plugged in
   (Xbox, PlayStation, Nintendo and so on) instead of the N64's, switches when you change controllers, and follows your
   own button mapping: if you move an action to another button, that button is the one shown. The buttons get a plain,
   modern look: flat circles with a clear letter or symbol.

3. **Quick item switching:** hold a button to bring up a row of your items without opening the pause menu, move along it
   with the stick, and let go to equip the one you're on, as in *Breath of the Wild*.

## Later

- Longer draw distance: objects and characters that would be close enough to see stay visible instead of
  disappearing, tuned so it stays fast.
- "Curve" skeletons (the treasure-chest light beam and the Song of Time warp effect), and new moving bones on Epona.
- Collision water boxes and camera data.
- Viewport overlays for collision surface types.
- Lowest priority for now: a jumping animation, and a modern jump button.
