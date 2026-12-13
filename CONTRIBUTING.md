# Contributing

Thanks for wanting to help! This extension was built by one person with a lot of help from AI, so it surely has rough
edges, and every bug report, question and fix is welcome. There's no wrong way to start: if you're unsure about
something, open an issue and ask.

Not a fan of GitHub? There will also be a thread for Casper's Artist Hub in the
[official 2 Ship 2 Harkinian Discord server](https://discord.com/invite/sxrPyuh697), where you can report problems, ask questions and
share what you've made.

## Reporting a problem

Helpful things to include, if you can:

- What you were trying to do, and what happened instead.
- Your Blender version and operating system.
- Which asset you imported (the name from the asset list, for example `Character | object_link_child`).
- Any message the extension showed. Blender's *Window → Toggle System Console* (or the terminal you started Blender
  from) often has more detail.
- A screenshot, if it's something you can see.

Don't worry if you can't provide all of it. Please don't attach `mm.o2r`, ROMs or mod archives containing game data.

## Do you have a Mac?

Then you could help a lot. The Artist Hub build of 2S2H draws through Metal on macOS. GitHub's computers can build that
version for free, but nobody has been able to play it and look at it yet: this project was made without a Mac.

If you'd like to try, these are the most useful things, and even one of them is a real help:

- Start the Mac build and tell us whether it opens and plays.
- Turn on a few things under **Artist Hub** (Bloom, Godlight and Cel Shading are good ones) and share a screenshot,
  whether it looks right or wrong. Both tell us something.
- If something breaks, note your Mac model and macOS version, and attach `logs/Artist Hub.log`.

And if you know Metal, or would like to learn it, you're very welcome to take a piece of it on. The shaders are in the
[engine repository](https://github.com/proxicasper/2ship2harkinian/tree/caspers-artist-hub), and questions are always
fine. Until then, a feature that doesn't work on Metal simply stays off there, and everything else keeps working. Thank you!

Windows players can help in the same way with DirectX 11.

## Suggesting features

Ideas are welcome as issues. It helps to describe what you want to make (a model, a texture, a scene edit) rather than
only the feature, since there may be another way to get there.

The [roadmap](ROADMAP.md) lists what's already planned, so it's worth a look first. Picking up something from it is
very welcome too.

## Sending changes

1. Fork the repository and make your change on a branch.
2. Run the tests from the repository root:

   ```sh
   python3 -m unittest ship_scene_modder.tests.test_reference_pipeline
   ```

   The code in `ship_scene_modder/core/` is plain Python with no Blender dependency, so most of it can be tested
   without Blender.
3. If your change affects what happens in Blender or in the game, a sentence on how you checked it is plenty.
4. Open a pull request describing what changed and why. Small, focused pull requests are easiest to review, but
   don't let that stop you from sending something bigger; we can work through it together.

Using AI tools to write code is completely fine here; this project's code was made that way. Mentioning it in your pull
request helps reviewers know what to look at more closely. Art is a different story:

## Art made by people

This project is for artists, and what makes it exciting is seeing what *you* come up with. So there's one friendly
request: please keep AI-generated images and audio out of it. They can't be accepted into the project, and we'd kindly
ask you not to post them in the Discord thread either. Code is the one exception.

Please don't let that make you shy about your own work! It doesn't have to be polished or finished. A wobbly first
texture, a lopsided model or a half-done experiment is very welcome, and we'd love to see it.

## A note on game data

Please don't commit anything taken from the game: no ROMs, `.o2r` archives, extracted textures or models. Tests use
small hand-made stand-ins instead (see `ship_scene_modder/tests/`).

## Be kind

Everyone here is a volunteer, and many people are new to modding or to programming. Please be patient and friendly in
issues and reviews.
