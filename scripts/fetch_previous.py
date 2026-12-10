import argparse
import json
import urllib.error
import urllib.request
from pathlib import Path

from generate_manifest import digest, validate_manifest
from model import write_json


def fetch_previous(url, output):
    url = url.rstrip("/")
    request = urllib.request.Request(f"{url}/manifest.json", headers={"Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            manifest = validate_manifest(json.loads(response.read(8 * 1024 * 1024 + 1)))
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return False
        raise
    targets = {paths["binary"] for paths in manifest["directions"].values()}
    targets.update(path for paths in manifest.get("packs", {}).values() for path in paths.values())
    targets.update(("templates.json", *(delta["path"] for delta in manifest["deltas"])))
    for relative in sorted(targets):
        detail = manifest["files"][relative]
        path = output / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(f"{url}/{relative}?sha256={detail['sha256']}", headers={"Cache-Control": "no-cache"})
        with urllib.request.urlopen(request, timeout=25) as response, path.open("wb") as file:
            remaining = detail["size"]
            while remaining:
                block = response.read(min(remaining, 131072))
                if not block:
                    raise ValueError(f"Truncated baseline: {relative}")
                file.write(block)
                remaining -= len(block)
            if response.read(1):
                raise ValueError(f"Oversized baseline: {relative}")
        if digest(path) != detail["sha256"]:
            raise ValueError(f"Corrupt baseline: {relative}")
    write_json(output / "manifest.json", manifest)
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if fetch_previous(args.url, args.output):
        print(f"Previous release saved to {args.output}")
    else:
        print("No published baseline")


if __name__ == "__main__":
    main()
