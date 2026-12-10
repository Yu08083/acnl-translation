import argparse
import gzip
import hashlib
import io
import json
import re
import tempfile
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path

from model import ROOT, read_entries
from normalize import normalize, valid_unicode


ENDPOINT = "https://query-next.wikidata.org/sparql"
LICENSE = "https://www.wikidata.org/wiki/Wikidata:Copyright"
VERSION = "wikidata-media-v1"
MAX_RESPONSE = 50 * 1024 * 1024
CATEGORIES = {
    "anime": (
        "anime/titles",
        "Q1107 Q20650540 Q63952888 Q11086742 Q220898 Q1047299 Q113671041 Q113687694 Q117209498 Q29982285",
    ),
    "manga": ("manga/titles", "Q8274 Q21198342 Q21202185"),
    "light_novel": ("lightnovels/titles", "Q747381 Q104213567"),
    "character": ("anime/characters", "Q80447738 Q87576284"),
    "tokusatsu": ("anime/tokusatsu", ""),
}
FORMATS = {
    "Q1107": "animation", "Q20650540": "film", "Q63952888": "tv", "Q11086742": "tv",
    "Q220898": "ova", "Q1047299": "ona", "Q113671041": "ona", "Q113687694": "ova",
    "Q117209498": "short", "Q29982285": "film_series",
    "Q8274": "manga", "Q21198342": "manga", "Q21202185": "manga_one_shot",
    "Q747381": "light_novel", "Q104213567": "light_novel",
}
QID = re.compile(r"Q[1-9][0-9]*\Z")
ENGLISH_DISAMBIGUATION = re.compile(
    r"\s+\((?:\d{4} (?:film|anime|manga)|anime(?: film| series)?|manga|light novel|character|(?:animated )?film|"
    r"(?:TV|television) (?:show|series)|OVA|ONA|one-shot|franchise)\)\Z", re.IGNORECASE,
)


def values(classes):
    return " ".join(f"wd:{qid}" for qid in classes.split())


def query_for(category):
    if category == "character_links":
        classes = values(CATEGORIES["character"][1])
        return (
            "SELECT DISTINCT ?item ?series WHERE { "
            f"VALUES ?class {{ {classes} }} ?item wdt:P31 ?class; wdt:P1441 ?series. }}"
        )
    if category == "work_formats":
        classes = " ".join(values(CATEGORIES[key][1]) for key in ("anime", "manga", "light_novel"))
        return (
            f"SELECT DISTINCT ?item ?class ?date WHERE {{ VALUES ?class {{ {classes} }} ?item wdt:P31 ?class. "
            "OPTIONAL { ?item (wdt:P577|wdt:P580) ?date } }"
        )
    classes = values(CATEGORIES[category][1])
    if category == "character":
        return (
            "SELECT DISTINCT ?item ?ja ?en ?series WHERE { "
            f"VALUES ?class {{ {classes} }} ?item wdt:P31 ?class; rdfs:label ?ja, ?en. "
            'FILTER(LANG(?ja)="ja" && LANG(?en)="en")  }'
        )
    elif category == "tokusatsu":
        source = (
            "?item wdt:P136 wd:Q275934; wdt:P495 wd:Q17. "
            "OPTIONAL { ?item wdt:P179 ?series } OPTIONAL { ?item wdt:P144 ?adaptation }"
        )
    else:
        source = (
            f"VALUES ?class {{ {classes} }} ?item wdt:P31 ?class. "
            "OPTIONAL { ?item wdt:P179 ?series } OPTIONAL { ?item wdt:P144 ?adaptation }"
        )
    return (
        "SELECT DISTINCT ?item ?ja ?en ?series ?adaptation WHERE { "
        f"{source} ?item rdfs:label ?ja, ?en. FILTER(LANG(?ja) = \"ja\" && LANG(?en) = \"en\") }}"
    )


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def atomic_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        staging = Path(handle.name)
        handle.write(data)
    try:
        staging.replace(path)
    finally:
        staging.unlink(missing_ok=True)


def encoded_json(data):
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def acquire(category, directory, offline):
    query = query_for(category)
    query_hash = sha256(query.encode("utf-8"))
    target = directory / f"{category}.json"
    record_path = directory / f"{category}.checkpoint"
    if target.is_file() and record_path.is_file():
        try:
            data = target.read_bytes()
            checkpoint = json.loads(record_path.read_text(encoding="utf-8"))
            if checkpoint["querySha256"] == query_hash and checkpoint["sha256"] == sha256(data):
                return json.loads(data)["results"]["bindings"], checkpoint
        except (OSError, ValueError, KeyError, TypeError):
            pass
    if offline:
        raise ValueError(f"Missing or invalid offline Wikidata source: {category}")
    url = f"{ENDPOINT}?{urllib.parse.urlencode({'query': query})}"
    request = urllib.request.Request(url, headers={
        "Accept": "application/sparql-results+json",
        "User-Agent": "ACNLTranslation/1.0 (Wikidata media dictionary import; Python urllib)",
    })
    with urllib.request.urlopen(request, timeout=105) as response:
        data = response.read(MAX_RESPONSE + 1)
    if len(data) > MAX_RESPONSE:
        raise ValueError(f"Wikidata response exceeds limit: {category}")
    result = json.loads(data)
    bindings = result["results"]["bindings"]
    if not bindings or result.get("meta", {}).get("warnings"):
        raise ValueError(f"Wikidata query did not return a complete result: {category}")
    checkpoint = {
        "url": url,
        "querySha256": query_hash,
        "sha256": sha256(data),
        "fetchedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "rows": len(bindings),
    }
    atomic_bytes(target, data)
    atomic_bytes(record_path, encoded_json(checkpoint))
    return bindings, checkpoint


def qid(row, field):
    value = row.get(field, {}).get("value", "")
    match = value.removeprefix("http://www.wikidata.org/entity/").removeprefix("https://www.wikidata.org/entity/")
    return match if QID.fullmatch(match) else ""


def stable_id(value):
    return f"wikidata.{value.lower()}"


def valid_label(value):
    return 0 < len(value) <= 250 and valid_unicode(value) and not any(ord(char) < 32 for char in value)


def parse_rows(bindings):
    rows = {}
    for row in bindings:
        item = qid(row, "item")
        if not item:
            continue
        ja = row["ja"]["value"].strip()
        en = row["en"]["value"].strip()
        if not all(valid_label(value) for value in (ja, en)) or ENGLISH_DISAMBIGUATION.search(en):
            continue
        if not re.search(r"[a-zA-ZÀ-ž]", en) and not re.search(r"[0-9]", en):
            continue
        if not normalize(ja, "ja") or not normalize(en, "en"):
            continue
        record = rows.setdefault(item, {"ja": ja, "en": en, "series": set(), "adaptation": set()})
        for field in ("series", "adaptation"):
            linked = qid(row, field)
            if linked and linked != item:
                record[field].add(linked)
    return rows


def skip_curated(directory):
    existing = defaultdict(list)
    for path in sorted(directory.rglob("*.jsonl*")):
        if path.name == "wikidata.jsonl.gz":
            continue
        for _, _, row in read_entries(path):
            ja = row.get("languages", {}).get("ja", {}).get("default")
            en = row.get("languages", {}).get("en", {}).get("default")
            category = row.get("category")
            if ja and en and category:
                existing[(category, normalize(ja, "ja"), normalize(en, "en"))].append(row)
    return existing


def work_formats(bindings):
    formats = defaultdict(set)
    years = defaultdict(set)
    for row in bindings:
        item = qid(row, "item")
        medium = FORMATS.get(qid(row, "class"))
        if medium:
            formats[item].add(medium)
        date = row.get("date", {}).get("value", "")
        match = re.match(r"\+?([0-9]{4})-", date)
        if match and 1850 <= int(match[1]) <= 2200:
            years[item].add(int(match[1]))
    return formats, years


def same_publication(record, formats, years):
    authored_formats = set(record.get("formats", ()))
    authored_year = record.get("releaseYear")
    if formats and authored_formats and not authored_formats & formats:
        return False
    return not (years and authored_year and authored_year not in years)


def media_entries(category, rows, used, curated, works, formats, years, linked_ids, enrich):
    category_id = f"media.{category}"
    for item, text in sorted(rows.items(), key=lambda pair: int(pair[0][1:])):
        if item in used:
            continue
        identity = (category_id, normalize(text["ja"], "ja"), normalize(text["en"], "en"))
        links = sorted(text["series"] | text["adaptation"], key=lambda key: (key not in works, key not in text["series"], int(key[1:])))
        resolved = list(dict.fromkeys(linked_ids.get(link, stable_id(link)) for link in links))
        matched = [
            row for row in curated.get(identity, ()) if same_publication(row, formats[item], years[item])
            and (category != "character" or not resolved
                 or row.get("seriesId") in resolved
                 or set(row.get("relatedSeriesIds", ())).intersection(resolved)
                 or not any(link in linked_ids for link in links))
        ]
        if matched:
            if enrich:
                linked_ids[item] = matched[0]["id"]
            continue
        used.add(item)
        slot_types = [category] if category != "tokusatsu" else []
        if category != "character":
            slot_types.append("work")
        context = ["media"]
        if enrich:
            context.append(category)
            if category != "character":
                context.append("work")
        record = {
            "id": stable_id(item),
            "category": category_id,
            "kind": "name",
            "entityType": "character" if category == "character" else category,
            "priority": 4 if enrich else 36,
            "verified": False,
            "nameStatus": "community_label",
            "source": "wikidata",
            "license": "CC0-1.0",
            "flags": ["community-label"],
            "context": context,
            "references": [f"https://www.wikidata.org/wiki/{item}"],
            "slotTypes": slot_types,
            "languages": {"ja": {"default": text["ja"]}, "en": {"default": text["en"]}},
        }
        if resolved:
            record["seriesId"] = resolved[0]
            if len(resolved) > 1:
                record["relatedSeriesIds"] = resolved[1:]
        if formats[item] or (enrich and category == "tokusatsu"):
            record["formats"] = sorted(formats[item]) or ["tokusatsu"]
        if years[item]:
            record["releaseYear"] = min(years[item])
        yield record


def write_rows(path, rows):
    stream = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=stream, mtime=0) as output:
        for row in rows:
            output.write(encoded_json(row))
    atomic_bytes(path, stream.getvalue())
    return sha256(stream.getvalue())


def collect(snapshot, cache, destination, offline, enrich=True):
    parsed = {}
    checkpoints = {}
    formats, years = defaultdict(set), defaultdict(set)
    with ThreadPoolExecutor(max_workers=2) as pool:
        downloads = (*CATEGORIES, "character_links", *(("work_formats",) if enrich else ()))
        pending = {category: pool.submit(acquire, category, cache / snapshot, offline) for category in downloads}
        for category, task in pending.items():
            bindings, checkpoint = task.result()
            checkpoints[category] = checkpoint
            if category == "work_formats":
                formats, years = work_formats(bindings)
                continue
            if category == "character_links":
                for binding in bindings:
                    item, link = qid(binding, "item"), qid(binding, "series")
                    if item in parsed["character"] and link and link != item:
                        parsed["character"][item]["series"].add(link)
                continue
            parsed[category] = parse_rows(bindings)
            print(f"{category}: {len(parsed[category])} bilingual Wikidata items", flush=True)
    curated = skip_curated(destination)
    works = set().union(*(set(rows) for category, rows in parsed.items() if category != "character"))
    used = set()
    linked_ids = {}
    outputs = {}
    for category, (relative, _) in CATEGORIES.items():
        rows = list(media_entries(category, parsed[category], used, curated, works, formats, years, linked_ids, enrich))
        path = destination / relative / "wikidata.jsonl.gz"
        outputs[category] = {
            "path": path.relative_to(destination).as_posix(),
            "count": len(rows),
            "sha256": write_rows(path, rows),
        }
    details = {
        "wikidata": {
            "version": f"{snapshot}/{VERSION}",
            "url": ENDPOINT,
            "sha256": sha256(encoded_json({key: record["sha256"] for key, record in checkpoints.items()})),
            "license": "CC0-1.0",
            "licenseUrl": LICENSE,
            "dataset": "Wikidata Japanese and English labels and work relationships",
            "inputs": checkpoints,
            "outputs": outputs,
        },
    }
    atomic_bytes(destination / "sources/wikidata.catalog.json", encoded_json(details))
    print(json.dumps(outputs, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", default=datetime.now(timezone.utc).date().isoformat())
    parser.add_argument("--cache", type=Path, default=ROOT / "data/external/wikidata-media")
    parser.add_argument("--destination", type=Path, default=ROOT / "data/entertainment")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--without-work-metadata", action="store_true")
    options = parser.parse_args()
    try:
        if date.fromisoformat(options.snapshot).isoformat() != options.snapshot:
            raise ValueError(options.snapshot)
    except ValueError:
        parser.error("--snapshot must be YYYY-MM-DD")
    collect(options.snapshot, options.cache, options.destination, options.offline, not options.without_work_metadata)


if __name__ == "__main__":
    main()
