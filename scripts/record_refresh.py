import argparse
import hashlib
import json
import subprocess
from pathlib import Path

from model import ROOT, editor_rows, source_catalog


def inventory():
    return {
        record["id"]: [record["source"], hashlib.sha256(json.dumps(record, sort_keys=True, ensure_ascii=False).encode()).hexdigest()]
        for _, _, record in editor_rows(ROOT) if record["source"] in {"jmdict", "wikidata", "wikidata-domains"}
    }


def changes(before, after):
    sources = {value[0] for value in (*before.values(), *after.values())}
    return {source: {
        "added": sum(key not in before and value[0] == source for key, value in after.items()),
        "changed": sum(key in before and value != before[key] and value[0] == source for key, value in after.items()),
        "removed": sum(key not in after and value[0] == source for key, value in before.items()),
    } for source in sorted(sources)}


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("inventory", type=Path)
    parser.add_argument("--record", metavar="UTC_TIMESTAMP")
    args = parser.parse_args()
    current = inventory()
    if not args.record:
        write_json(args.inventory, current)
        return
    before = json.loads(args.inventory.read_text(encoding="utf-8"))
    updated = changes(before, current)
    changes_detected = subprocess.run(["git", "diff", "--quiet", "--", "data"], cwd=ROOT).returncode != 0
    if not changes_detected and not any(sum(counts.values()) for counts in updated.values()):
        print("No data update")
        return
    metadata_path = ROOT / "dictionary.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    major, minor, patch = map(int, metadata["version"].split("."))
    metadata.update(version=f"{major}.{minor}.{patch + 1}", updatedAt=args.record)
    write_json(metadata_path, metadata)
    sources = source_catalog(ROOT)
    write_json(ROOT / "data/sources/history" / f"{metadata['version']}.json", {
        "updatedAt": args.record, "version": metadata["version"], "changes": updated,
        "sources": {source: {"version": sources[source]["version"], "sha256": sources[source]["sha256"]}
                    for source in updated},
    })


if __name__ == "__main__":
    main()
