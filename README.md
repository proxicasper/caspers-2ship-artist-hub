# Casper's 2Ship Artist Hub

A Blender extension for editing *The Legend of Zelda: Majora's Mask* as played in
[2 Ship 2 Harkinian](https://github.com/2ship2harkinian/2ship2harkinian) (2S2H): import scenes, objects and
characters straight from your own `mm.o2r`, edit them in Blender, and export a mod archive (`.o2r`) that the game
loads from its `mods/` folder.

**Ready to make something?** The [instructions](INSTRUCTIONS.md) cover every kind of mod, step by step.

Made by proxicasper. Built with a lot of help from AI (Claude); see [How this was made](#11-how-this-was-made).

> **You need your own copy of the game.** 2S2H builds `mm.o2r` from your own ROM. This extension reads that file and
> never includes or downloads any game data.

> **Beta (0.2).** Developed and tested on Linux with Blender 5.3. Windows, macOS and Blender 4.2 should work but
> haven't been tested yet; please report anything that breaks.

*This is a fan-made community tool. It is not affiliated with or endorsed by Nintendo or the 2 Ship 2 Harkinian
team. The Legend of Zelda and Majora's Mask are trademarks of Nintendo.*

---

## Contents

1. [Why it exists](#1-why-it-exists)
2. [What it looks like](#2-what-it-looks-like)
3. [What it can do](#3-what-it-can-do)
4. [Requirements](#4-requirements)
5. [Installing](#5-installing)
6. [Do I need to patch my game?](#6-do-i-need-to-patch-my-game)
7. [Quick start](#7-quick-start)
8. [The Artist Hub build of 2S2H](#8-the-artist-hub-build-of-2s2h)
9. [Sharing mods](#9-sharing-mods)
10. [Credits](#10-credits)
11. [How this was made](#11-how-this-was-made)
12. [License](#12-license)

## 1. Why it exists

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

## 2. What it looks like

The same game and the same models, with the optional effects of the
[Artist Hub build](#8-the-artist-hub-build-of-2s2h) turned on. All of it happens live, in the game.

**Painted grass that sways in the wind and bends as Link runs through it.**

<img src="docs/images/painted-grass.webp" alt="Link stands in tall grass on Romani Ranch, then runs off through it as it sways in the wind" width="800">

| | |
|---|---|
| <img src="docs/images/water.webp" alt="Link swims in a clear blue-green sea while the waves on it change" width="400"><br>Better water, with waves you can adjust | <img src="docs/images/swim-dash.webp" alt="Link dashes through the water, seen from above" width="400"><br>Swim dash |
| <img src="docs/images/photo-mode.webp" alt="The camera circles Link in the grass, with the distance out of focus" width="400"><br>Photo mode, with depth of field and video recording | <img src="docs/images/colour-mixer.webp" alt="Sliders in the menu turn the grass bright green, then orange" width="400"><br>Colour mixer |
| <img src="docs/images/artist-views.webp" alt="The same field with lighting only, then surface directions as colours, then wireframe" width="400"><br>Artist views: lighting only, normals and wireframe | |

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

---

## 3. What it can do

The [instructions](INSTRUCTIONS.md) explain how to make each of these, step by step, with
[a table of the game's limits and what the Artist Hub adds](INSTRUCTIONS.md#1-what-you-can-make-and-the-limits).

- **[Characters](INSTRUCTIONS.md#3-characters):** reshape them, change their proportions, edit Link's equipment, masks and
  held items, and add moving parts such as a tail. Animations keep working.
- **[Animations](INSTRUCTIONS.md#4-animations):** load the game's own, change them in Blender and put them back.
- **[Textures and materials](INSTRUCTIONS.md#5-textures-and-materials):** paint in any app at any resolution, use your own
  images, make hair cards, and add normal, metallic, roughness, occlusion and emission maps.
- **[Scenes](INSTRUCTIONS.md#6-scenes):** edit scenery and where Link can walk, shape the water, and move the game's plants,
  rocks and people.
- **[Painted grass](INSTRUCTIONS.md#7-painted-grass):** paint fields of your own plants that sway in the wind, with your own
  sounds.
- **[HUD, fonts and title cards](INSTRUCTIONS.md#8-hud-fonts-and-title-cards):** swap in your own.

## 4. Requirements

- Blender **4.2 or newer** (developed and tested on 5.3; 4.2 itself has not been tested yet).
- 2 Ship 2 Harkinian with an `mm.o2r` built from your ROM.

## 5. Installing

1. Download `ship_scene_modder-<version>.zip` from the [Releases page](https://github.com/proxicasper/caspers-2ship-artist-hub/releases). Don't unzip it.
2. In Blender, open **Edit → Preferences → Get Extensions**, open the menu in the top-right corner, choose
   **Install from Disk…**, and pick that `.zip`.
3. Still in Preferences, expand the extension and set **Game archive (mm.o2r)** to the `mm.o2r` in your 2S2H
   folder. You only do this once; every project uses it. The **2S2H mods folder** is found automatically when it sits
   next to `mm.o2r`; if it isn't found, choose it there too.
4. In the 3D Viewport, press **N** and open the **2Ship Artist Hub** tab.

### Let Blender tell you about new versions

Optional. Blender can check for new versions of the extension and update it for you, so you don't have to download the
`.zip` by hand each time:

1. If you installed it from a `.zip` before, uninstall that copy first, or you'll have it twice. Your projects aren't
   touched, but you'll set **Game archive (mm.o2r)** once more afterwards.
2. In **Edit → Preferences → Get Extensions**, open **Repositories** at the top right, press **+** and choose
   **Add Remote Repository…**.
3. Paste this address, tick **Check for Updates on Startup**, and press **Create**:

   ```
   https://raw.githubusercontent.com/proxicasper/caspers-2ship-artist-hub/main/blender-repo/index.json
   ```

4. If Blender asks, choose **Allow Online Access**.
5. Search for **Casper's 2Ship Artist Hub** in Get Extensions and press **Install**.

When a new version is out, an **Update** button appears beside it there.

## 6. Do I need to patch my game?

**No.** Scene, collision and character mods use the same resource format as any other 2S2H mod and work with a normal
2S2H install: put the `.o2r` in `mods/` and start the game.

The exceptions are **material maps** (normal, metallic, roughness, occlusion and emission), **new moving bones**, **blended vertices**, **painted grass** and **water shapes**. They need the
[Artist Hub build](#8-the-artist-hub-build-of-2s2h); a normal 2S2H loads the mod and leaves them out.

### Which systems does it work on?

- **The extension** is plain Python inside Blender, so it should run on Windows, macOS and Linux. So far it has only
  been tested on Linux.
- **The mods it makes** (scenes, collision, characters, textures) work with every 2S2H graphics backend: OpenGL,
  DirectX 11 and Metal. Most mods use the same resources on every system.
- **The Artist Hub build of 2S2H** is made for Windows, macOS and Linux. OpenGL is tested on Linux; DirectX 11
  (Windows) and Metal (macOS) still need testers.

## 7. Quick start

1. Click **New Project...**, then **Scan .o2r**, and pick something from the list.
2. Import it and change something.
3. Click **Export Mod (.o2r)** and start the game.

Then follow the [instructions](INSTRUCTIONS.md#2-getting-started) for the details, from project folders to each kind of mod.

## 8. The Artist Hub build of 2S2H

An optional, complete 2S2H that can show things the standard one can't: material maps, new moving bones
and smoothly blended joints from your mods. It also adds an **Artist Hub** menu with:

- **Light & Shadow:** godlight (real shadows from the sun, the moon and the nearest lamp, plus sunbeams; needs
  anti-aliasing off), bloom, ambient occlusion and cel shading.
- **Environment:** painted grass, better water, distance haze and a modern sky.
- **Colour:** presets, light and colour sliders, and a colour mixer.
- **Custom HUD:** the buttons of the controller you're using, in a plain modern look, and your own HUD pictures.
- **Controls:** modern controls, and quick item switching without opening the pause menu.
- **Fonts:** your own fonts for title cards and dialogue, and your own title card banners.
- **Photo Mode:** stop the world, fly the camera, and take photos and videos.
- **Fine Tuning and Other:** how shiny mod materials are, views for finding problems, and reloading your mods while you play.
- **Problem Log:** if the game stutters, `logs/Artist Hub.log` says when, where and why. It stays on your computer; please
  attach it when you report a problem. Playing in full screen is often smoother than in a window.

The first start after an update shows a loading bar for a few seconds while your graphics card gets its shaders ready.
Things the Artist Hub adds to the menu have a red **NEW** badge until you've opened them.

Effects are off until you turn them on. The painted grass on Romani Ranch shows from the start; you can switch it off on
the **Environment** page.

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

## 9. Sharing mods

To share a mod, send the `.o2r` from your project's `output/` folder; players put it in their `mods/` folder.
Exported `.o2r` files contain data derived from the game (edited meshes and the original data around them). Share
your own work responsibly, and never share `mm.o2r` or ROMs.

## 10. Credits

Fonts in the game build:

- **Hylia Serif** (scene title cards) by [Artsy Omni](https://artsyomni.com/hyliaserif). A free fan-made font, included
  here unchanged and free of charge. It may not be distributed for profit, so please don't sell a build that has it.
- **[Mona Sans](https://github.com/github/mona-sans)** (menus and button badges) by the Mona Sans Project Authors, SIL
  Open Font License 1.1.
- **[Linux Biolinum](https://sourceforge.net/projects/linuxlibertine/)** (save page title) by Philipp H. Poll and the
  Libertine Open Fonts Project, SIL Open Font License 1.1.
- **[Patrick Hand](https://github.com/google/fonts/tree/main/ofl/patrickhand)** (button words with an HD texture pack)
  by Patrick Wagesreiter, SIL Open Font License 1.1.
- **[Liberation Mono](https://github.com/liberationfonts/liberation-fonts)** (code and numbers that line up) by Red Hat
  and Google, SIL Open Font License 1.1.
- **[Press Start 2P](https://github.com/google/fonts/tree/main/ofl/pressstart2p)** (overlay text) by the Press Start 2P
  Project Authors, SIL Open Font License 1.1.

Controller drawings (button pictures and the controls page), in the game build. All of them were changed: only the
outlines are left, filled white.

- **PlayStation 4 and 5:** "Dualshock 4" and "Duality" by Simone Sciacovelli, Creative Commons, from
  [SVG Find](https://www.svgfind.com/page/licensing). The changed drawings stay under the same licence.
- **PlayStation 3, Switch Pro Controller and Joy-Cons:** from [SVG Find](https://www.svgfind.com/page/licensing).
- **Xbox and Nintendo 64:** from [SVG Repo](https://www.svgrepo.com/page/licensing/), SVG Repo License.
- **Generic controller:** by OpenClipart-Vectors, from
  [Pixabay](https://pixabay.com/vectors/controller-pad-video-game-1294077/), Pixabay Content License.

Painted grass on Romani Ranch, in the game build:

- **Plants and pictures** by proxicasper.
- **Sounds** edited by proxicasper from [Pixabay](https://pixabay.com/sound-effects/) recordings by farshad_hamzavi (419782) and
  freesound_community (14570 and 6237).

## 11. How this was made

This extension was written by proxicasper with extensive help from an AI assistant (Claude), which wrote most of the
code and documentation under proxicasper's direction and testing. If something is confusing or broken, please open an
issue; see [CONTRIBUTING.md](CONTRIBUTING.md).

## 12. License

GPL-2.0-or-later.
