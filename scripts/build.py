import argparse
import json
import shutil
import sqlite3
import tempfile
from collections import Counter, defaultdict
from contextlib import closing
from itertools import chain, groupby
from pathlib import Path

from compile_resources import binary_pack_categories, compile_resources
from generate_binary import generate_binary
from generate_delta import generate_delta
from generate_manifest import digest, generate_manifest, validate_manifest
from model import ROOT, check_record, editor_rows, fallback_mode, language_keys, language_modes, read_templates, source_catalog, write_json
from normalize import bucket, language_pair, normalize


PAGE_SIZE = 256


def read_metadata(root):
    return json.loads((root / "dictionary.json").read_text(encoding="utf-8"))


def collect(records, source, target):
    for record in records:
        languages = record["languages"]
        if source not in languages or target not in languages:
            continue
        output = languages[target]
        modes = language_modes(output)
        overrides = record.get("overrides", {}).get(source, {})
        row = dict(id=record["id"], category=record["category"], modes=modes, priority=record["priority"],
                   verified=record["verified"], provenance=record["source"], kind=record["kind"])
        for field in ("context", "flags", "slotTypes", "register", "pos", "region", "period", "seriesId",
                      "entityType", "relatedSeriesIds", "nameStatus", "references", "releaseYear", "formats", "romaji"):
            if record.get(field):
                row[field] = record[field]
        if output.get("alternatives"):
            row["alternatives"] = output["alternatives"]
        directional_flags = record.get("directionFlags", {}).get(source, ())
        if directional_flags:
            row["flags"] = sorted(set(row.get("flags", ())) | set(directional_flags))
        keys = language_keys(languages[source])
        for index, raw in enumerate(keys):
            key = normalize(raw, source)
            if not key:
                raise ValueError(f"Empty normalized search key in {record['id']}")
            rank = record["priority"] - int(index > 0 and record["source"] != "original")
            item = {**row, "source": raw, "rank": rank}
            if raw in overrides:
                item["modes"] = {**modes, **overrides[raw]}
            yield (bucket(key), key, item["category"], index == 0, item["priority"], item["rank"], item["id"], raw,
                   json.dumps(item, ensure_ascii=False, separators=(",", ":")))


ORDER = "priority DESC, rank DESC, id, raw"


def group_records(rows):
    for key, grouped in groupby(rows, key=lambda row: row[0]):
        yield key, [json.loads(record) for _, record in grouped]


def preferred_value(rows):
    allowed = [row for row in rows if not set(row.get("flags", ())) & {"offensive", "context-required"}]
    if not allowed:
        return None
    preferred = [row for row in allowed if row["priority"] == allowed[0]["priority"] and row["rank"] == allowed[0]["rank"]]
    outputs = {fallback_mode(row) for row in preferred}
    return outputs.pop() if len(outputs) == 1 else None


def write_shards(root, folder, rows):
    grouped = defaultdict(dict)
    for key, matches in rows.items():
        grouped[bucket(key)][key] = matches
    paths = {}
    for shard_id, data in sorted(grouped.items()):
        path = f"{folder}/{shard_id}.json"
        write_json(root / path, data)
        paths[shard_id] = path
    return paths


def write_direction(root, direction, records, version, category_index, templates):
    source, target = language_pair(direction)
    with tempfile.TemporaryDirectory(prefix="acnl-index-", ignore_cleanup_errors=True) as temp, closing(sqlite3.connect(Path(temp) / "search.db")) as database:
        database.execute("PRAGMA temp_store=FILE")
        database.execute("PRAGMA journal_mode=OFF")
        database.execute("PRAGMA synchronous=OFF")
        database.execute("CREATE TABLE rows(bucket TEXT, key TEXT, category TEXT, primary_key INTEGER, priority INTEGER, rank INTEGER, id TEXT, raw TEXT, data TEXT)")
        database.executemany("INSERT INTO rows VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", collect(records, source, target))
        database.commit()
        return export_direction(root, direction, source, database, version, category_index, templates)


def export_direction(root, direction, source, database, version, category_index, templates):
    exact = {}
    simple = {}
    collisions = Counter()
    count = 0
    shards = {}
    ordered = database.execute(f"SELECT bucket,key,data FROM rows ORDER BY bucket,key,{ORDER}")
    for shard_id, shard_rows in groupby(ordered, key=lambda row: row[0]):
        shard = {}
        for key, rows in group_records((key, data) for _, key, data in shard_rows):
            shard[key] = rows
            count += 1
            raw_groups = defaultdict(list)
            for row in rows:
                raw_groups[row["source"]].append(row)
            if any(len({row["id"] for row in group}) > 1 for group in raw_groups.values()):
                collisions["exact"] += 1
            if len(raw_groups) > 1:
                collisions["normalized"] += 1
                identities = {(row["id"], tuple(sorted(row["modes"].items()))) for row in rows}
                if len(identities) > 1:
                    exact.update(raw_groups)
            preferred = preferred_value(rows)
            if preferred is not None:
                simple[key] = preferred
            for raw, raw_rows in raw_groups.items():
                choice = preferred_value(raw_rows)
                if raw == key and preferred is not None and all("community-label" in row.get("flags", ()) for row in raw_rows):
                    continue
                if choice is not None and choice != preferred:
                    simple[raw] = choice
        path = f"shards/{direction}/{shard_id}.json"
        write_json(root / path, shard)
        shards[shard_id] = path

    def category_page(category, paths, page):
        relative = f"categories/{category}/{direction}.{len(paths):04}.json"
        write_json(root / relative, page)
        paths.append(relative)

    ordered = database.execute(f"SELECT category,key,data FROM rows WHERE primary_key=1 ORDER BY category,key,{ORDER}")
    for category, terms in groupby(ordered, key=lambda row: row[0]):
        paths = []
        page = {}
        for key, rows in group_records((key, data) for _, key, data in terms):
            first = rows[0]
            page[key] = [first["source"], fallback_mode(first)]
            if len(page) == PAGE_SIZE:
                category_page(category, paths, page)
                page = {}
        if page:
            category_page(category, paths, page)
        category_index[category]["paths"][direction] = paths
    paths = {"simple": f"{direction}.json", "binary": f"{direction}.bin",
             "shards": shards, "rawShards": write_shards(root, f"shards/{direction}/raw", exact)}
    write_json(root / paths["simple"], simple)
    ordered = database.execute(f"SELECT key,data FROM rows ORDER BY key,{ORDER}")
    generate_binary(root / paths["binary"], group_records(ordered), version, source_language=source, templates=templates)
    binaries = {}
    if any(category.startswith("media.") for category in category_index):
        for pack, categories in binary_pack_categories(category_index).items():
            marks = ",".join("?" for _ in categories)
            ordered = database.execute(f"SELECT key,data FROM rows WHERE category IN ({marks}) ORDER BY key,{ORDER}", categories)
            rows = group_records(ordered)
            initial = next(rows, None)
            if initial is None:
                continue
            relative = f"packs/{pack}/{direction}.bin"
            (root / relative).parent.mkdir(parents=True, exist_ok=True)
            selected = [template for template in templates if template["category"] in categories
                        or pack == "entertainment" and template["category"].startswith("media.")
                        or pack == "base" and template["category"].split(".")[0] not in {"media", "domain", "hybrid"}]
            generate_binary(root / relative, chain((initial,), rows), version, source_language=source, templates=selected)
            binaries[pack] = relative
        binaries["core"] = binaries["base"]
    if binaries:
        paths["packs"] = binaries
    return paths, count, len(simple), dict(collisions)


def data_stats(records, templates):
    counts, sources = Counter(), Counter()
    aliases = candidates = entries = verified = fixed = names = 0
    media, domains = Counter(), Counter()
    proper_names = 0
    for record in records:
        entries += 1
        counts[record["category"]] += 1
        sources[record["source"]] += 1
        verified += record["verified"]
        fixed += record["kind"] == "phrase"
        names += record["kind"] == "name" and record["category"].startswith("acnl.")
        proper_names += record["kind"] == "name"
        if record["category"].startswith("domain."):
            domains[record["category"].split(".")[1]] += 1
        entertainment = record["category"].startswith("media.")
        if entertainment:
            media["entries"] += 1
            media["verified"] += record["verified"]
            media["unverified"] += not record["verified"]
            media[record["category"].removeprefix("media.").split(".")[0]] += 1
        for language, data in record["languages"].items():
            alternatives = {normalize(value, language) for value in language_keys(data)}
            alternate_count = len(alternatives - {normalize(data["default"], language)})
            aliases += alternate_count
            translations = {*language_modes(data).values(), *data.get("alternatives", ())}
            for source, overridden in record.get("overrides", {}).items():
                if source != language:
                    for modes in overridden.values():
                        translations.update(modes.values())
            output_count = len({normalize(value, language) for value in translations})
            candidates += output_count
            if entertainment:
                media["aliases"] += alternate_count
                media["translationCandidates"] += output_count
    return dict(entries=entries, aliases=aliases, translationCandidates=candidates, fixedPhrases=fixed, templates=len(templates),
                acnlNames=names, verified=verified, unverified=entries - verified, categories=dict(counts), sources=dict(sources),
                properNames=proper_names, domains=dict(domains),
                searchKeys={}, simpleKeys={}, collisions={}, entertainment={**media, "templates": sum(
                    template["category"].startswith("media.") for template in templates
                )})


def validated_records(root, sources):
    ids = set()
    for path, line, record in editor_rows(root):
        try:
            check_record(record, sources)
            if record["id"] in ids:
                raise ValueError(f"Duplicate entry ID: {record['id']}")
            ids.add(record["id"])
            yield record
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"{path}:{line}: {error}") from error


def load(root):
    sources = source_catalog(root)
    templates = read_templates(root)
    if not templates:
        raise ValueError("Template data is required")
    return validated_records(root, sources), templates, sources


def write_deltas(output, previous, version, targets):
    records = []
    if previous:
        old = validate_manifest(json.loads((previous / "manifest.json").read_text(encoding="utf-8")))
        old_version = old["version"]
        if old_version == version:
            for delta in old["deltas"]:
                relative = delta["path"]
                path = previous / relative
                if digest(path) != old["files"][relative]["sha256"]:
                    raise ValueError(f"Invalid previous file: {relative}")
                (output / relative).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, output / relative)
                records.append(delta)
        elif tuple(map(int, version.split("."))) < tuple(map(int, old_version.split("."))):
            raise ValueError("A published dictionary version cannot go backwards")
        else:
            for target in targets:
                base = previous / target
                if not base.is_file() or target not in old["files"]:
                    continue
                previous_hash = digest(base)
                if previous_hash != old["files"][target]["sha256"]:
                    raise ValueError(f"Invalid previous file: {target}")
                if previous_hash == digest(output / target):
                    continue
                path = f"deltas/{old_version}/{target}.acdp"
                generate_delta(base, output / target, output / path)
                if (output / path).stat().st_size >= (output / target).stat().st_size:
                    (output / path).unlink()
                    continue
                records.append({"from": old_version, "to": version, "target": target, "path": path, "baseSha256": previous_hash})
    write_json(output / "deltas/index.json", records)
    return records


def build(root, output, previous=None):
    records, templates, sources = load(root)
    metadata = read_metadata(root)
    version = metadata["version"]
    directions = {}
    category_index = {}
    stats = data_stats(records, templates)
    for category, count in stats["categories"].items():
        category_index[category] = {"count": count, "paths": {}}
    for direction in metadata.pop("directions"):
        source, _ = language_pair(direction)
        paths, count, simple_count, collisions = write_direction(output, direction,
            (record for _, _, record in editor_rows(root)), version, category_index,
            [template for template in templates if template["direction"] == direction])
        directions[direction] = paths
        stats["searchKeys"][source] = count
        stats["simpleKeys"][direction] = simple_count
        stats["collisions"][direction] = {"exact": collisions.get("exact", 0), "normalized": collisions.get("normalized", 0)}
    if any(template["direction"] not in directions for template in templates):
        raise ValueError("Template has an unsupported direction")
    write_json(output / "stats.json", stats)
    write_json(output / "version.json", {"apiVersion": 1, **metadata})
    write_json(output / "sources.json", sources)
    write_json(output / "templates.json", templates)
    write_json(output / "categories/index.json", category_index)
    if (root / "data/hybrid/grammar.json").is_file():
        stats["usage"] = compile_resources(root, output, sources, (record for _, _, record in editor_rows(root)))
        write_json(output / "stats.json", stats)
    group_prefixes = {
        "anime": ("media.anime", "media.ability", "media.terminology", "media.setting"),
        "manga": ("media.manga",), "lightnovels": ("media.light_novel",),
        "characters": ("media.character",), "fandom": ("media.fandom",),
    }
    for group, prefixes in group_prefixes.items():
        contents = {category: value for category, value in category_index.items()
                    if any(category == prefix or category.startswith(prefix + ".") for prefix in prefixes)}
        if contents:
            write_json(output / f"categories/{group}/index.json", contents)
    targets = {"templates.json"}
    for paths in directions.values():
        targets.update((paths["binary"], *paths.get("packs", {}).values()))
    deltas = write_deltas(output, previous, version, sorted(targets))
    manifest = generate_manifest(output, metadata, directions, stats, deltas)
    if previous:
        old = json.loads((previous / "manifest.json").read_text(encoding="utf-8"))
        if old["version"] == version and old != manifest:
            raise ValueError("Increment dictionary.json version before changing a published dictionary")
    return manifest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "docs/api/v1")
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".build-") as temp:
        staging = Path(temp) / "api"
        manifest = build(ROOT, staging, args.previous)
        if output.exists():
            output.rename(Path(temp) / "previous")
        try:
            staging.rename(output)
        except OSError:
            previous = Path(temp) / "previous"
            if previous.exists():
                previous.rename(output)
            raise
    if output == ROOT / "docs/api/v1":
        assets = ROOT / "docs/assets"
        assets.mkdir(exist_ok=True)
        shutil.copyfile(ROOT / "clients/javascript/client.mjs", assets / "client.mjs")
        shutil.copyfile(ROOT / "clients/javascript/hybrid.mjs", assets / "hybrid.mjs")
        shutil.copyfile(ROOT / "THIRD_PARTY_NOTICES.md", ROOT / "docs/third-party-notices.txt")
    print(json.dumps({"version": manifest["version"], "stats": manifest["stats"], "files": len(manifest["files"])}, ensure_ascii=False))


if __name__ == "__main__":
    main()
