# Contributing

Thanks for wanting to help! This extension was built by one person with a lot of help from AI, so it surely has rough
edges, and every bug report, question and fix is welcome. There's no wrong way to start: if you're unsure about
something, open an issue and ask.

## Reporting a problem

Helpful things to include, if you can:

- What you were trying to do, and what happened instead.
- Your Blender version and operating system.
- Which asset you imported (the name from the asset list, for example `Character | object_link_child`).
- Any message the extension showed. Blender's *Window → Toggle System Console* (or the terminal you started Blender
  from) often has more detail.
- A screenshot, if it's something you can see.

Don't worry if you can't provide all of it. Please don't attach `mm.o2r`, ROMs or mod archives containing game data.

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

Using AI tools is completely fine here; this project was made that way. Mentioning it in your pull request helps
reviewers know what to look at more closely.

## A note on game data

Please don't commit anything taken from the game: no ROMs, `.o2r` archives, extracted textures or models. Tests use
small hand-made stand-ins instead (see `ship_scene_modder/tests/`).

## Be kind

Everyone here is a volunteer, and many people are new to modding or to programming. Please be patient and friendly in
issues and reviews.
