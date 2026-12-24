# Instructions

How to make each kind of mod with Casper's 2Ship Artist Hub, what the game limits, and what the Artist Hub adds.
New here? Start with the [README](README.md) to see what this is and to install it, then come back.

*This guide follows the newest version of the code, so a few things in it may not be in the release you downloaded yet.*

## Contents

- **[1. What you can make, and the limits](#1-what-you-can-make-and-the-limits)**
- **[2. Getting started](#2-getting-started)**
  - [2.1 Project folders](#21-project-folders)
  - [2.2 From import to game](#22-from-import-to-game)
  - [2.3 The mods folder](#23-the-mods-folder)
  - [2.4 Seeing changes without a restart](#24-seeing-changes-without-a-restart)
- **[3. Characters](#3-characters)**
  - [3.1 Shape and bones](#31-shape-and-bones)
  - [3.2 Faces and expressions](#32-faces-and-expressions)
  - [3.3 Equipment, masks and held items](#33-equipment-masks-and-held-items)
  - [3.4 New moving bones](#34-new-moving-bones)
  - [3.5 Epona](#35-epona)
- **[4. Animations](#4-animations)**
  - [4.1 Editing animations](#41-editing-animations)
  - [4.2 Unused animations](#42-unused-animations)
- **[5. Textures and materials](#5-textures-and-materials)**
  - [5.1 Painting the game's textures](#51-painting-the-games-textures)
  - [5.2 Brand-new materials](#52-brand-new-materials)
  - [5.3 Hair cards, leaves and lace](#53-hair-cards-leaves-and-lace)
  - [5.4 Material maps](#54-material-maps)
  - [5.5 Painting normal maps](#55-painting-normal-maps)
  - [5.6 Metallic, roughness and emission](#56-metallic-roughness-and-emission)
- **[6. Scenes](#6-scenes)**
  - [6.1 Scenery](#61-scenery)
  - [6.2 Collision: where Link can walk](#62-collision-where-link-can-walk)
  - [6.3 Water](#63-water)
  - [6.4 Game objects](#64-game-objects)
- **[7. Painted grass](#7-painted-grass)**
  - [7.1 Making a field](#71-making-a-field)
  - [7.2 Far away](#72-far-away)
  - [7.3 Sounds](#73-sounds)
  - [7.4 Sharing grass without the game's ground](#74-sharing-grass-without-the-games-ground)
  - [7.5 The built-in field](#75-the-built-in-field)
- **[8. HUD, fonts and title cards](#8-hud-fonts-and-title-cards)**
- **[9. Sharing your mod](#9-sharing-your-mod)**
- **[10. Not possible yet](#10-not-possible-yet)**

## 1. What you can make, and the limits

*Majora's Mask* came out in 2000 for a console with very little memory, and many of its limits are built into how the
game works. This table shows them next to what you can do now.

- **Any 2S2H** means your mod works in a normal 2 Ship 2 Harkinian.
- **Artist Hub build** means players need the [Artist Hub build](README.md#8-the-artist-hub-build-of-2s2h) to see it. In a
  normal 2S2H the rest of your mod still works, and that part is left out.

| What | The original game | Any 2S2H | Artist Hub build adds | How |
|---|---|---|---|---|
| **Character shape** | Low-poly models | Reshape, add or delete geometry | | [3.1](#31-shape-and-bones) |
| **Bones** | A fixed set per character | Longer or shorter bones, hips at any height | New bones that move: tails, ears | [3.4](#34-new-moving-bones) |
| **Joints** | Each vertex follows one bone, so joints crease | The same | Vertices blended between two bones, for smooth joints | [3.1](#31-shape-and-bones) |
| **Animations** | A turn per bone, and only the root moves | Edit or replace any of them, longer or shorter | A swim dash, in an unused animation | [4](#4-animations) |
| **Textures** | Tiny, often with 16 colours | Any size with the same proportions, full colour | Your changes show while the game runs | [5.1](#51-painting-the-games-textures) |
| **New images** | Only the game's own | Your own on characters, scenes and objects | | [5.2](#52-brand-new-materials) |
| **See-through edges** | Mostly hard cut-outs | Hair cards with soft, faded edges | | [5.3](#53-hair-cards-leaves-and-lace) |
| **Materials** | Texture and simple light, worked out per vertex | The same | Normal, metallic, roughness, occlusion and emission maps | [5.4](#54-material-maps) |
| **Scenery** | Fixed | Move, add or delete geometry | | [6.1](#61-scenery) |
| **Collision** | Up to 8,191 vertices per scene | Edit it, or let it follow your scenery; the same limit | | [6.2](#62-collision-where-link-can-walk) |
| **Water** | A flat, moving texture | The same | Depth, ripples, reflections and foam, in a shape you draw | [6.3](#63-water) |
| **Plants, rocks, people** | Fixed places | Move them | | [6.4](#64-game-objects) |
| **Grass** | A few cuttable patches | The same | Fields of your own plants, with wind and sounds | [7](#7-painted-grass) |
| **HUD and fonts** | Fixed pictures and letters | | Your own HUD pictures, fonts and title card banners | [8](#8-hud-fonts-and-title-cards) |

Good to keep in mind:

- **More detail costs speed.** The Artist Hub sets no triangle budget for models, but everything you add has to be drawn.
  If the game gets slow, simplify what is small or far away first.
- **You replace things, you don't add to the list.** A mod takes the place of a model, texture or animation the game
  already has. The game's code decides when each one is used.
- What isn't possible yet is in [section 10](#10-not-possible-yet).

## 2. Getting started

### 2.1 Project folders

Each mod lives in its own folder. Click **New Project...** in the panel, pick where it goes and type a name, and the
extension creates:

```
MyMod/
├── MyMod.blend
├── textures/   game textures exported for painting
├── images/     images you make for the mod, and the maps that go with them
└── output/     exported .o2r files
```

### 2.2 From import to game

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
8. Start the game. Mods are read when the game starts, so restart it after exporting. The Artist Hub build can skip
   some restarts, see [2.4](#24-seeing-changes-without-a-restart).

### 2.3 The mods folder

2S2H loads `.o2r` files from `mods/` *and every folder inside it*. To set
a mod aside, move it out of `mods/` completely, or turn it off in the game under **Settings → Mod Menu**. If two
mods change the same thing (for example two Link models), only one of them shows.

**Testing a character you haven't unlocked yet:** in the game, press **F1** (or **Esc**) to open the menu bar, then
**Dev Tools → Save Editor → Popout Save Editor**, and use **Change Link's Current Form**. Switch back before saving
if you don't want to skip ahead in your playthrough.

### 2.4 Seeing changes without a restart

In the Artist Hub build, **Watch My Mods** (**Artist Hub → Other → Live Reload**) is on from the start. Export over a mod
the game already loaded, and changed textures, painted grass and water show up in the running game. Models, collision
and animations still need a restart, and so does a mod you added after starting the game. A message tells you which it
was.

**Artist Hub → Fine Tuning → Views** helps to find out why something looks the way it does: see the world as wireframe,
normals or lighting only, or see its collision.

## 3. Characters

### 3.1 Shape and bones

- **Bones can be longer or shorter.** In Edit Mode you can move any joint (for example, drag the head up for a
  longer neck, or the hands out for longer arms) and every animation follows the new proportions. Move the mesh
  along with the bone; the game shows the mesh exactly where it sits in Blender.
- **Add any helper bones you like.** Control bones, IK targets, a master bone above the root, extra bones for
  weighting: rig the character however you're used to. They aren't exported. Vertices weighted to a helper follow
  the nearest game bone above it, and animations are read from where the game bones end up, so helpers that steer
  them with constraints still work. Keep the game's own bones, though: don't delete or rename them, and keep each
  one under the same game bone (a helper in between is fine). The game's animations turn bones by their number.
- **New bones can move in the game** (tails, ears, extra joints) with the Artist Hub engine build. See
  [New moving bones](#34-new-moving-bones).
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
- **Bones without a mesh can't hold vertices.** A few bones (such as the root) draw nothing in the game and have no
  transform the mesh can use. Vertices weighted to them follow their part's own bone instead, and the export tells
  you how many.
- **Materials.** A face can switch to any material that the same part (head, hand, ...) already uses, or to a
  brand-new image of your own (see [Brand-new materials](#52-brand-new-materials)).
- **Only parts you changed are exported.** Everything else in the game stays as it was.
- **Every form shares one bone layout.** Link's forms all have the same 21 bones, because the same animations drive
  all of them. That's why Deku Link has a sword-sheath bone even though nothing is attached to it. You can still
  model something onto it.

### 3.2 Faces and expressions

- Link's eyes and mouth (and some other characters') are separate textures that the game swaps every frame:
  8 eye textures (open, half, closed, looking left/right/up/down, wincing) and 4 mouth textures (closed, half, open,
  smile).
- **All expressions share the same UVs.** Moving the eye faces' UVs moves every expression. Use *Expression Preview*
  to check them all.
- **Expressions are swapped by the game, not by your model.** Blinking, wincing and so on keep working as long as the
  eye and mouth faces keep their eye and mouth materials.

### 3.3 Equipment, masks and held items

- **Swappable parts are separate objects.** Hand, sword and shield variants live in the hidden `…_Attachments`
  collection, Link's masks in `…_Masks`, his hand-held items in `…_Items`, and the far-away low-detail meshes in `…_FarLOD`. Edit them like any other
  part.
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

### 3.4 New moving bones

Give a character parts that move on their own, such as a tail. They need the
[Artist Hub build](README.md#8-the-artist-hub-build-of-2s2h) (v0.1.2 or newer); stock 2S2H loads the mod fine but doesn't draw the new parts.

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

### 3.5 Epona

- **Epona's body follows many bones at once.** Her body is a "skin" mesh: each vertex can be weighted to several
  bones (the game uses up to five), and the export keeps all of your weights as whole percentages. Vertices you don't
  move or reweight keep the game's exact data. With the Artist Hub engine her body moves smoothly at any frame rate
  (a standard 2Ship2Harkinian updates it 20 times a second). New moving bones can't be added to her yet.

## 4. Animations

### 4.1 Editing animations

After importing a character, the **Animation** box lists the game's animations for it: hundreds for Link (idle,
running, sword attacks, items, cutscenes), and each character's own animations for other characters. Click
**Load Animation...**, type to search (for example `wait`, `run` or `kiru` for sword swings) and press **Space** to
play. It plays at 30 frames per second, the speed the game plays most animations at. The round-arrow button puts the character back in its
T-pose; the animation is kept, so you can load it again from Blender's action list.

To change an animation, edit its keyframes like any Blender animation and export with **Animations** ticked.

- **Each animation replaces one of the game's.** Under the animation, **Replaces:** shows which one; it starts as
  the one you loaded. Click it to pick another, for example to animate something from scratch and have it replace
  Link's idle. The game only plays animations it already knows, so you can't add new ones (but see [4.2](#42-unused-animations)).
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

Your mesh edits are always exported from the T-pose, so you can animate, edit and export in any order. Extreme
poses can sink slightly into the floor in Blender, because the game handles height a little differently.

### 4.2 Unused animations

About 60 of Link's animations are never played by the game: most are leftovers from *Ocarina of Time*, such as the
`link_magic_*` spell animations and the `clink_demo_*` cutscene poses. Replacing one changes nothing in the standard
game, so they're free slots for new moves the Artist Hub build is coded to play:

- **Swim dash** (with **Modern Controls**, human Link, press the jump button while swimming): plays
  `link_magic_kaze1`. The build comes with a dash; replace `link_magic_kaze1` to make your own. Without one, Link uses
  his usual swimming stroke, faster.

The animation plays once from start to end, so the dash lasts as long as your animation. Presses during a dash are
ignored; he can dash again as soon as it ends. The game moves Link forward
and plays the sound; the animation only needs the swimming motion.

## 5. Textures and materials

### 5.1 Painting the game's textures

Paint in Photoshop, Procreate or any other app. This needs a project (see [Project folders](#21-project-folders)). The
buttons are in the **Textures** box of the sidebar, which appears once something is imported.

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

### 5.2 Brand-new materials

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
- New materials can have all the maps in [Materials](#54-material-maps), normal maps included.

### 5.3 Hair cards, leaves and lace

This works on characters.

If a new material's image has see-through pixels, the game cuts them
out, and the faces show from both sides so a single flat card works. Tick the material's **Backface Culling** box
if you only want the front. Soft, faded edges work too: the game draws the solid middle first and then blends the
fade around it, the way modern games draw hair. An image with only fully solid and fully clear pixels skips the
blending.

### 5.4 Material maps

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

The maps need the [Artist Hub build](README.md#8-the-artist-hub-build-of-2s2h). In a normal 2S2H, players see the plain textures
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

### 5.5 Painting normal maps

Connect your own normal map as you would anywhere in Blender (Image Texture, Normal Map, Principled BSDF), or let the
hub start one for you: select a part of the model, pick the material, then click **Add Normal Map** in the sidebar's
**Textures** box. A flat `<texture>_nrm.png` appears next to the colour texture. Paint it, then click **Reload
Textures**. It can be any size.

Normal maps show up on surfaces the game lights itself: characters, most objects, and much of the scenery (Clock Town,
for example). Some areas (Woodfall Temple, Snowhead Temple, Great Bay Coast, fairy fountains, ...) have their lighting
baked into the model, so normal maps don't change them; the button tells you when a material is like that.

Blender reads normal maps **OpenGL-style** (green means "facing up"). Maps from DirectX-style tools have green inverted;
turn on **Flip Normal Maps (DirectX)** when exporting them. If raised details look sunken in the game, try that too.

### 5.6 Metallic, roughness and emission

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

## 6. Scenes

### 6.1 Scenery

Pick a scene and click **Import Scene + Collision**. Edit the visible model like any other mesh: move, add or delete
geometry, change UVs, or give faces [a new image](#52-brand-new-materials). You can also import a single room or a single
mesh, which is quicker if you only need a part.

- **What you see and where Link walks are two things.** After reshaping the ground, update the
  [collision](#62-collision-where-link-can-walk) too.
- **The export stops if more than half of the scene's original triangles are gone.** That protects you from exporting an
  accident. Undo the last big change, or import the scene again.
- **Large repeating textures:** a texture can only repeat so many times across one face. If the export says so, scale that
  face's UVs down or cut the face into smaller ones.
- **Lighting comes from the vertices,** so a large flat face can't have a small spot of light on it. Cut it into smaller
  faces where the light should change.

### 6.2 Collision: where Link can walk

- **Collision is separate from what you see.** It's imported into `<SCENE>_Collision`. Each colour is a surface type
  (a material named `col_type_NN`), and per-face flags are stored in the `col_flags` attribute. Editing the visible
  model doesn't change where Link can walk; edit the collision mesh for that.
- **Keep those names.** The exporter finds collision by the collection name `<SCENE>_Collision` and the surface type
  by the `col_type_NN` material number. New collision faces without one of those materials get the type of the
  nearest original face of the same kind (floor, wall or ceiling).
- **Quads are split for you** on export, and each piece keeps its face's surface type and flags.
- Collision supports up to 8,191 vertices per scene; the panel shows the count.
- **Let it follow your scenery.** Reshape the scene first, then click **Match Collision to Mesh** in the **Collision** box.
  The ground takes on your new shape where you changed it; the rest stays, including invisible walls and the ways to
  other maps. Click it again after more changes.
- **Choose what a surface is.** Select collision faces in Edit Mode and use **Change Selected Faces To**: it sets how they
  sound and what they do to Link, by name.

### 6.3 Water

Turn on **Better Water** in **Artist Hub → Environment** for seas, lakes and ponds that get darker with depth, with ripples,
reflections, sun glints and foam. It needs the Artist Hub build, and MSAA off.

To decide where that water goes, for example after reshaping a beach:

1. Import the scene and click **Make Water Shape**. It starts from the scene's own water.
2. Edit its outline like any mesh. Better Water is drawn inside it and nowhere else.
3. Export with the scene.

The export flattens the shape to the water's height, so only the outline matters. Edges beside a shore become waves by
themselves. Where Link swims is a separate part of the game's data that can't be changed yet, so keep the water
roughly where it was.

### 6.4 Game objects

Click **Show Game Objects** to see where the game puts its own things in the scene, as coloured markers:

| Colour | What |
|---|---|
| Pink | Plants |
| Blue | Trees |
| Orange | Rocks, crates and pots |
| Light blue | Fish, bugs and butterflies |
| Yellow | People and the rest |

Move a marker (**G**) and export to move that thing in the game. **Put Selected Back** returns it to the game's place.

- Things can only be moved: not turned, added or removed yet.
- Plants that grow in patches stay where they are.
- People and animals who follow a path may walk back to it, since their paths don't move.

## 7. Painted grass

Paint fields of your own grass, flowers or other small plants onto the ground. The Artist Hub build draws them, with
wind, and they bend as Link walks through.

### 7.1 Making a field

1. Model one plant as its own object. Keep it simple: it's drawn many thousands of times.
2. Select the ground, or some of its faces in Edit Mode, and click **New Grass Area** in the **Painted Grass** box.
3. Choose your model as the **Plant**. No plant comes with the extension, and an area without one exports no grass.
4. Paint each layer. Press **X** to switch between Where and Height while painting.
   - **Where:** red is thick, blue is none.
   - **Height:** red is the largest, blue is the smallest.
   - **Colour:** the colour the plants take on.
5. Set **Density**, sizes and the variation sliders. **Root Blend** fades the plants into the colour of the ground.
6. Export with the scene. If Blender gets slow, lower **Plants Shown**; the game still gets every plant.

### 7.2 Far away

Give the area a **Far Plant**: a simpler version of the same plant with as few triangles as you can. Grass that has one
reaches twice as far. The two blend into each other: far plants grow in while the real ones are still there. **Far From**
sets about where that happens (closer by when there is a lot of grass in view), and **Far Density** thins the far ones
out.

### 7.3 Sounds

Add your own sounds under **Brushing Against Link** (he runs through it) and **Rustling in the Wind**. Add a few of each and
the game varies them. Each can be up to 60 seconds long.

### 7.4 Sharing grass without the game's ground

A normal grass export holds a copy of the ground it grows on, which comes from the game. Tick **Leave Out the Game's
Ground** to export only your own work: the plants, your paint and your sounds. The game then lays it on the player's
own ground.

- It needs an Artist Hub build newer than v0.2.0. An older one shows no grass.
- It only works on ground you haven't moved or added.
- The ground's colour at the roots is one average colour instead of changing from spot to spot.

### 7.5 The built-in field

The Artist Hub build comes with painted grass on Romani Ranch, sounds included. To use your own, export grass for the
same scene (`Z2_F01`): your mod takes its place, sounds included. Grass you export without any sounds is silent, so the
built-in sounds never play on plants they weren't made for. The grass switch, the wind and the volume are in the **Artist Hub** menu.

## 8. HUD, fonts and title cards

These need the Artist Hub build, and no Blender.

- **HUD pictures:** **Artist Hub → Custom HUD → Create HUD Folder** writes every picture on the HUD and the pause screen as
  a PNG. Paint over any of them, keep the name, and the game shows your version right away. Any size works, but keep the
  proportions: a different shape gets squashed or stretched.
- **Fonts:** put a font file in the fonts folder (**Artist Hub → Title Cards → Open Fonts Folder**) and choose it for title
  cards or dialogue. Check that the font's licence allows it before you share it.
- **Title card banners:** put a picture in the banners folder on the same page and pick it as the **Title Banner**.
- **Colour:** the **Colour** page has presets, light and colour sliders and a colour mixer. Save your own look as a preset.

## 9. Sharing your mod

To share a mod, send the `.o2r` from your project's `output/` folder; players put it in their `mods/` folder.
Exported `.o2r` files contain data derived from the game (edited meshes and the original data around them). Share
your own work responsibly, and never share `mm.o2r` or ROMs.

If your mod needs the Artist Hub build for some of its parts, say so where you post it. The table in
[section 1](#1-what-you-can-make-and-the-limits) shows which parts do.

## 10. Not possible yet

What's planned is in the [roadmap](ROADMAP.md).

- Removing bones, and adding brand-new animations (you can replace existing ones, and new moves in the Artist Hub
  build use unused ones).
- New moving bones on Epona (her body is a skin mesh the game draws with its own code). Editing her mesh, weights and
  animations works.
- The two "curve" skeletons (the treasure-chest light beam and the Song of Time warp effect); they're marked
  unsupported in the list.
- Parts the game positions with their own built-in placement (such as the shield on Link's back) are shown in an
  approximate spot in Blender. They still export correctly.
- Where Link swims (collision water boxes) and camera data; both are kept unchanged from the game.
- Master Quest scene folders.
- Turning, adding or removing the game's own plants, people and things.
- Adding completely new characters, items or scenes: a mod replaces what the game already has.
- Cutscene and room cameras.
- Sounds and music, other than painted grass sounds.

---

Something unclear or missing? Please [tell us](CONTRIBUTING.md#reporting-a-problem). Back to the [README](README.md).
