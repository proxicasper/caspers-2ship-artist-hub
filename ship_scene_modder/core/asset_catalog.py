"""Discover importable scene, room, object, and display-list targets in an .o2r archive."""

import re
import zipfile
from pathlib import Path
from typing import Dict, List

from .character_parts import root_display_lists


_ROOM_PATTERN = re.compile(r"_room_([0-9]+)")
_CATALOG_PATH = None
_CATALOG_SIGNATURE = None
_CATALOG_RECORDS = []
_HEADER_PEEK = 0x42
_VERTEX_TAG = b"RRAO"
_DISPLAY_LIST_TAG = b"TLDO"
_SKELETON_TAG = b"LKSO"
_SUPPORTED_SKELETON_TYPES = (0, 1)
_SUPPORTED_LIMB_TYPES = (1, 2)


def _root_display_lists(archive, names):
    return root_display_lists(names, archive.read) or list(names)


def _resource_tag(archive, name):
    with archive.open(name) as handle:
        header = handle.read(_HEADER_PEEK)
    if len(header) < 8:
        return b"", header
    return header[4:8], header


def scan_archive_assets(archive_path: str | Path) -> List[Dict[str, object]]:
    """``scan_steps`` at once."""
    steps = scan_steps(archive_path)
    while True:
        try:
            next(steps)
        except StopIteration as done:
            return done.value


def scan_steps(archive_path: str | Path):
    """Return full scene/object, character, room, and uncalled display-list targets.

    Resources are classified by their OTR type tag rather than their file name,
    so object display lists such as ``gLinkDekuHeadDL`` are found, and every
    skeleton (``LKSO``) becomes its own character entry. Yields how much is done (0..1).
    """
    groups = {}
    with zipfile.ZipFile(archive_path, "r") as archive:
        names = archive.namelist()
        for index, name in enumerate(names):
            if index % 2000 == 0:
                yield 0.7 * index / len(names)
            parts = name.split("/")
            if len(parts) < 3:
                continue
            if parts[0] == "scenes" and len(parts) >= 4 and parts[1] == "nonmq":
                scope, group = "scenes/nonmq", parts[2]
            elif parts[0] == "objects":
                scope, group = "objects", parts[1]
            else:
                continue
            key = (scope, group)
            entry = groups.setdefault(
                key,
                {
                    "scope": scope,
                    "group": group,
                    "has_vertices": False,
                    "display_lists": [],
                    "skeletons": [],
                },
            )
            tag, header = _resource_tag(archive, name)
            basename = parts[-1]
            # Untagged resources (hand-built archives) fall back to name matching.
            untagged = not tag.isalpha()
            if tag == _VERTEX_TAG or (untagged and "Vtx_" in basename):
                entry["has_vertices"] = True
            elif (
                tag == _DISPLAY_LIST_TAG or (untagged and "DL_" in basename)
            ) and not name.endswith("Mtx_000000"):
                entry["display_lists"].append(name)
            elif tag == _SKELETON_TAG:
                skeleton_type = header[0x40] if len(header) > 0x40 else -1
                limb_type = header[0x41] if len(header) > 0x41 else -1
                entry["skeletons"].append((
                    name,
                    (skeleton_type in _SUPPORTED_SKELETON_TYPES
                     and limb_type in _SUPPORTED_LIMB_TYPES)
                    # Skin skeletons (Epona).
                    or (skeleton_type == 0 and limb_type == 3),
                ))

        records = []
        character_records = []
        room_roots = []
        mesh_roots = []
        for index, ((scope, group), entry) in enumerate(sorted(groups.items())):
            if index % 50 == 0:
                yield 0.7 + 0.3 * index / len(groups)
            display_lists = sorted(entry["display_lists"])
            if not entry["has_vertices"] or not display_lists:
                continue
            roots = _root_display_lists(archive, display_lists)
            kind = "scene" if scope == "scenes/nonmq" else "object"
            skeletons = sorted(entry["skeletons"])
            # A rigged object is listed as a Character only (even when its skeleton type is
            # unsupported): importing it as a static object would pile every limb at the
            # origin. Its single meshes stay under Mesh.
            if kind == "scene" or not skeletons:
                records.append({
                    "kind": kind,
                    "scope": scope,
                    "group": group,
                    "display_lists": roots,
                    "target_label": "",
                    "label": f"{kind.title()} | {group}",
                })

            for skeleton_path, supported in skeletons:
                skeleton_name = skeleton_path.rsplit("/", 1)[-1]
                label = f"Character | {group}"
                if len(skeletons) > 1:
                    label += f" / {skeleton_name}"
                if not supported:
                    label += " (curve limbs, unsupported)"
                character_records.append({
                    "kind": "character",
                    "scope": scope,
                    "group": group,
                    "display_lists": [],
                    "target_label": skeleton_path,
                    "label": label,
                })

            by_room = {}
            for root in roots:
                match = _ROOM_PATTERN.search(root.rsplit("/", 1)[-1])
                if match:
                    room = f"room_{match.group(1)}"
                    by_room.setdefault(room, []).append(root)
                mesh_roots.append((scope, group, root))
            for room, room_display_lists in sorted(by_room.items()):
                room_roots.append({
                    "kind": "room",
                    "scope": scope,
                    "group": group,
                    "display_lists": room_display_lists,
                    "target_label": room,
                    "label": f"Room | {group} / {room}",
                })

        records.extend(character_records)
        records.extend(room_roots)
        for scope, group, root in mesh_roots:
            records.append({
                "kind": "mesh",
                "scope": scope,
                "group": group,
                "display_lists": [root],
                "target_label": root,
                "label": f"Mesh | {group} / {root.rsplit('/', 1)[-1]}",
            })
        for index, record in enumerate(records):
            record["id"] = f"asset_{index:06d}"
        return records


def cache_asset_catalog(archive_path: str | Path, records: List[Dict[str, object]]) -> None:
    global _CATALOG_PATH, _CATALOG_SIGNATURE, _CATALOG_RECORDS
    path = Path(archive_path).expanduser().resolve()
    stat = path.stat()
    _CATALOG_PATH = str(path)
    _CATALOG_SIGNATURE = (stat.st_mtime_ns, stat.st_size)
    _CATALOG_RECORDS = records


def get_cached_asset_catalog(archive_path: str | Path) -> List[Dict[str, object]]:
    if not archive_path:
        return []
    path = Path(archive_path).expanduser().resolve()
    if str(path) != _CATALOG_PATH:
        return []
    try:
        stat = path.stat()
    except OSError:
        return []
    if not path.is_file():
        return []
    if (stat.st_mtime_ns, stat.st_size) != _CATALOG_SIGNATURE:
        return []
    return _CATALOG_RECORDS


__all__ = ["cache_asset_catalog", "get_cached_asset_catalog", "scan_archive_assets"]
