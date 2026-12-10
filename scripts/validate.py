import argparse
import json
import re
from pathlib import Path

from build import load
from generate_manifest import digest, validate_manifest
from model import ROOT
from normalize import bucket, language_pair, normalize


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def verify_release(root):
    manifest = validate_manifest(read(root / "manifest.json"))
    artifacts = {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()} - {"manifest.json"}
    if artifacts != manifest["files"].keys():
        raise ValueError("Manifest lists unexpected or missing files")
    for path, detail in manifest["files"].items():
        file = root / path
        if file.stat().st_size != detail["size"] or digest(file) != detail["sha256"]:
            raise ValueError(f"Manifest checksum mismatch: {path}")
    if read(root / "stats.json") != manifest["stats"]:
        raise ValueError("Manifest stats do not match stats.json")
    version = read(root / "version.json")
    if any(manifest[key] != value for key, value in version.items()):
        raise ValueError("Manifest and version.json disagree")
    if read(root / "deltas/index.json") != manifest["deltas"]:
        raise ValueError("Manifest and delta index disagree")
    categories = read(root / "categories/index.json")
    if {key: value["count"] for key, value in categories.items()} != manifest["stats"]["categories"]:
        raise ValueError("Category counts do not match")
    for category, details in categories.items():
        for direction, paths in details["paths"].items():
            for path in paths:
                detail = manifest["files"][path]
                if detail["category"] != category or detail["direction"] != direction:
                    raise ValueError(f"Category index metadata mismatch: {path}")
    for direction, detail in manifest["directions"].items():
        source, _ = language_pair(direction)
        for kind in ("shards", "rawShards"):
            count = 0
            for shard_id, path in detail[kind].items():
                if not re.fullmatch(r"[0-9a-f]{2}", shard_id):
                    raise ValueError(f"Invalid bucket: {shard_id}")
                shard = read(root / path)
                count += len(shard)
                for key, rows in shard.items():
                    if bucket(key) != shard_id or not rows:
                        raise ValueError(f"Invalid shard entry: {path}")
                    for row in rows:
                        canonical = normalize(row["source"], source) if kind == "shards" else row["source"]
                        if canonical != key:
                            raise ValueError(f"Invalid key normalization: {path}")
            if kind == "shards" and count != manifest["stats"]["searchKeys"][source]:
                raise ValueError("Shard key count does not match")
    if sum(file.stat().st_size for file in root.parents[1].rglob("*") if file.is_file()) > 950_000_000:
        raise ValueError("Pages deployment exceeds supported size")
    return manifest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--release", type=Path)
    args = parser.parse_args()
    if args.release:
        manifest = verify_release(args.release.resolve())
        print(f"Validated {len(manifest['files'])} files")
    else:
        records, templates, sources = load(ROOT)
        count = sum(1 for _ in records)
        if not count:
            raise ValueError("Dictionary data is required")
        print(f"Validated {count} records, {len(templates)} templates, {len(sources)} sources")


if __name__ == "__main__":
    main()
