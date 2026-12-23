# Casper's 2Ship Artist Hub

A Blender extension for editing *The Legend of Zelda: Majora's Mask* as played in
[2 Ship 2 Harkinian](https://github.com/2ship2harkinian/2ship2harkinian) (2S2H): import scenes, objects and
characters straight from your own `mm.o2r`, edit them in Blender, and export a mod archive (`.o2r`) that the game
loads from its `mods/` folder.

Made by proxicasper. Built with a lot of help from AI (Claude); see [How this was made](#how-this-was-made).

> **You need your own copy of the game.** 2S2H builds `mm.o2r` from your own ROM. This extension reads that file and
> never includes or downloads any game data.

> **Beta (0.2).** Developed and tested on Linux with Blender 5.3. Windows, macOS and Blender 4.2 should work but
> haven't been tested yet; please report anything that breaks.

*This is a fan-made community tool. It is not affiliated with or endorsed by Nintendo or the 2 Ship 2 Harkinian
team. The Legend of Zelda and Majora's Mask are trademarks of Nintendo.*

---

## Why it exists

Modding a game often means getting past a lot of technical roadblocks before you can make anything. This project is
here to take as many of those out of the way as possible, so artists can get to the fun part: changing how the game
looks and making it their own. You don't need to be a programmer, and you don't need to have modded anything before.

It's all experimental, so please experiment! Give someone a tail, repaint Clock Town, turn every slider up to see what
happens. Your mods live in their own files and the original game data is never changed, so you can always take a mod out
and try something else. Most of all, have fun with it.

**Come and share what you make.** There will be a thread for Casper's Artist Hub in the
[official 2 Ship 2 Harkinian Discord server](https://discord.com/invite/sxrPyuh697). Show what you've created, ask questions, or report a
problem there if you'd rather not use GitHub.

---

## What it looks like

The same game and the same models, with the optional effects of the
[Artist Hub build](#the-artist-hub-build-of-2s2h) turned on. All of it happens live, in the game.

**Shadows follow the sun through the day.**

| Romani Ranch | Clock Town |
|---|---|
| <img src="docs/images/shadows-ranch.webp" alt="Romani Ranch from morning to sunset: the shadows of the gate and the cliffs sweep across the path" width="400"> | <img src="docs/images/shadows-clock-town.webp" alt="A straw awning in Clock Town, its shadow moving over the paving from morning to evening" width="400"> |

**Godlight at different times of day.**

| | |
|---|---|
| <img src="docs/images/beach-morning.jpg" alt="Zora Cape in the morning, seen from the shade of a cave" width="400"><br>Zora Cape, morning | <img src="docs/images/beach-evening.jpg" alt="Zora Cape at sunset, with the sun beside a cliff and Link's long shadow on the sand" width="400"><br>Zora Cape, sunset |
| <img src="docs/images/ranch-evening.jpg" alt="Romani Ranch in the evening, with sunlight coming through the gate" width="400"><br>Romani Ranch, evening | <img src="docs/images/beach-night.jpg" alt="Zora Cape at night, in blue moonlight under the stars" width="400"><br>Zora Cape, night |
| <img src="docs/images/clock-town-gate.jpg" alt="The sun straight ahead through the Clock Town gate" width="400"><br>Clock Town gate, afternoon | <img src="docs/images/mountain-village.jpg" alt="Mountain Village: a cabin and snowy trees with blue shadows on the snow" width="400"><br>Mountain Village, afternoon |

<details>
<summary><b>The new HUD and menu</b></summary>

| | |
|---|---|
| <img src="docs/images/hud.jpg" alt="The HUD with plain, modern buttons and hearts" width="400"><br>Modern buttons and hearts | <img src="docs/images/pause-screen.jpg" alt="The pause screen with modern buttons" width="400"><br>The pause screen |
| <img src="docs/images/menu-effects.jpg" alt="The Artist Hub menu, effects page" width="400"><br>Effects | <img src="docs/images/menu-colour.jpg" alt="The Artist Hub menu, colour page" width="400"><br>Colour |
| <img src="docs/images/menu-title-cards.jpg" alt="The Artist Hub menu, title card fonts" width="400"><br>Title cards | <img src="docs/images/menu-hud.jpg" alt="The Artist Hub menu, HUD page" width="400"><br>HUD |

</details>

---

## What it can do

- **Browse the game's assets.** Scan `mm.o2r` and pick from a searchable list of scenes, rooms, characters, objects
  and single meshes. Characters (anything with a skeleton) are detected automatically.
- **Import with correct textures.** Textures, palettes, clamped/mirrored/repeating texture edges and the eye and
  mouth textures that change at runtime all come in the way the game draws them.
- **Edit scenes and write them back.** Move, add or delete geometry in a whole scene, a single room, a static object
  or a single mesh and export it. Collision (where Link can walk) comes with a whole scene, as its own colour-coded
  collection, and is exported separately.
- **Edit characters and write them back.** Reshape a character's mesh, change its UVs and vertex colours, and export
  it as a custom model. Animations keep working.
- **Brand-new materials.** Put your own images on characters, scenes, rooms and objects.
- **Swappable parts.** Hands holding items, sheathed swords, shields and similar parts are imported as hidden
  objects on the bone they attach to. Show them to check how your edits look with them.
- **Link's equipment and masks.** Human Link's shields, swords (including the Kokiri and Razor Swords) and all 24
  masks he can wear are editable. Masks sit on his head bone in the hidden `…_Masks` collection. The Kokiri and Razor
  Swords live in a file the game shares, so an edit to them shows everywhere the game draws them. Extra pieces a few
  masks add in code (the Bunny Hood's ears, the Great Fairy's Mask hair, bubbles, the Blast Mask's flash) aren't
  imported.
- **Hand-held items.** The Deku Stick, bottle, bowstring, hookshot tip and chain, first-person hands, bombs and
  Bombchus are in the hidden `…_Items` collection, placed where the game draws them (bombs float in front of the
  chest, where the game puts lifted items between the hands). Most live in a shared file, so an edit shows
  everywhere they appear. The arrow is its own small skeleton: import `gameplay_keep_Skel_014560` from the
  Characters list. Normal maps work on items and masks like on any other part.
- **Expression preview.** Faces whose eyes or mouth change in the game get an *Expression Preview* dropdown in the
  panel, so you can check your face UVs against every expression.
- **Paint textures** in Photoshop, Procreate or any other app, at any resolution, and load them back.
- **Edit animations.** Load the game's own animations onto an imported character, change them in Blender, and
  export them back into the game.
- **Materials:** normal, metallic, roughness, occlusion and emission maps, set up the same way as for most game engines
  (see [Materials](#materials)). For the Artist Hub build of 2S2H.

## Requirements

- Blender **4.2 or newer** (developed and tested on 5.3; 4.2 itself has not been tested yet).
- 2 Ship 2 Harkinian with an `mm.o2r` built from your ROM.

## Installing

1. Download `ship_scene_modder-<version>.zip` from the [Releases page](https://github.com/proxicasper/caspers-2ship-artist-hub/releases). Don't unzip it.
2. In Blender, open **Edit → Preferences → Get Extensions**, open the menu in the top-right corner, choose
   **Install from Disk…**, and pick that `.zip`.
3. Still in Preferences, expand the extension and set **Game archive (mm.o2r)** to the `mm.o2r` in your 2S2H
   folder. You only do this once; every project uses it. The **2S2H mods folder** is found automatically when it sits
   next to `mm.o2r`; if it isn't found, choose it there too.
4. In the 3D Viewport, press **N** and open the **2Ship Artist Hub** tab.

## Do I need to patch my game?

**No.** Scene, collision and character mods use the same resource format as any other 2S2H mod and work with a normal
2S2H install: put the `.o2r` in `mods/` and start the game.

The exceptions are **material maps** (normal, metallic, roughness, occlusion and emission), **new moving bones** and **blended vertices**. They need the
[Artist Hub build](#the-artist-hub-build-of-2s2h); a normal 2S2H loads the mod and leaves them out.

### Which systems does it work on?

- **The extension** is plain Python inside Blender, so it should run on Windows, macOS and Linux. So far it has only
  been tested on Linux.
- **The mods it makes** (scenes, collision, characters, textures) work with every 2S2H graphics backend: OpenGL,
  DirectX 11 and Metal. Most mods use the same resources on every system.
- **The Artist Hub build of 2S2H** is made for Windows, macOS and Linux. OpenGL is tested on Linux; DirectX 11
  (Windows) and Metal (macOS) still need testers.

## Project folders

Each mod lives in its own folder. Click **New Project...** in the panel, pick where it goes and type a name, and the
extension creates:

```
MyMod/
├── MyMod.blend
├── textures/   game textures exported for painting
├── images/     images you make for the mod, and the maps that go with them
└── output/     exported .o2r files
```

## Basic workflow

1. Create or open a project.
2. Click **Scan .o2r** and pick an asset. Use the category buttons and the search box to narrow the list.
3. Check the **Import** box shows the asset you picked, then click its import button (**Import Character**, **Import
   Scene + Collision** or **Import Object**). A progress bar shows under the button; large scenes take a little while.
   Press **Esc** to cancel. Import one asset at a time.
4. Edit.
5. **Quads and n-gons are fine.** The game only draws triangles, so the export splits every face with more than three
   corners for you, the same way Blender's viewport shows it. Your mesh isn't changed. If you want to choose where a
   quad is split, triangulate it yourself first (*Face → Triangulate Faces*, `Ctrl+T`).
6. In the **Export** box, check **Replaces in the game**: that's what your edits will take the place of. The list shows
   everything you've imported into this file, so if there's more than one, click the one you want to export. (**Show
   everything in the game** lists the rest too, but something has to be imported before it can be replaced.)
7. Click **Export Mod (.o2r)**. The mod is written to `output/<project name>.o2r`, and with **Install into mods
   folder** on (the default) it's also copied into the game's `mods/` folder. To write somewhere else, fill in
   **Output Mod .o2r**. A message tells you when the export worked and whether the mod is in the `mods/` folder.
8. Start the game. Mods are read when the game starts, so restart it after exporting.

**Good to know about the `mods/` folder:** 2S2H loads `.o2r` files from `mods/` *and every folder inside it*. To set
a mod aside, move it out of `mods/` completely, or turn it off in the game under **Settings → Mod Menu**. If two
mods change the same thing (for example two Link models), only one of them shows.

**Testing a character you haven't unlocked yet:** in the game, press **F1** (or **Esc**) to open the menu bar, then
**Dev Tools → Save Editor → Popout Save Editor**, and use **Change Link's Current Form**. Switch back before saving
if you don't want to skip ahead in your playthrough.

---

## Notes for artists

### Editing characters

- **Bones can be longer or shorter.** In Edit Mode you can move any joint (for example, drag the head up for a
  longer neck, or the hands out for longer arms) and every animation follows the new proportions. Move the mesh
  along with the bone; the game shows the mesh exactly where it sits in Blender.
- **Add any helper bones you like.** Control bones, IK targets, a master bone above the root, extra bones for
  weighting: rig the character however you're used to. They aren't exported. Vertices weighted to a helper follow
  the nearest game bone above it, and animations are read from where the game bones end up, so helpers that steer
  them with constraints still work. Keep the game's own bones, though: don't delete or rename them, and keep each
  one under the same game bone (a helper in between is fine). The game's animations turn bones by their number.
- **New bones can move in the game** (tails, ears, extra joints) with the Artist Hub engine build. See
  [New moving bones](#new-moving-bones).
- **The hips can be at any height.** In Edit Mode, select the root, the waist and everything above them and move them
  up or down together with the mesh, then stretch or shorten the legs to reach the floor. The hips stay at your
  height in every animation. The game's animations were made for the original legs, so load a few to see how the feet
  land, and edit the ones you'd like to change. Poses like sitting, riding and lying down shift by the same amount.
  Hidden parts such as masks and swords follow their bone by themselves if you leave them where they are.
- **A vertex can follow up to two bones.** With the Artist Hub engine, a vertex weighted to several bones is drawn
  between its two strongest ones, mixed by their weights, like Blender's Armature modifier (for example a soft elbow,
  or a tail that bends smoothly). Weights beyond the two strongest are ignored. On a standard 2Ship2Harkinian the
  vertex follows its strongest bone only. Weighting a vertex fully to a neighbouring bone (for example a neck vertex
  to the torso) works everywhere; that's how the original models join their parts.
- **Epona's body follows many bones at once.** Her body is a "skin" mesh: each vertex can be weighted to several
  bones (the game uses up to five), and the export keeps all of your weights as whole percentages. Vertices you don't
  move or reweight keep the game's exact data. With the Artist Hub engine her body moves smoothly at any frame rate
  (a standard 2Ship2Harkinian updates it 20 times a second). New moving bones can't be added to her yet.
- **Bones without a mesh can't hold vertices.** A few bones (such as the root) draw nothing in the game and have no
  transform the mesh can use. Vertices weighted to them follow their part's own bone instead, and the export tells
  you how many.
- **Materials.** A face can switch to any material that the same part (head, hand, ...) already uses, or to a
  brand-new image of your own (see [Brand-new materials](#brand-new-materials)).
- **Only parts you changed are exported.** Everything else in the game stays as it was.
- **Swappable parts are separate objects.** Hand, sword and shield variants live in the hidden `…_Attachments`
  collection, Link's masks in `…_Masks`, his hand-held items in `…_Items`, and the far-away low-detail meshes in `…_FarLOD`. Edit them like any other
  part.
- **Every form shares one bone layout.** Link's forms all have the same 21 bones, because the same animations drive
  all of them. That's why Deku Link has a sword-sheath bone even though nothing is attached to it. You can still
  model something onto it.

### Faces and expressions

- Link's eyes and mouth (and some other characters') are separate textures that the game swaps every frame:
  8 eye textures (open, half, closed, looking left/right/up/down, wincing) and 4 mouth textures (closed, half, open,
  smile).
- **All expressions share the same UVs.** Moving the eye faces' UVs moves every expression. Use *Expression Preview*
  to check them all.
- **Expressions are swapped by the game, not by your model.** Blinking, wincing and so on keep working as long as the
  eye and mouth faces keep their eye and mouth materials.

### Painting textures in Photoshop, Procreate or any other app

This needs a project (see [Project folders](#project-folders)). The buttons are in the **Textures** box of the
sidebar, which appears once something is imported.

1. Click **Export Textures for Painting**. Every texture of the imported asset is saved as a PNG in
   `textures/<asset name>/`, using the game's names (for example `gLinkHumanEyesWincingTex.png`), including every
   eye and mouth expression. The folder button next to **Reload Textures** opens it. PNGs that are already there are
   kept, so clicking it again never overwrites your work.
2. Paint them in any app. Keep the **file names** the same.
   - **Photoshop:** work in RGB mode (not Indexed) and save with *Export As* or *Save As* → **PNG**, keeping
     transparency.
   - **Procreate:** bring the PNGs in through Files, iCloud Drive or AirDrop, then *Share* → **PNG**.
   - Don't use JPEG (it adds blurry artifacts) and don't hand in PSD/Procreate files; export PNG.
3. **Bigger is allowed; a different shape is not.** A 64×32 texture can come back at 64×32, 128×64, 256×128 and so
   on. Keep the same width-to-height ratio, because the model's UVs cover the whole image.
4. Click **Reload Textures** in Blender to see your paint on the model, then export the mod as usual (keep
   **Painted Textures** ticked). Only images you changed are written, as full-colour textures, so palette limits
   don't apply. A normal 2S2H loads them; no patch is needed.

You can also paint directly in Blender's Texture Paint mode. Save the image afterwards (*Image → Save* in the Image
Editor), otherwise **Reload Textures** skips it so your strokes aren't thrown away.

Things to know before you paint:

- **Shared textures change everywhere.** If another model or object uses the same texture, your edit shows up there
  too.
- **One texture, several colour versions.** A few textures are drawn with more than one colour palette (the PNG names
  then end in `__<palette>`). The game can only take one painted version, so paint just one of them; it replaces all
  the colour versions.
- **Some textures are greyscale on purpose.** The game tints them with a colour while drawing, so any colour you paint
  gets tinted as well.
- **Paint can't move edges.** Where a texture lands on the model comes from the UVs. If your art needs a different
  layout, change the UVs in Blender too.
- **Shiny surfaces ignore UVs.** A few reflective surfaces (some metal and shields) get their texture coordinates from
  the camera every frame, so their UVs have no effect in the game.

### Brand-new materials

You can give faces a completely new image, not just repaint an existing one. This works on characters, whole scenes,
single rooms, static objects and single meshes.

1. Select a character part or the imported mesh and click **New Image Material** in the **Textures** box. Pick a PNG;
   it's copied into the project's `images/` folder.
2. In Edit Mode the new material goes straight onto the selected faces. Otherwise, select faces later and click
   **Assign** in Blender's Material panel.
3. UV-unwrap those faces onto the image. The image repeats outside the 0–1 UV square.
4. Export as usual. Edit the image any time and click **Reload Textures**.

Good to know:

- Any size works, but a power of two (64, 128, 256, ...) for both sides looks sharpest, and keep it roughly square or
  2:1. Very long, thin images get squashed into a 1024-texel slot first.
- New materials are lit like the rest of the part (texture × lighting). A few parts don't set up their own colour
  mixing; on those the export warns that the new material may pick up that part's tint.
- Put new materials on parts that load their own textures (torso, head, shins and so on). Small swappable pieces
  such as sword hilts borrow textures from the part drawn before them; the export tells you if you picked one.
- **Scenes:** the game gets its shading on scenery from the vertices, either from the game's lights or, in some areas
  (Woodfall Temple, Snowhead Temple, Great Bay Coast, fairy fountains, ...), from shading baked into vertex colours.
  New-image faces keep the shading of the faces they replace; brand-new geometry borrows it from the nearest original
  vertex. Blender's preview shows the plain image without that shading, so expect it a little darker in the game.
- **Day and night copies:** some objects (the West Clock Town buildings, for example) have a separate night version
  stacked exactly on top of the day version, so every face is there twice. Change both copies, or the edit only
  shows at one time of day. Rooms that the game keeps several identical versions of (for different days or
  cutscenes) are imported once, and your edits go to every version.
- New materials can have all the maps in [Materials](#materials), normal maps included.

### Editing animations

After importing a character, the **Animation** box lists the game's animations for it: hundreds for Link (idle,
running, sword attacks, items, cutscenes), and each character's own animations for other characters. Click
**Load Animation...**, type to search (for example `wait`, `run` or `kiru` for sword swings) and press **Space** to
play. It plays at 30 frames per second, the speed the game plays most animations at. The round-arrow button puts the character back in its
T-pose; the animation is kept, so you can load it again from Blender's action list.

To change an animation, edit its keyframes like any Blender animation and export with **Animations** ticked.

- **Each animation replaces one of the game's.** Under the animation, **Replaces:** shows which one; it starts as
  the one you loaded. Click it to pick another, for example to animate something from scratch and have it replace
  Link's idle. The game only plays animations it already knows, so you can't add new ones (but see *Unused
  animations* below).
- **Rotate bones; only the root bone moves.** The game stores a turn for every bone but a position only for the
  root, so moving or scaling any other bone is left out (the export tells you). The root is the first bone in the
  list, at the hips: every other bone hangs from it, so moving or turning it carries the whole body. To lean, crouch
  or bob, move or turn the root; to reach or bend, rotate the bones along the way. For a pose that looks moved, such as
  a hand pushed forward, rotate the shoulder and elbow until it gets there.
- **Key everything you change.** The export reads the pose on every frame of the animation, so a change you haven't
  keyframed (select the bones and press **I**) jumps back to the keyed pose when you export.
- **Raise / Lower...** lifts or drops the whole character on every frame by the amount you type or drag, for example
  when a swimming animation sits too low in the water.
- **Mirror Pose...** copies one side's pose onto the other (left arm onto right arm, and so on), on this frame or on
  every frame. Bones down the middle stay as they are. If you mirror the wrong way, undo first: after one mirror both
  sides match, so mirroring back changes nothing.
- **Easing.** Blender eases between keyframes by default. To change how a move starts or stops, open the **Graph
  Editor** (or the Dope Sheet), select the keys and press **T** for interpolation, or **Ctrl+E** for the easing. When the
  game switches to your animation it blends into your first frame over just a few frames, so a first pose that's very
  different from what came before snaps quickly. Start close to the pose it comes from (the idle or swim pose, for
  example) and make the big move a few frames in.
- **Sounds come from the game, not the animation.** An animation file holds only the bone turns and the root's
  position. Footsteps, swooshes and voices are played by the game's code on certain frames, so they stay at those frame
  numbers if you change the timing.
- **The game can change the speed.** Some animations are sped up or slowed down by the game while it plays them, such
  as swimming, which plays faster the faster Link swims.
- **Animations can be longer or shorter.** Be aware that the game sometimes times things to a frame number (a sword
  hit, a footstep sound, grabbing a ledge), so those can land early or late.
- **Link's animations are shared** by every form that uses them, so editing one changes it for all of them.
- Only animations you changed are written. Eye and mouth changes during an animation keep their timing.
- The right idle depends on what Link is doing: `link_normal_wait_free` plays with the sword on his back,
  `link_normal_wait` with it drawn.

#### Unused animations

About 60 of Link's animations are never played by the game: most are leftovers from *Ocarina of Time*, such as the
`link_magic_*` spell animations and the `clink_demo_*` cutscene poses. Replacing one changes nothing in the standard
game, so they're free slots for new moves the Artist Hub build is coded to play:

- **Swim dash** (with **Modern Controls**, human Link, press the jump button while swimming): plays
  `link_magic_kaze1`. The build comes with a dash; replace `link_magic_kaze1` to make your own. Without one, Link uses
  his usual swimming stroke, faster.

The animation plays once from start to end, so the dash lasts as long as your animation. Presses during a dash are
ignored; he can dash again as soon as it ends. The game moves Link forward
and plays the sound; the animation only needs the swimming motion.

Your mesh edits are always exported from the T-pose, so you can animate, edit and export in any order. Extreme
poses can sink slightly into the floor in Blender, because the game handles height a little differently.

### Scenes and collision

- **Collision is separate from what you see.** It's imported into `<SCENE>_Collision`. Each colour is a surface type
  (a material named `col_type_NN`), and per-face flags are stored in the `col_flags` attribute. Editing the visible
  model doesn't change where Link can walk; edit the collision mesh for that.
- **Keep those names.** The exporter finds collision by the collection name `<SCENE>_Collision` and the surface type
  by the `col_type_NN` material number. New collision faces without one of those materials get the type of the
  nearest original face of the same kind (floor, wall or ceiling).
- **Quads are split for you** on export, and each piece keeps its face's surface type and flags.
- Collision supports up to 8,191 vertices per scene; the panel shows the count.

---

### New moving bones

Give a character parts that move on their own, such as a tail. They need the
[Artist Hub build](#the-artist-hub-build-of-2s2h) (v0.1.2 or newer); stock 2S2H loads the mod fine but doesn't draw the new parts.

1. In Edit Mode, add the bones, parented to a game bone (for example the waist) or to each other.
2. Select each one and tick **moves in the game** in the sidebar's **Bones** box. Bones you leave unticked are
   helpers and aren't exported.
3. Model the new part as **its own object** in the character's collection, with an Armature modifier, and weight it
   to your new bones. Its edge vertices can be weighted to a body bone so the join stays closed. Game parts can't be
   weighted to new bones (the export says so); keep those vertices in the new object.
4. Give it a material: one of the character's own, or your own picture with **New Image Material**.
5. Choose their **resting pose**: pose the new bones (for example a tail hanging down) and click **Save Current**
   under *Resting pose* in the Bones box. They hold this pose in every animation you haven't animated them for.
   **Show** puts them back in it; **Clear** goes back to the shape you modelled.
6. Animate the new bones in any animation you edit, then export.

Good to know:

- The game's skeleton and animations stay unchanged; the new bones live in extra files next to them.
- New bones blend between animations like the rest of the body, and on Link they follow the upper-body animation
  he uses while holding items when they hang from his upper body.
- New moving bones work on any character with a standard skeleton (Link and the NPCs and enemies alike). Characters
  the game draws with its own code instead of a skeleton (such as treasure chests) can't have them.

## Not supported (yet)

What's planned is in the [roadmap](ROADMAP.md).

- Removing bones, and adding brand-new animations (you can replace existing ones, and new moves in the Artist Hub
  build use unused ones).
- New moving bones on Epona (her body is a skin mesh the game draws with its own code). Editing her mesh, weights and
  animations works.
- The two "curve" skeletons (the treasure-chest light beam and the Song of Time warp effect); they're marked
  unsupported in the list.
- Parts the game positions with their own built-in placement (such as the shield on Link's back) are shown in an
  approximate spot in Blender. They still export correctly.
- Collision water boxes and camera data (kept unchanged from the game).
- Master Quest scene folders.

## The Artist Hub build of 2S2H

An optional, complete 2S2H that can show things the standard one can't: material maps, new moving bones
and smoothly blended joints from your mods. It also adds an **Artist Hub** menu with:

- **Effects:** bloom, ambient occlusion, distance haze, godlight (real shadows from the sun, the moon and the nearest lamp, plus sunbeams; needs anti-aliasing off) and a modern sky.
- **Shading:** cel shading, and how shiny mod materials are.
- **Colour:** presets, light and colour sliders, and a colour mixer.
- **Fonts:** your own fonts for title cards and dialogue, and your own title card banners.
- **HUD:** the buttons of the controller you're using, in a plain modern look, modern hearts, and quick item switching.
  Choose the button that opens the item row under **Settings > Controls > Artist Hub Controls**.
- **Your own HUD:** **Create HUD Folder** writes every picture on the HUD and the pause screen as a PNG, sorted into
  folders. Paint over any of them and keep its name, and the game shows your version right away. Any size works, but keep
  the proportions: for now, a picture with a different shape gets squashed or stretched to fit.
- **Problem Log:** if the game stutters, `logs/Artist Hub.log` says when, where and why. It stays on your computer; please
  attach it when you report a problem. Playing in full screen is often smoother than in a window.

The first start after an update shows a loading bar for a few seconds while your graphics card gets its shaders ready.
Things the Artist Hub adds to the menu have a red **NEW** badge until you've opened them.

All effects are off until you turn them on.

**Installing it:**

1. Download `2ship-artist-hub-windows.zip`, `-mac.zip` or `-linux.zip` from the [Releases page](https://github.com/proxicasper/caspers-2ship-artist-hub/releases)
   and unzip it into a **new folder**, separate from your normal 2S2H.
2. Start it: `2ship.exe` on Windows, the `2Ship.dmg` app on macOS, `2ship.appimage` on Linux (you may need to make it
   executable first). The first time, it builds its `mm.o2r` from your own ROM, like any 2S2H. You can also copy the
   `mm.o2r` you already have into the folder.
3. Put your mods in **this** install's `mods/` folder, and point the extension's **2S2H mods folder** setting there.
   To bring your progress along, copy your `saves/` folder over.

It works with OpenGL, DirectX 11 (Windows) and Metal (macOS). DirectX 11 and Metal haven't been tested on real Windows
and Mac computers yet: if you see broken graphics or a crash there, switch to OpenGL in 2S2H's graphics settings and
please report it. The source code is on the `caspers-artist-hub` branch of
[proxicasper/2ship2harkinian](https://github.com/proxicasper/2ship2harkinian/tree/caspers-artist-hub).

## Materials

Materials work the way they do in most game engines, so what you learn here carries over to Unity, Unreal or Godot.
Use one **Principled BSDF** per material and connect images to it; the game then lights it like everything else.

| Principled BSDF input | What to connect |
|---|---|
| **Base Color** | An image. On a game material, your own image replaces the game's texture |
| **Normal** | A normal map image, through a **Normal Map** node (its Strength works too) |
| **Metallic** | A slider or a grey image |
| **Roughness** | A slider or a grey image |
| **Emission Color** and **Strength** | A colour or an image: the parts that glow, on black |

**Ambient occlusion** has no input in Blender: name its image node `Occlusion`, or use the glTF Material Output group. A
packed image with occlusion, roughness and metallic in red, green and blue (often called an ORM map) works through a
**Separate Color** node.

The maps need the [Artist Hub build](#the-artist-hub-build-of-2s2h). In a normal 2S2H, players see the plain textures
instead.

**Procedural textures, colour nodes and toon shaders** only exist inside Blender. Game engines can't run them, so bake
them to an image first: in **Render Properties**, choose **Cycles**, then use **Bake**. The export tells you which
materials have nodes like that and exports everything else.

**Good to know:**

- The lighting always comes from the game. Lights, shadows and cel shading from Blender aren't exported; the Artist Hub
  build has its own cel shading and shadows that treat every object the same.
- Materials that share one game texture share one look, because the game finds a material by its texture. To give one
  object its own look, give it a new material.
- A new material doesn't need an image: a plain Base Color works too.
- Move or scale a texture by changing the mesh's UVs, not with a Mapping node.
- See-through parts come from the Base Color image's own transparency.

### Painting normal maps

Connect your own normal map as you would anywhere in Blender (Image Texture, Normal Map, Principled BSDF), or let the
hub start one for you: select a part of the model, pick the material, then click **Add Normal Map** in the sidebar's
**Textures** box. A flat `<texture>_nrm.png` appears next to the colour texture. Paint it, then click **Reload
Textures**. It can be any size.

Normal maps show up on surfaces the game lights itself: characters, most objects, and much of the scenery (Clock Town,
for example). Some areas (Woodfall Temple, Snowhead Temple, Great Bay Coast, fairy fountains, ...) have their lighting
baked into the model, so normal maps don't change them; the button tells you when a material is like that.

Blender reads normal maps **OpenGL-style** (green means "facing up"). Maps from DirectX-style tools have green inverted;
turn on **Flip Normal Maps (DirectX)** when exporting them. If raised details look sunken in the game, try that too.

### Metallic, roughness and emission

- **Metallic:** 0 for cloth, skin, leather and wood, 1 for metal. In-between values rarely look right, except where
  metal is rusty or dirty.
- **Roughness:** how blurry reflections are. 1 is matte, 0 is a mirror. Polished metal is around 0.2, leather around 0.4.
- **Emission:** light the surface gives off by itself. Colours can't get brighter than white.

Blender starts every material at a roughness of 0.5. The hub leaves that alone until you change Metallic or Roughness.

To paint them, click **Add Material Map** in the **Textures** box, then the brush next to a setting. It makes an image
next to the texture. For metallic, roughness and occlusion, white is 1 and black is 0. For occlusion, make folds and
gaps dark. For emission, paint what glows in its own colour on black. If you connect your own metallic, roughness or
occlusion images, set their colour space to **Non-Color**.

In the game, **Artist Hub → Shading** has a **Mod Materials** switch and a **Shine** slider. With **Cel Shading** on,
reflections turn into crisp, drawn shapes.

## Sharing mods

To share a mod, send the `.o2r` from your project's `output/` folder; players put it in their `mods/` folder.
Exported `.o2r` files contain data derived from the game (edited meshes and the original data around them). Share
your own work responsibly, and never share `mm.o2r` or ROMs.

## How this was made

This extension was written by proxicasper with extensive help from an AI assistant (Claude), which wrote most of the
code and documentation under proxicasper's direction and testing. If something is confusing or broken, please open an
issue; see [CONTRIBUTING.md](CONTRIBUTING.md).

## License

GPL-2.0-or-later.
