import json
from collections import Counter, defaultdict

from compile_composition import compile_composition
from model import SLOTS, fail_unless, language_keys, read_entries, strings, variables, write_json
from normalize import bucket, normalize


PACKS = {
    "anime": ("media.anime", "media.character", "media.ability", "media.setting", "media.terminology"),
    "manga": ("media.manga",), "lightnovels": ("media.light_novel",), "tokusatsu": ("media.tokusatsu",),
    "conversation": ("conversation", "greetings", "apology", "gratitude", "replies", "reactions", "domain.conversation"),
    "slang": ("slang.en", "slang.ja", "media.fandom"), "acnl": ("acnl",),
    "names": ("domain.people", "domain.names"), "gaming": ("domain.gaming", "gaming", "multiplayer", "trading"),
}


def binary_pack_categories(categories):
    available = set(categories)
    picks = {
        "base": {category for category in available if category.split(".", 1)[0] not in {"domain", "media", "hybrid"}},
        "entertainment": {category for category in available if category.startswith("media.")},
    }
    for pack, prefixes in PACKS.items():
        picks[pack] = {category for category in available if any(category == part or category.startswith(part + ".") for part in prefixes)}
    for category in available:
        if category.startswith("domain."):
            domain = category.split(".")[1]
            if domain not in {"people", "names"}:
                picks.setdefault(domain, set()).add(category)
    return {pack: sorted(selected) for pack, selected in sorted(picks.items()) if selected}


def compile_topics(records):
    topics = defaultdict(dict)
    for record in records:
        if record["source"] != "original" or record["kind"] != "name" or not record.get("slotTypes"):
            continue
        for language, data in record["languages"].items():
            other = {"ja": "en", "en": "ja"}.get(language)
            if other not in record["languages"]:
                continue
            for alias in language_keys(data):
                key = normalize(alias, language)
                current = topics[language].get(key, {})
                if len(key) < 2 or current.get("priority", -32769) > record["priority"]:
                    continue
                qualifier = record.get("seriesId") or (record["id"] if set(record["slotTypes"]) & {"anime", "manga", "light_novel", "game"} else None)
                target = record.get("overrides", {}).get(language, {}).get(alias, {}).get("standard", record["languages"][other]["default"])
                if current and current.get("seriesId") != qualifier and current.get("priority") == record["priority"]:
                    topics[language][key] = {"id": "ambiguous", "priority": record["priority"]}
                    continue
                topics[language][key] = {"id": record["id"], "type": record["slotTypes"][0], "seriesId": qualifier,
                                         "target": target, "priority": record["priority"]}
    return {lang: {key: item for key, item in entries.items() if item["id"] != "ambiguous"} for lang, entries in topics.items()}


def compile_resources(root, output, sources, records):
    data = root / "data/hybrid"
    grammar = json.loads((data / "grammar.json").read_text(encoding="utf-8"))
    morphology = json.loads((data / "morphology.json").read_text(encoding="utf-8"))
    grammar_ids = set()
    for rule in grammar["rules"]:
        fail_unless(rule["id"] not in grammar_ids and "standard" in rule["output"], "Duplicate or invalid grammar rule")
        grammar_ids.add(rule["id"])
        for pattern in rule["patterns"]:
            fail_unless(set(variables(pattern)) == rule["types"].keys(), f"Invalid grammar slots in {rule['id']}")
        for value in (*rule["output"].values(), *rule.get("overrides", {}).values()):
            fail_unless(set(variables(value)) <= rule["types"].keys(), f"Invalid grammar output in {rule['id']}")
    memory, memory_ids = [], set()
    for _, _, example in read_entries(data / "memory.jsonl"):
        source, target = example["direction"].split("-")
        slot = example["slot"]
        fail_unless(example["id"] not in memory_ids and slot["type"] in SLOTS and all(
            isinstance(example[code], str) and example[code].count(slot[code]) == 1 for code in (source, target)
        ), f"Invalid aligned example {example['id']}")
        memory_ids.add(example["id"])
        memory.append(example)
    senses = defaultdict(list)
    usage_counts = Counter()
    usage_ids = set()
    relations = cue_count = 0
    for _, _, sense in read_entries(data / "usage.jsonl"):
        fail_unless(sense["id"] not in usage_ids and sense["lang"] in {"ja", "en"} and type(sense["verified"]) is bool
                    and sources[sense["source"]]["license"] == sense["license"], f"Invalid sense {sense['id']}")
        usage_ids.add(sense["id"])
        for key in ("translations", "tags", "cues"):
            strings(sense.get(key, []), key)
        key = f"{sense['lang']}:{normalize(sense['lemma'], sense['lang'])}"
        senses[key].append(sense)
        usage_counts[sense["lang"]] += 1
        relations += len(sense.get("synonyms", ())) + len(sense.get("antonyms", ()))
        cue_count += len(sense.get("cues", ()))
    shards = defaultdict(dict)
    for key, values in senses.items():
        shards[bucket(key)][key] = values
    paths = {}
    for shard, content in sorted(shards.items()):
        path = f"packs/usage/shards/{shard}.json"
        write_json(output / path, content)
        paths[shard] = path
    stats = dict(senses=dict(usage_counts), lemmas=len(senses), cueLinks=cue_count, relations=relations,
                 examples=len(memory), grammarRules=len(grammar_ids), morphologyLemmas=len(morphology["verbs"]) + len(morphology["adjectives"]))
    write_json(output / "packs/grammar/rules.json", grammar)
    write_json(output / "packs/grammar/topics.json", compile_topics(records))
    write_json(output / "packs/morphology/rules.json", morphology)
    write_json(output / "packs/usage/senses.json", {"counts": stats, "shards": paths})
    write_json(output / "packs/translation_memory/examples.json", memory)
    composition = data / "composition.json"
    if composition.is_file():
        compiled = compile_composition(composition)
        stats["compositionFrames"] = len(compiled["predicates"])
        write_json(output / "packs/grammar/composition.json", compiled)
    english = data / "english-frames.json"
    if english.is_file():
        frames = json.loads(english.read_text(encoding="utf-8"))
        stats["englishCompositionFrames"] = len(frames["frames"])
        write_json(output / "packs/grammar/english-frames.json", frames)
    return stats
