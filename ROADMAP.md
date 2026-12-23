# Roadmap

What Casper's 2Ship Artist Hub can do today, and what's planned. Items are roughly in the order they'll be worked on,
but the order can change. Ideas and help are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md).

## To do

1. **Testing on Windows, macOS and Blender 4.2**, including normal maps, materials and effects on DirectX 11 and Metal, and
   confirming the scene export path in the game. A Mac is the one thing this project doesn't have, so
   [help from Mac owners](CONTRIBUTING.md#do-you-have-a-mac) is especially welcome.
2. **Painted grass and photo mode on Windows and macOS:** both work with OpenGL on Linux; DirectX 11 and Metal come next.
3. **Better water:** water that gets darker with depth, with moving ripples, sky reflections and sun glints, then foam along
   the shore. An optional effect in the Artist Hub build, starting with the sea, lakes and ponds; rivers, waterfalls and
   wakes behind Link come after.
4. **Smoother play:** finding the last small stutters. The Problem Log now counts every late picture.
5. **Live reload for models and collision:** export a changed model or its collision and see it in the running game after a
   quick reload of the area, instead of restarting. Textures, painted grass and water already update this way. After that:
   doing it when you save in Blender, without exporting by hand.
6. **Audio:** replace the game's audio files with your own: sound effects like footsteps and sword swings, voices, ambience
   and music. Listen to the originals, pick the one to replace, and export it like any other mod.
7. **Artist views:** see the game as wireframe, normals, lighting only or collision, to find out why something looks
   the way it does.
8. **Budget meter:** how many triangles and textures your model uses next to the original, in plain words.
9. **Lights:** place lamps, coloured lights and glowing windows in a room from Blender.
10. **Set dressing:** place props around a scene and reuse them, instead of modelling everything into the level.
11. **Particles:** your own fireflies, dust, falling leaves, sparks and magic effects, made with simple sliders.
12. **Game feel:** sliders for Link's speed, roll, gravity and turning, and optional screen shake and hit pause.

## Later

- Swapping models: exporting one character or object in another's place, for example Human Link instead of Deku Link, by
  picking it from the export list.
- Camera angles: editing the cameras in cutscenes and the fixed views in rooms, as cameras in Blender.
- HUD pictures of any shape: fit a picture with other proportions instead of squashing or stretching it.
- "Curve" skeletons (the treasure-chest light beam and the Song of Time warp effect), and new moving bones on Epona.
- Collision water boxes.
- Viewport overlays for collision surface types.
- Lowest priority for now: a jumping animation, and a modern jump button.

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
- Hips at any height: move the root and everything above it, and every animation keeps your height. Checked in the game
  with Link.
- Helper bones: add control, IK and weighting bones to a character's rig; they're merged away on export.
- New moving bones (tails, ears, extra joints) on Link and other characters, with a resting pose, blending between
  animations and Link's upper-body animations; drawn by the Artist Hub engine. Verified in the game.
- Characters other than Link import standing in their own idle pose, facing forward.
- Vertices blended between two bones, on new parts and on the game's own parts; drawn by the Artist Hub engine.
  Verified in the game.
- Epona: import, and mesh and weight export of her skin body; smooth at any frame rate with the Artist Hub
  engine. Verified in the game.
- Scene visual and collision export.
- Project folders, progress bars for everything that takes a moment, and an export confirmation.
- Blender materials in the game: normal, metallic, roughness, occlusion and emission maps on a Principled BSDF, as in
  most game engines, on game textures and brand-new materials. In the Artist Hub engine and the extension; waiting for
  testers.
- Optional effects in the engine: bloom, ambient occlusion, haze, colour grading, cel shading, a modern sky and godlight
  (real shadows, and beams of sunlight past trees and buildings), each with its own in-game switch. Checked on Linux; DirectX 11 and Metal are waiting for testers.
- A HUD page in the engine's Artist Hub menu: the HUD, pause screen and dialogue show the buttons of the controller you're
  using (Xbox, PlayStation, Nintendo or keyboard) and follow your own mapping, with your own pictures if you like; modern
  hearts; and quick item switching without opening the pause menu. Checked on Linux; waiting for testers.
- The HUD folder: every picture on the HUD and the pause screen as a file you can paint over, with each pause page as one
  whole picture.
- A searchable list in the Export box that shows what your edits replace.
- NEW badges in the game's menu for what the Artist Hub adds, and a loading bar while shaders are built.
- Painted grass: paint where your own grass, flowers or other small plants grow in Blender, how tall they are and their
  colour, and the Artist Hub build draws them in the game, hundreds of thousands if you like. They sway in the wind and
  bend as Link walks through, with your own sounds for both. Give them a simpler plant for far away to see them across a
  whole field, and show where the game's own plants and trees stand while you paint. OpenGL only for now.
- Photo mode: pause the game and fly the camera with Blender's controls. With focal length, depth of field and an album;
  pictures are saved at your screen's full resolution. OpenGL only for now.
