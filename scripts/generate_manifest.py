import hashlib
import re
from pathlib import PurePosixPath

from model import write_json


SHA256 = re.compile(r"[0-9a-f]{64}\Z")
VERSION = re.compile(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}\Z")


def path_is_safe(value):
    return isinstance(value, str) and len(value) <= 200 and re.fullmatch(r"[A-Za-z0-9_./-]+", value) and all(
        part not in ("", ".", "..") for part in value.split("/")
    ) and not PurePosixPath(value).is_absolute()


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def validate_manifest(manifest):
    if manifest["apiVersion"] != 1 or manifest["binaryFormatVersion"] != 1:
        raise ValueError("Unsupported manifest or binary format")
    for key in ("version", "minimumClientVersion"):
        if not VERSION.fullmatch(manifest[key]):
            raise ValueError(f"Invalid {key}")
    files = manifest["files"]
    if not isinstance(files, dict) or not files or len(files) > 50000:
        raise ValueError("Invalid file list")
    for path, record in files.items():
        if (not path_is_safe(path) or not SHA256.fullmatch(record["sha256"]) or type(record["size"]) is not int
                or not 0 < record["size"] <= 950_000_000):
            raise ValueError(f"Invalid manifest file: {path}")
    required = {"stats.json", "version.json", "templates.json", "categories/index.json", "deltas/index.json", "sources.json"}
    for record in manifest["directions"].values():
        required.update((record["simple"], record["binary"], *record["shards"].values(), *record["rawShards"].values()))
        required.update(record.get("packs", {}).values())
    if not required <= files.keys():
        raise ValueError("Manifest refers to missing files")
    for delta in manifest["deltas"]:
        if (not VERSION.fullmatch(delta["from"]) or delta["to"] != manifest["version"] or delta["target"] not in files
                or delta["path"] not in files or not SHA256.fullmatch(delta["baseSha256"])):
            raise ValueError("Invalid delta metadata")
    return manifest


def generate_manifest(root, metadata, directions, stats, deltas):
    files = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() and path != root / "manifest.json":
            name = path.relative_to(root).as_posix()
            metadata_entry = {"size": path.stat().st_size, "sha256": digest(path)}
            if path.parent.parent.name == "categories" and path.name != "index.json":
                metadata_entry.update(category=path.parent.name, direction=path.name.split(".", 1)[0])
            if path.parent.parent.name == "packs" and path.suffix == ".bin":
                metadata_entry.update(pack=path.parent.name, direction=path.stem)
            files[name] = metadata_entry
    packs = {
        pack: {direction: detail["packs"][pack] for direction, detail in directions.items() if pack in detail.get("packs", {})}
        for pack in sorted({pack for detail in directions.values() for pack in detail.get("packs", {})})
    }
    pack_details = {pack: {"version": metadata["version"], "format": "acnl-bin-v1", "dependsOn": [] if pack in {"base", "core"} else ["core"],
                          "files": sorted(paths.values())} for pack, paths in packs.items()}
    for pack in ("grammar", "morphology", "usage", "translation_memory"):
        resources = sorted(path for path in files if path.startswith(f"packs/{pack}/"))
        if resources:
            pack_details[pack] = {"version": metadata["version"], "format": "json-v1", "dependsOn": ["core"], "files": resources}
    manifest = validate_manifest({
        "apiVersion": 1, **metadata, "directions": directions, "languages": sorted({
            language for direction in directions for language in direction.split("-")
        }), "stats": stats, "files": files, "deltas": deltas, "packs": packs, "packDetails": pack_details,
    })
    write_json(root / "manifest.json", manifest)
    return manifest
