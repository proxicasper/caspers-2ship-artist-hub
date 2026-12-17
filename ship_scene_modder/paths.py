"""Where the extension reads the game from and writes mods to.

* The game archive (``mm.o2r``) and the 2S2H ``mods`` folder are chosen once in
  the extension's preferences and shared by every .blend file.
* A mod project is a folder holding the .blend and its working folders::

      MyMod/
      ├── MyMod.blend
      ├── textures/   game textures exported for painting
      ├── images/     images made for the mod, such as normal maps
      └── output/     exported .o2r archives
"""

from pathlib import Path
from typing import Optional

import bpy

PACKAGE = __package__
PROJECT_FOLDERS = ("textures", "images", "output")
PROTECTED_ARCHIVES = {"mm.o2r", "2ship.o2r"}


def preferences(context=None):
    context = context or bpy.context
    addon = context.preferences.addons.get(PACKAGE)
    return getattr(addon, "preferences", None)


def resolve(value: str) -> Optional[Path]:
    if not value or not value.strip():
        return None
    return Path(bpy.path.abspath(value.strip())).expanduser()


def game_archive(context) -> Optional[Path]:
    """The base ``mm.o2r``: the preference, else the scene's own setting."""
    prefs = preferences(context)
    value = getattr(prefs, "game_archive", "") if prefs is not None else ""
    if not value:
        value = context.scene.ship_scene_modder.base_o2r
    return resolve(value)


def mods_folder(context) -> Optional[Path]:
    """The 2S2H ``mods`` folder: the preference, else ``mods`` next to mm.o2r."""
    prefs = preferences(context)
    chosen = resolve(getattr(prefs, "mods_folder", "")) if prefs is not None else None
    if chosen is not None:
        return chosen
    archive = game_archive(context)
    if archive is None:
        return None
    candidate = archive.parent / "mods"
    return candidate if candidate.is_dir() else None


def project_folder() -> Optional[Path]:
    """The folder of the saved .blend, or None if it has not been saved."""
    return Path(bpy.data.filepath).parent if bpy.data.filepath else None


def project_subfolder(name: str) -> Optional[Path]:
    project = project_folder()
    return project / name if project is not None else None


def output_archive(context) -> Optional[Path]:
    """The chosen folder and file name; the project's ``output`` folder and the
    .blend's name fill in whichever is left empty. ``.o2r`` is added to the name."""
    settings = context.scene.ship_scene_modder
    folder = resolve(settings.output_o2r)
    name = settings.output_name.strip()
    if folder is not None and folder.suffix.lower() == ".o2r":
        # Older files kept a whole file path here.
        name = name or folder.name
        folder = folder.parent
    if folder is None:
        project = project_folder()
        if project is None:
            return None
        folder = project / "output"
    if not name:
        if not bpy.data.filepath:
            return None
        name = Path(bpy.data.filepath).stem
    if not name.lower().endswith(".o2r"):
        name += ".o2r"
    return folder / name


__all__ = [
    "PACKAGE",
    "PROJECT_FOLDERS",
    "PROTECTED_ARCHIVES",
    "game_archive",
    "mods_folder",
    "output_archive",
    "preferences",
    "project_folder",
    "project_subfolder",
    "resolve",
]
