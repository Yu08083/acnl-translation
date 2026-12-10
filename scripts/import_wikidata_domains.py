import argparse
import json
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timezone
from pathlib import Path

from import_wikidata_media import (
    ENDPOINT, LICENSE, MAX_RESPONSE, atomic_bytes, encoded_json, parse_rows, qid, sha256, stable_id, values, write_rows,
)
from model import ROOT, read_entries
from normalize import normalize


VERSION = "wikidata-domains-v1"
JA_WIKIPEDIA = "?article schema:about ?item; schema:isPartOf <https://ja.wikipedia.org/>."
CLASSES = {
    "games": ("gaming", "game", "Q7889 Q7058673", JA_WIKIPEDIA),
    "music_groups": ("music", "artist", "Q215380 Q2088357 Q5741069", JA_WIKIPEDIA),
    "songs": ("music", "song", "Q7366 Q134556", JA_WIKIPEDIA),
    "movies": ("movies", "film", "Q11424 Q202866 Q24862 Q506240", JA_WIKIPEDIA),
    "television": ("movies", "film", "Q5398426 Q15416 Q581714", JA_WIKIPEDIA),
    "cities": ("geography", "place", "Q515 Q3957 Q494721 Q50337", JA_WIKIPEDIA),
    "countries": ("geography", "place", "Q6256 Q3624078 Q3024240", ""),
    "teams": ("sports", "team", "Q12973014 Q476028 Q1194951 Q6979593 Q13027888 Q13393265 Q4498974 Q14645593 Q15720476", ""),
    "brands": ("brands", "brand", "Q431289 Q167270", ""),
    "food": ("food", "food", "Q2095 Q746549 Q25403900 Q147538", ""),
}
PEOPLE = {
    "musicians": ("music", "artist", "Q639669 Q177220 Q36834", JA_WIKIPEDIA),
    "actors": ("people", "person", "Q33999 Q10800557 Q10798782", JA_WIKIPEDIA),
}
TAXA = {
    "animals": ("animals", "species", "Q729"),
    "plants": ("plants", "species", "Q756"),
}
GROUPS = ("countries", "brands", "food", "teams", "games", "music_groups", "songs",
          "movies", "television", "cities", "musicians", "actors", "animals", "plants")


def select(group):
    if group in CLASSES:
        _, _, classes, requirement = CLASSES[group]
        source = f"VALUES ?class {{ {values(classes)} }} ?item wdt:P31 ?class; rdfs:label ?ja, ?en. {requirement}"
    elif group in PEOPLE:
        _, _, occupations, requirement = PEOPLE[group]
        source = (
            f"VALUES ?class {{ {values(occupations)} }} ?item wdt:P31 wd:Q5; wdt:P106 ?class; "
            f"rdfs:label ?ja, ?en. {requirement}"
        )
    else:
        _, _, kingdom = TAXA[group]
        source = (
            f"?item wdt:P105 wd:Q7432; wdt:P1843 ?ja, ?en; wdt:P171+ wd:{kingdom}."
        )
    return (
        f"SELECT DISTINCT ?item ?ja ?en WHERE {{ {source} "
        'FILTER(LANG(?ja)="ja") FILTER(LANG(?en)="en") }'
    )


def acquire(group, cache, offline):
    query = select(group)
    query_hash = sha256(query.encode("utf-8"))
    checkpoint = cache / f"{group}.checkpoint"
    response_file = cache / f"{group}.json"
    try:
        metadata = json.loads(checkpoint.read_text(encoding="utf-8"))
        payload = response_file.read_bytes()
        if metadata["querySha256"] == query_hash and metadata["sha256"] == sha256(payload):
            return json.loads(payload)["results"]["bindings"], metadata
    except (OSError, ValueError, KeyError, TypeError):
        pass
    if offline:
        raise ValueError(f"Missing offline Wikidata domain snapshot: {group}")
    url = f"{ENDPOINT}?{urllib.parse.urlencode({'query': query})}"
    request = urllib.request.Request(url, headers={
        "Accept": "application/sparql-results+json",
        "User-Agent": "ACNLTranslation/1.0 (Wikidata domain dictionary import; Python urllib)",
    })
    with urllib.request.urlopen(request, timeout=105) as response:
        payload = response.read(MAX_RESPONSE + 1)
    if len(payload) > MAX_RESPONSE:
        raise ValueError(f"Wikidata response exceeds limit: {group}")
    result = json.loads(payload)
    bindings = result["results"]["bindings"]
    if result.get("meta", {}).get("warnings"):
        raise ValueError(f"Wikidata domain query returned incomplete results: {group}")
    metadata = {
        "url": url,
        "querySha256": query_hash,
        "sha256": sha256(payload),
        "fetchedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "rows": len(bindings),
    }
    atomic_bytes(response_file, payload)
    atomic_bytes(checkpoint, encoded_json(metadata))
    return bindings, metadata


def read_prior(destination):
    candidates = sorted((ROOT / "data/entertainment").rglob("*.jsonl*"))
    candidates.extend(sorted((ROOT / "data/domains").rglob("*.jsonl*")))
    if destination.resolve() != ROOT / "data/domains":
        candidates.extend(sorted(destination.rglob("*.jsonl*")))
    used = set()
    prior = set()
    for path in candidates:
        if path.name.endswith(".wikidata-domains.jsonl.gz"):
            continue
        for _, _, row in read_entries(path):
            languages = row.get("languages", {})
            if "ja" not in languages or "en" not in languages:
                continue
            prior.add((row["category"], normalize(languages["ja"]["default"], "ja"), normalize(languages["en"]["default"], "en")))
            if row["id"].startswith("wikidata."):
                used.add(row["id"])
            for reference in row.get("references", []):
                match = re.fullmatch(r"https://www\.wikidata\.org/wiki/(Q[1-9][0-9]*)", reference)
                if match:
                    used.add(stable_id(match[1]))
    return used, prior


def read_taxa(rows):
    names = {}
    for row in rows:
        item = qid(row, "item")
        if not item:
            continue
        labels = names.setdefault(item, {"ja": set(), "en": set()})
        for language in labels:
            value = row[language]["value"].strip()
            if value and not re.search(r"[;,/()（）]", value):
                labels[language].add(value)
    filtered = []
    final = {}
    for item, labels in names.items():
        if not labels["ja"] or not labels["en"]:
            continue
        ordered = {lang: sorted(words, key=lambda word: (len(word), normalize(word, lang), word)) for lang, words in labels.items()}
        filtered.append({
            "item": {"value": f"http://www.wikidata.org/entity/{item}"},
            "ja": {"value": ordered["ja"][0]},
            "en": {"value": ordered["en"][0]},
        })
        final[item] = ordered
    return parse_rows(filtered), final


def row_aliases(words, language, default):
    keys = {normalize(default, language)}
    aliases = []
    for alias in words:
        key = normalize(alias, language)
        if not key or key in keys or len(alias) > 120 or any(ord(char) < 32 for char in alias):
            continue
        aliases.append(alias)
        keys.add(key)
    return aliases


def domain_for(group):
    return (CLASSES.get(group) or PEOPLE.get(group) or TAXA[group])[0]


def output_path(group):
    return Path(domain_for(group)) / f"{group}.wikidata-domains.jsonl.gz"


def make_records(group, bindings, used, prior):
    details = CLASSES.get(group) or PEOPLE.get(group) or TAXA[group]
    domain, slot = details[:2]
    category = f"domain.{domain}"
    rows, aliases = read_taxa(bindings) if group in TAXA else (parse_rows(bindings), {})
    for item, data in sorted(rows.items(), key=lambda pair: int(pair[0][1:])):
        identifier = stable_id(item)
        pair = (category, normalize(data["ja"], "ja"), normalize(data["en"], "en"))
        if identifier in used or pair in prior:
            continue
        if group in TAXA and not re.search(r"[ぁ-んァ-ン一-鿿]", data["ja"]):
            continue
        used.add(identifier)
        lang = {key: {"default": data[key]} for key in ("ja", "en")}
        for language in lang:
            alternatives = row_aliases(aliases.get(item, {}).get(language, ()), language, data[language])
            if alternatives:
                lang[language]["aliases"] = alternatives
        record = {
            "id": identifier,
            "category": category,
            "kind": "name",
            "priority": 4,
            "verified": False,
            "source": "wikidata-domains",
            "license": "CC0-1.0",
            "entityType": slot,
            "nameStatus": "community_label",
            "context": list(dict.fromkeys((domain, slot))),
            "flags": ["community-label"],
            "slotTypes": [slot],
            "references": [f"https://www.wikidata.org/wiki/{item}"],
            "languages": lang,
        }
        if domain == "animals":
            record["slotTypes"].append("animal")
        if group == "musicians":
            record["slotTypes"].append("person")
        if group in ("movies", "television"):
            record["formats"] = ["tv" if group == "television" else "film"]
        yield record


def retained_groups(destination, complete, used):
    path = destination / "sources/wikidata-domains.catalog.json"
    if not path.is_file():
        return {}, {}
    source = json.loads(path.read_text(encoding="utf-8"))["wikidata-domains"]
    retained = {}
    for group, output in source["outputs"].items():
        if group in complete:
            continue
        if group not in GROUPS or output["path"] != output_path(group).as_posix():
            raise ValueError(f"Invalid retained domain path for {group}")
        previous = destination / output_path(group)
        if sha256(previous.read_bytes()) != output["sha256"]:
            raise ValueError(f"Retained domain file hash mismatch: {group}")
        for _, _, row in read_entries(previous):
            if row["id"] in used:
                raise ValueError(f"Retained domain row overlaps a newer source: {row['id']}")
            used.add(row["id"])
        retained[group] = output
    return retained, {group: source["inputs"][group] for group in retained}


def collect(snapshot, cache, destination, groups, offline, allow_partial):
    used, prior = read_prior(destination)
    checkpoints = {}
    finished = {}
    failed = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = {pool.submit(acquire, group, cache / snapshot, offline): group for group in groups}
        for task in as_completed(pending):
            group = pending[task]
            try:
                finished[group], checkpoints[group] = task.result()
                print(f"{group}: {len(finished[group])} bilingual source rows", flush=True)
            except (OSError, ValueError, KeyError) as exc:
                print(f"{group}: {exc}", flush=True)
                failed[group] = str(exc)
    if not finished or (failed and not allow_partial):
        raise ValueError("One or more Wikidata domain queries failed; completed checkpoints are preserved")
    outputs, previous_inputs = retained_groups(destination, finished, used)
    checkpoints.update(previous_inputs)
    for group in groups:
        if group not in finished:
            continue
        bindings = finished[group]
        records = list(make_records(group, bindings, used, prior))
        path = destination / output_path(group)
        outputs[group] = {"count": len(records), "path": path.relative_to(destination).as_posix(), "sha256": write_rows(path, records)}
    details = {
        "wikidata-domains": {
            "version": f"{snapshot}/{VERSION}",
            "url": ENDPOINT,
            "license": "CC0-1.0",
            "licenseUrl": LICENSE,
            "sha256": sha256(encoded_json({key: value["sha256"] for key, value in checkpoints.items()})),
            "dataset": "Wikidata Japanese and English structured domain labels",
            "inputs": checkpoints,
            "outputs": outputs,
        },
    }
    unavailable = sorted(failed.keys() - outputs.keys())
    if unavailable:
        details["wikidata-domains"]["unavailableGroups"] = unavailable
    atomic_bytes(destination / "sources/wikidata-domains.catalog.json", encoded_json(details))
    print(json.dumps(outputs, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", default=datetime.now(timezone.utc).date().isoformat())
    parser.add_argument("--cache", type=Path, default=ROOT / "data/external/wikidata-domains")
    parser.add_argument("--destination", type=Path, default=ROOT / "data/domains")
    parser.add_argument("--group", action="append", choices=GROUPS)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--allow-partial", action="store_true")
    options = parser.parse_args()
    try:
        if date.fromisoformat(options.snapshot).isoformat() != options.snapshot:
            raise ValueError(options.snapshot)
    except ValueError:
        parser.error("--snapshot must be YYYY-MM-DD")
    groups = tuple(dict.fromkeys(options.group)) if options.group else GROUPS
    collect(options.snapshot, options.cache, options.destination, groups, options.offline, options.allow_partial)


if __name__ == "__main__":
    main()
