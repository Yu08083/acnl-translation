import gzip
import json
import re
from pathlib import Path

from normalize import language_pair, valid_unicode


ROOT = Path(__file__).resolve().parents[1]
MODES = ("standard", "casual", "compact", "gaming", "formal", "literal")
SLOTS = frozenset("item resident npc player town quantity money time date place color action state name number anime character manga light_novel work person game food song artist film species team brand animal quantity_plural".split())
KINDS = frozenset(("term", "phrase", "name"))
MODES_SET = frozenset(MODES)
ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,149}\Z")
CATEGORY = re.compile(r"[a-z0-9_]+(?:[-.][a-z0-9_]+)*\Z")
VARIABLE = re.compile(r"\{([a-z][a-z0-9_]*)\}")
SOURCE_LICENSES = frozenset(("CC0-1.0", "CC-BY-4.0", "CC-BY-SA-4.0"))


def fail_unless(condition, message):
    if not condition:
        raise ValueError(message)


def string(value, name="string"):
    fail_unless(isinstance(value, str) and 0 < len(value) <= 4096 and value == value.strip()
                and valid_unicode(value) and not any(ord(char) < 32 for char in value), f"Invalid {name}")


def strings(values, name):
    fail_unless(isinstance(values, list), f"Invalid {name}")
    for value in values:
        string(value, name)
    fail_unless(len(values) == len(set(values)), f"Repeated {name}")


def mode_map(modes, required=True):
    fail_unless(isinstance(modes, dict) and modes.keys() <= MODES_SET, "Invalid modes")
    fail_unless(not required or "standard" in modes, "Missing standard mode")
    for value in modes.values():
        string(value, "mode translation")


def language_keys(language):
    if "keys" in language:
        return language["keys"]
    return list(dict.fromkeys([
        language["default"], *(language[mode] for mode in MODES[1:] if mode in language),
        *language.get("aliases", ()), *language.get("alternatives", ()),
    ]))


def language_modes(language):
    return {"standard": language["default"], **{mode: language[mode] for mode in MODES[1:] if mode in language}}


def fallback_mode(row, mode="gaming"):
    modes = row["modes"]
    policy = {
        "standard": (), "casual": (), "compact": ("gaming", "casual"),
        "gaming": ("compact", "casual"), "formal": (), "literal": (),
    }
    return next(modes[choice] for choice in (mode, *policy[mode], "standard") if choice in modes)


def read_entries(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as file:
        for line_number, line in enumerate(file, 1):
            if not line.strip():
                continue
            try:
                yield path, line_number, json.loads(line)
            except (UnicodeError, ValueError) as error:
                raise ValueError(f"{path}:{line_number}: {error}") from error


def editor_rows(root=ROOT):
    data = root / "data"
    for path in sorted(data.rglob("*.jsonl*")):
        if (not set(path.relative_to(data).parts[:-1]) & {"sources", "templates", "normalization", "external", "hybrid"}
                and path.name.endswith((".jsonl", ".jsonl.gz"))):
            yield from read_entries(path)


def source_catalog(root=ROOT):
    sources = json.loads((root / "data/sources/catalog.json").read_text(encoding="utf-8"))
    paths = [*(root / "data/entertainment/sources").glob("*.catalog.json"), *(root / "data/domains/sources").glob("*.catalog.json")]
    for path in sorted(paths):
        for source, detail in json.loads(path.read_text(encoding="utf-8")).items():
            fail_unless(source not in sources, f"Repeated source {source}")
            sources[source] = detail
    for source, detail in sources.items():
        fail_unless(ID.fullmatch(source) and detail["license"] in SOURCE_LICENSES, f"Invalid license for {source}")
        if source != "original":
            string(detail["version"], f"{source} version")
            fail_unless(detail["url"].startswith("https://") and re.fullmatch(r"[a-f0-9]{64}", detail["sha256"]),
                        f"Missing source integrity for {source}")
    return sources


def check_record(record, sources):
    fail_unless(isinstance(record, dict) and ID.fullmatch(record["id"]), "Invalid ID")
    fail_unless(CATEGORY.fullmatch(record["category"]), "Invalid category")
    fail_unless(record["kind"] in KINDS and type(record["verified"]) is bool, "Invalid kind or verification")
    fail_unless(type(record["priority"]) is int and -32768 <= record["priority"] <= 32767, "Invalid priority")
    fail_unless(sources[record["source"]]["license"] == record["license"], "Source license mismatch")
    for name in ("flags", "context", "slotTypes"):
        strings(record.get(name, []), name)
    fail_unless(set(record.get("slotTypes", ())) <= SLOTS, "Invalid slot type")
    for key in ("seriesId", "entityType", "nameStatus"):
        if key in record:
            string(record[key], key)
    for key in ("relatedSeriesIds", "references"):
        if key in record:
            strings(record[key], key)
    languages = record["languages"]
    fail_unless(isinstance(languages, dict) and len(languages) >= 2, "Need at least two languages")
    for language, data in languages.items():
        fail_unless(re.fullmatch(r"[a-z]{2,3}(?:_[a-z0-9]+)?", language), "Invalid language")
        mode_map(language_modes(data))
        for name in ("aliases", "alternatives", "keys"):
            strings(data.get(name, []), name)
    for language, overrides in record.get("overrides", {}).items():
        known_keys = set(language_keys(languages[language]))
        for key, modes in overrides.items():
            fail_unless(key in known_keys, "Override has no corresponding search key")
            mode_map(modes, required=False)
    for language, flags in record.get("directionFlags", {}).items():
        fail_unless(language in languages, "Invalid flags language")
        strings(flags, "directionFlags")


def variables(text):
    names = VARIABLE.findall(text)
    body = VARIABLE.sub("", text)
    fail_unless("{" not in body and "}" not in body, "Invalid template braces")
    return names


def read_templates(root=ROOT):
    result = []
    used_ids = set()
    paths = [*(root / "data/templates").glob("*.jsonl"), *(root / "data/entertainment/templates").glob("*.jsonl"),
             *(root / "data/hybrid/templates").glob("*.jsonl")]
    for path in sorted(paths):
        for _, line, template in read_entries(path):
            try:
                fail_unless(ID.fullmatch(template["id"]) and template["id"] not in used_ids, "Duplicate/invalid template ID")
                language_pair(template["direction"])
                fail_unless(CATEGORY.fullmatch(template["category"]) and type(template["priority"]) is int, "Invalid template metadata")
                string(template["pattern"], "pattern")
                slots = template["slots"]
                names = variables(template["pattern"])
                fail_unless(0 < len(names) <= 4 and len(names) == len(slots) and set(names) == slots.keys()
                            and set(slots.values()) <= SLOTS, "Invalid template slots")
                mode_map(template["modes"])
                for value in template["modes"].values():
                    fail_unless(set(variables(value)) == slots.keys(), "Output must preserve input slots")
                used_ids.add(template["id"])
                result.append(template)
            except (KeyError, TypeError, ValueError) as error:
                raise ValueError(f"{path}:{line}: {error}") from error
    return sorted(result, key=lambda template: (-template["priority"], template["id"]))


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as file:
        json.dump(value, file, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        file.write("\n")
