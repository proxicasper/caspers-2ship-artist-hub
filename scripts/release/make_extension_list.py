"""Write the list Blender reads to find new versions of the extension.

    python3 scripts/release/make_extension_list.py <ship_scene_modder-X.Y.Z.zip>

Run it for every release with the zip that goes on the release page, then push
`blender-repo/index.json` once the release is out: Blender downloads the zip from there
and refuses it if it isn't exactly the same file.
"""
import argparse
import hashlib
import json
import tomllib
import zipfile
from pathlib import Path

RELEASES = "https://github.com/proxicasper/caspers-2ship-artist-hub/releases/download"
LIST_FILE = Path(__file__).resolve().parents[2] / "blender-repo" / "index.json"

# What Blender wants to know from the extension's own manifest.
COPIED = ("schema_version", "id", "name", "tagline", "version", "type", "maintainer", "license",
          "blender_version_min", "website", "permissions", "tags")


def entry_for(archive: Path, releases: str) -> dict:
    """The extension's entry in the list, from its zip."""
    with zipfile.ZipFile(archive) as contents:
        manifest = tomllib.loads(contents.read("blender_manifest.toml").decode())
    data = archive.read_bytes()
    return {
        **{key: manifest[key] for key in COPIED if key in manifest},
        "archive_url": f"{releases}/v{manifest['version']}/{archive.name}",
        "archive_size": len(data),
        "archive_hash": "sha256:" + hashlib.sha256(data).hexdigest(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archive", type=Path, help="the extension's zip")
    parser.add_argument("--releases", default=RELEASES, help="where the releases are, for trying it out")
    parser.add_argument("--output", type=Path, default=LIST_FILE)
    options = parser.parse_args()

    entry = entry_for(options.archive, options.releases)
    listing = {"version": "v1", "blocklist": [], "data": [entry]}
    options.output.parent.mkdir(parents=True, exist_ok=True)
    options.output.write_text(json.dumps(listing, indent=2) + "\n")
    print(f"{options.output}: {entry['id']} {entry['version']}")


if __name__ == "__main__":
    main()
