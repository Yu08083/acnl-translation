import hashlib
import json
import re
import sys
import urllib.request
from collections import OrderedDict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from generate_manifest import validate_manifest
from model import MODES, VARIABLE, fallback_mode
from normalize import MAX_INPUT, bucket, language_pair, normalize, valid_unicode


SLOT_NUMBER = {
    "quantity": r"[0-9]{1,9}", "number": r"[0-9]{1,9}",
    "money": r"[0-9]{1,9}(?:[.,][0-9]{3})?", "time": r"[0-9]{1,3}(?::[0-5][0-9])?",
    "date": r"[0-9]{1,4}(?:[-/][0-9]{1,2}){1,2}",
}
SLOT_CATEGORIES = {
    "item": ("acnl.items", "acnl.furniture", "acnl.clothing", "acnl.tools", "acnl.flowers", "acnl.fruit", "acnl.fish",
             "acnl.insects", "acnl.sea_creatures", "acnl.fossils", "acnl.gyroids", "acnl.plants", "acnl.ore", "acnl.shells", "acnl.food"),
    "resident": ("acnl.villagers",), "npc": ("acnl.npcs",),
    "place": ("acnl.facilities", "acnl.island", "places", "location", "domain.geography"),
    "color": ("colors", "color"), "action": ("actions", "action"), "state": ("states", "state"),
    "anime": ("media.anime",), "character": ("media.character",), "manga": ("media.manga",),
    "light_novel": ("media.light_novel",), "work": ("media.anime", "media.manga", "media.light_novel"),
    "game": ("domain.gaming.titles",), "food": ("domain.food", "acnl.food", "acnl.fruit"),
    "person": ("domain.names", "domain.people", "media.character", "acnl.villagers", "acnl.npcs"),
    "song": ("domain.music.songs",), "artist": ("domain.music.artists",), "film": ("domain.movies",),
    "species": ("domain.animals", "domain.plants"), "animal": ("domain.animals",), "team": ("domain.sports",), "brand": ("domain.brands",),
}
GARDENING = re.compile(r"(?:雑草|草むしり|草を(?:抜|刈)|草が(?:生|伸)|草の(?:種|苗)|庭の草|村の草|草を(?:植|取))")
SEPARATORS = re.compile(r"([\r\n]+|[。！？!?;；]+[ \t]*|\s+[|/]\s+)")
NAMED_TYPES = {"name", "player", "town", "npc", "resident", "place"}


def template_parts(pattern):
    fields = VARIABLE.split(pattern)
    return fields[::2], fields[1::2]


def capture_slots(parts, text, slots, resolve):
    literals, names = parts
    if not text.startswith(literals[0]) or not text.endswith(literals[-1]):
        return None
    remaining = 48
    values = {}

    def search(index, start):
        nonlocal remaining
        if index == len(names):
            return start == len(text)
        name, delimiter = names[index], literals[index + 1]
        if index + 1 == len(names):
            ends = (len(text) - len(delimiter),)
        else:
            ends = (end for end in range(start + 1, min(len(text), start + 120) + 1) if text.startswith(delimiter, end))
        for end in ends:
            if not 0 < end - start <= 120 or not remaining:
                continue
            remaining -= 1
            value = resolve(text[start:end], slots[name])
            if value is not None:
                values[name] = value
                if search(index + 1, end + len(delimiter)):
                    return True
                values.pop(name)
        return False

    return values if search(0, len(literals[0])) else None


def output_candidates(row, mode):
    values = [fallback_mode(row, mode), *row["modes"].values(), *row.get("alternatives", ())]
    return list(dict.fromkeys(values))


def choose(rows, mode, context, category, allow_offensive):
    eligible = []
    for row in rows:
        tags = set(row.get("context", ())) | {row["category"]}
        flags = row.get("flags", ())
        if category and row["category"] != category:
            continue
        if "offensive" in flags and not allow_offensive:
            continue
        if "context-required" in flags and not tags & context:
            continue
        if "botany" in context and "laughter" in tags:
            continue
        eligible.append(((len(tags & context), row["priority"], row.get("rank", row["priority"])), row))
    if not eligible:
        return [], False
    eligible.sort(key=lambda pair: pair[0], reverse=True)
    first = eligible[0][0]
    leaders = [row for score, row in eligible if score == first]
    distinct = {fallback_mode(row, mode) for row in leaders}
    series = {row.get("seriesId") for row in leaders if row.get("entityType") == "character"}
    return [row for _, row in eligible], len(distinct) > 1 or len(series) > 1


def utf16_length(text):
    return len(text.encode("utf-16-le")) // 2


class Dictionary:
    def __init__(self, location, cache_bytes=8 * 1024 * 1024):
        self.location = str(location)
        self.remote = self.location.startswith(("https://", "http://"))
        self.cache_bytes = max(0, cache_bytes)
        self.cache = OrderedDict()
        self.cached_bytes = 0
        self.manifest = validate_manifest(json.loads(self.read("manifest.json", 8 * 1024 * 1024)))
        self.template_index = None

    def read(self, relative, limit):
        if self.remote:
            request = urllib.request.Request(f"{self.location.rstrip('/')}/{relative}", headers={"Cache-Control": "no-cache"})
            with urllib.request.urlopen(request, timeout=20) as response:
                contents = response.read(limit + 1)
        else:
            with (Path(self.location) / relative).open("rb") as file:
                contents = file.read(limit + 1)
        if len(contents) > limit:
            raise ValueError(f"File exceeds size limit: {relative}")
        return contents

    def get(self, path):
        if path in self.cache:
            self.cache.move_to_end(path)
            return self.cache[path][0]
        detail = self.manifest["files"][path]
        data = self.read(path, detail["size"])
        if len(data) != detail["size"] or hashlib.sha256(data).hexdigest() != detail["sha256"]:
            raise ValueError(f"Dictionary checksum mismatch: {path}")
        value = json.loads(data)
        if len(data) <= self.cache_bytes:
            while self.cached_bytes + len(data) > self.cache_bytes:
                _, (_, size) = self.cache.popitem(last=False)
                self.cached_bytes -= size
            self.cache[path] = value, len(data)
            self.cached_bytes += len(data)
        return value

    def raw_rows(self, text, direction, exact=False):
        source, _ = language_pair(direction)
        key = text if exact else normalize(text, source)
        paths = self.manifest["directions"][direction]["rawShards" if exact else "shards"]
        path = paths.get(bucket(key))
        return self.get(path).get(key, ()) if path else ()

    def search(self, text, direction="ja-en", category=None):
        if len(text) > MAX_INPUT or not valid_unicode(text):
            return []
        return [row for row in self.raw_rows(text, direction) if not category or row["category"] == category]

    def templates(self, direction):
        if self.template_index is None:
            self.template_index = {}
            for template in self.get("templates.json"):
                language, _ = language_pair(template["direction"])
                pattern = template["pattern"]
                rules = self.template_index.setdefault(template["direction"], [])
                rules.append((template, template_parts(pattern), template_parts(normalize(pattern, language))))
        return self.template_index.get(direction, ())

    def slot(self, text, slot_type, direction, names, context):
        source, _ = language_pair(direction)
        normalized = normalize(text, source)
        if slot_type == "quantity_plural":
            return normalized if re.fullmatch(r"[0-9]{1,6}", normalized) and int(normalized) >= 2 else None
        if slot_type in SLOT_NUMBER:
            return normalized if re.fullmatch(SLOT_NUMBER[slot_type], normalized) else None
        if slot_type in NAMED_TYPES:
            supplied = names.get(slot_type, {})
            if text in supplied:
                return supplied[text]
        paths = SLOT_CATEGORIES.get(slot_type, ())
        if slot_type == "name":
            paths = (*SLOT_CATEGORIES["resident"], *SLOT_CATEGORIES["npc"])
        matches = [row for row in self.raw_rows(text, direction) if slot_type in row.get("slotTypes", ())
                   or any(row["category"] == path or row["category"].startswith(path + ".") for path in paths)]
        same_surface = [row for row in matches if row["source"] == text]
        if same_surface:
            matches = same_surface
        rows, ambiguous = choose(matches, "standard", context, None, False)
        return fallback_mode(rows[0], "standard") if rows and not ambiguous else None

    def apply_template(self, text, direction, mode, names, context):
        source, _ = language_pair(direction)
        has_names = any(names.values())
        normalized = normalize(text, source)
        def resolve(value, slot_type):
            return self.slot(value, slot_type, direction, names, context)

        question = text.rstrip().endswith(("?", "？"))
        for exact in (True, False):
            if not exact and has_names:
                break
            for template, exact_rule, normalized_rule in self.templates(direction):
                if question != template["pattern"].endswith(("?", "？")):
                    continue
                parts, value = (exact_rule, text) if exact else (normalized_rule, normalized)
                values = capture_slots(parts, value, template["slots"], resolve)
                if values is None:
                    continue
                candidates = [VARIABLE.sub(lambda match: values[match[1]], value) for value in output_candidates(template, mode)]
                return candidates, template["id"]
        return [], None

    def translate(self, text, direction="ja-en", mode="gaming", *, context=(), category=None,
                  allow_offensive=False, max_units=None, named_entities=None):
        if direction not in self.manifest["directions"] or mode not in MODES:
            raise ValueError("Unsupported direction or mode")
        if max_units is not None and (type(max_units) is not int or max_units < 0):
            raise ValueError("Invalid UTF-16 budget")
        if not text or len(text) > MAX_INPUT or not valid_unicode(text):
            return {"text": text, "translated": False, "strategy": "unchanged", "segments": [{"source": text, "text": text, "translated": False}], "candidates": []}
        tags = set(context)
        if direction.startswith("ja-") and GARDENING.search(text):
            tags.add("botany")

        def choose_candidate(candidates):
            if max_units is None:
                return next(iter(candidates), None)
            return next((candidate for candidate in candidates if utf16_length(candidate) <= max_units), None)

        def entry_match(value, *, phrases_only=False):
            for exact in (True, False):
                raw = self.raw_rows(value, direction, exact)
                expected = [row for row in raw if not phrases_only or row["kind"] == "phrase"]
                rows, ambiguous = choose(expected, mode, tags, category, allow_offensive)
                if not rows:
                    continue
                if exact and not category and all("community-label" in row.get("flags", ()) for row in rows) and not any(
                    tags.intersection(row.get("context", ())) for row in rows
                ):
                    continue
                if ambiguous:
                    options = list(dict.fromkeys(fallback_mode(row, mode) for row in rows[:64]))
                    return value, "ambiguous", options
                candidates = output_candidates(rows[0], mode)
                translation = choose_candidate(candidates)
                if translation is not None:
                    return translation, "exact" if exact or any(row["source"] == value for row in rows) else "normalized", candidates
                return value, "over-budget", candidates
            return value, "unchanged", []

        output, strategy, candidates = entry_match(text)
        if strategy == "unchanged":
            candidates, template = self.apply_template(text, direction, mode, named_entities or {}, tags)
            selected = choose_candidate(candidates)
            if selected is not None:
                output, strategy = selected, "template"
        segments = [{"source": text, "text": output, "translated": output != text}]
        if strategy == "unchanged":
            parts = SEPARATORS.split(text)
            if len(parts) > 1:
                split_segments = []
                for index, part in enumerate(parts):
                    if not part:
                        continue
                    value = part.strip()
                    translated, _, _ = entry_match(value, phrases_only=True) if index % 2 == 0 and value else (value, "unchanged", [])
                    result = part.replace(value, translated, 1) if value else part
                    split_segments.append({"source": part, "text": result, "translated": result != part})
                joined = "".join(part["text"] for part in split_segments)
                if joined != text and (max_units is None or utf16_length(joined) <= max_units):
                    output, strategy, segments = joined, "segments", split_segments
        return {"text": output, "translated": output != text, "strategy": strategy, "segments": segments, "candidates": candidates}
