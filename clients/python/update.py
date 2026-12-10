import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import urllib.error
import urllib.request
import uuid
import zlib
from contextlib import contextmanager
from pathlib import Path

from client import Dictionary
from generate_delta import apply_delta
from generate_manifest import VERSION, digest, validate_manifest
from model import write_json


CLIENT_VERSION = (1, 1, 0)
PACK_FILES = ("manifest.json", "selection.json")


@contextmanager
def cache_lock(store):
    store.mkdir(parents=True, exist_ok=True)
    with (store / ".update.lock").open("a+b") as file:
        file.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def version_tuple(version):
    if not VERSION.fullmatch(version):
        raise ValueError("Invalid version")
    return tuple(map(int, version.split(".")))


def read_pointer(store, name):
    try:
        slot = (store / name).read_text(encoding="ascii").strip()
        if not slot.startswith("dict-") or len(slot) > 70 or not slot.isascii() or not all(c.isalnum() or c == "-" for c in slot):
            raise ValueError("Invalid cache pointer")
        path = store / slot
        if not all((path / file).is_file() for file in PACK_FILES):
            raise ValueError("Incomplete cached release")
        return path
    except FileNotFoundError:
        return None


def write_pointer(store, name, target):
    fd, temp = tempfile.mkstemp(prefix=".pointer-", dir=store)
    try:
        with os.fdopen(fd, "w", encoding="ascii") as file:
            file.write(target.name + "\n")
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, store / name)
    finally:
        Path(temp).unlink(missing_ok=True)


def local_manifest(slot):
    return validate_manifest(json.loads((slot / "manifest.json").read_text(encoding="utf-8")))


def manifest_from_url(url):
    origin = url.rstrip("/")
    request = urllib.request.Request(f"{origin}/manifest.json", headers={"Cache-Control": "no-cache, no-store", "Pragma": "no-cache"})
    with urllib.request.urlopen(request, timeout=15) as response:
        data = response.read(8 * 1024 * 1024 + 1)
    if len(data) > 8 * 1024 * 1024:
        raise ValueError("Manifest exceeds limit")
    manifest = validate_manifest(json.loads(data))
    if version_tuple(manifest["minimumClientVersion"]) > CLIENT_VERSION:
        raise ValueError("Newer client required")
    return manifest


def fetch(url, relative, detail, output, cancel):
    request = urllib.request.Request(f"{url.rstrip('/')}/{relative}?sha256={detail['sha256']}",
                                     headers={"Cache-Control": "no-cache"})
    remaining = detail["size"]
    sha = hashlib.sha256()
    output.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(request, timeout=25) as response, output.open("wb") as file:
        while remaining:
            if cancel():
                raise InterruptedError("Update cancelled")
            block = response.read(min(remaining, 131072))
            if not block:
                raise ValueError(f"Truncated download: {relative}")
            sha.update(block)
            file.write(block)
            remaining -= len(block)
        if response.read(1) or sha.hexdigest() != detail["sha256"]:
            raise ValueError(f"Unexpected size or SHA-256: {relative}")
        file.flush()
        os.fsync(file.fileno())


def select_files(manifest, profile, categories, packs):
    if profile == "all":
        return {path for path in manifest["files"] if not path.startswith("deltas/")}
    if profile != "binary":
        raise ValueError("Unknown install profile")
    essential = {"templates.json", "stats.json", "version.json", "sources.json", "categories/index.json"}
    if "base" in manifest.get("packs", {}):
        essential.update(manifest["packs"]["base"].values())
    else:
        essential.update(direction["binary"] for direction in manifest["directions"].values())
    for pack in packs:
        if pack in manifest.get("packDetails", {}):
            essential.update(manifest["packDetails"][pack]["files"])
        elif pack in manifest.get("packs", {}):
            essential.update(manifest["packs"][pack].values())
        else:
            raise ValueError(f"Unknown pack: {pack}")
    for category in categories:
        paths = [path for path, detail in manifest["files"].items() if detail.get("category") == category]
        if not paths:
            raise ValueError(f"Unknown category: {category}")
        essential.update(paths)
    return essential


def copy_unchanged(base, destination, detail):
    if not base.is_file() or base.stat().st_size != detail["size"] or digest(base) != detail["sha256"]:
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(base, destination)
    return True


def fetch_with_delta(url, path, manifest, current, staging, prefer_delta, cancel):
    destination = staging / path
    detail = manifest["files"][path]
    if current:
        base = current / path
        if copy_unchanged(base, destination, detail):
            return
        if prefer_delta and base.is_file():
            for delta in manifest["deltas"]:
                if delta["target"] != path or delta["baseSha256"] != digest(base):
                    continue
                fd, name = tempfile.mkstemp(prefix=".delta-", dir=staging)
                os.close(fd)
                patch = Path(name)
                try:
                    fetch(url, delta["path"], manifest["files"][delta["path"]], patch, cancel)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    apply_delta(base, patch, destination, detail["sha256"], detail["size"])
                    return
                except InterruptedError:
                    raise
                except (OSError, ValueError, zlib.error):
                    destination.unlink(missing_ok=True)
                finally:
                    patch.unlink(missing_ok=True)
    fetch(url, path, detail, destination, cancel)


def update(url, store, profile="binary", categories=(), *, packs=(), prefer_delta=True, cancel=lambda: False):
    with cache_lock(store):
        return install(url, store, profile, categories, packs, prefer_delta, cancel)


def install(url, store, profile, categories, packs, prefer_delta, cancel):
    current = read_pointer(store, "current")
    cached = local_manifest(current) if current else None
    if current and profile == "binary":
        old_selection = json.loads((current / "selection.json").read_text(encoding="utf-8"))
        profile = old_selection["profile"]
        categories = sorted(set(categories) | set(old_selection["categories"]))
        packs = sorted(set(packs) | set(old_selection.get("packs", ())))
    manifest = manifest_from_url(url)
    if cached and version_tuple(manifest["version"]) < version_tuple(cached["version"]):
        return current, "stale-manifest"
    if cached and cached["version"] == manifest["version"] and cached["files"] != manifest["files"]:
        raise ValueError("A released version must remain immutable")
    selected = select_files(manifest, profile, categories, packs)
    if cached and cached["version"] == manifest["version"] and all(
        (current / path).is_file() and (current / path).stat().st_size == manifest["files"][path]["size"]
        and digest(current / path) == manifest["files"][path]["sha256"] for path in selected
    ):
        return current, "current"
    with tempfile.TemporaryDirectory(prefix=".update-", dir=store) as temp:
        staging = Path(temp) / "release"
        staging.mkdir()
        for relative in sorted(selected):
            if cancel():
                raise InterruptedError("Update cancelled")
            fetch_with_delta(url, relative, manifest, current, staging, prefer_delta, cancel)
        if cancel():
            raise InterruptedError("Update cancelled")
        write_json(staging / "manifest.json", manifest)
        write_json(staging / "selection.json", {"profile": profile, "categories": sorted(categories), "packs": sorted(packs),
                                                "paths": sorted(selected)})
        version = manifest["version"].replace(".", "-")
        target = store / f"dict-{version}-{uuid.uuid4().hex}"
        existed_previous = read_pointer(store, "previous")
        try:
            os.replace(staging, target)
            if current:
                write_pointer(store, "previous", current)
            write_pointer(store, "current", target)
        except OSError:
            if existed_previous:
                write_pointer(store, "previous", existed_previous)
            raise
    return target, "updated"


def rollback(store):
    with cache_lock(store):
        return restore_previous(store)


def restore_previous(store):
    previous = read_pointer(store, "previous")
    if not previous:
        raise ValueError("No previous dictionary available")
    manifest = local_manifest(previous)
    selection = json.loads((previous / "selection.json").read_text(encoding="utf-8"))
    for relative in selection["paths"]:
        detail = manifest["files"][relative]
        file = previous / relative
        if file.stat().st_size != detail["size"] or digest(file) != detail["sha256"]:
            raise ValueError(f"Previous dictionary is corrupt: {relative}")
    write_pointer(store, "current", previous)
    return previous


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("store", type=Path)
    parser.add_argument("--url")
    parser.add_argument("--profile", choices=("binary", "all"), default="binary")
    parser.add_argument("--category", action="append", default=[])
    parser.add_argument("--pack", action="append", default=[])
    parser.add_argument("--rollback", action="store_true")
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    try:
        if args.rollback:
            print(rollback(args.store))
        elif args.offline:
            path = read_pointer(args.store, "current")
            if path is None:
                raise ValueError("No offline dictionary")
            print(path)
        elif args.url:
            network_error = None
            for _ in range(2):
                try:
                    path, state = update(args.url, args.store, args.profile, args.category, packs=args.pack, prefer_delta=not args.full)
                    print(f"{state} {path}")
                    return
                except (OSError, urllib.error.URLError) as error:
                    network_error = error
            current = read_pointer(args.store, "current")
            if current is None:
                raise network_error
            print(f"offline {current}")
        else:
            parser.error("Specify --url, --rollback or --offline")
    except (ValueError, OSError, KeyError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
