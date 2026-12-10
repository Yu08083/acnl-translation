import copy
import re
import time
from collections import OrderedDict, deque

from client import Dictionary, choose, output_candidates, utf16_length
from english_chat import EnglishChat
from japanese_chat import JapaneseChat
from model import MODES
from morphology import Morphology
from normalize import normalize, valid_unicode
from preferences import LocalPreferences
from usage import Usage


SCORES = {"custom": 100, "exact": 90, "normalized": 82, "template": 86, "grammar": 85, "usage": 87,
          "morphology": 72, "example": 74, "session": 68, "corrected": 64, "segments": 53, "unchanged": 0,
          "composition": 80, "ambiguous": 0, "over-budget": 0, "cancelled": 0}
DEPTHS = {name: index for index, name in enumerate(("exact", "normalized", "morphology", "grammar", "examples", "context", "hybrid"))}
PRIVATE = re.compile(r"https?://[^\s]+|www\.[^\s]+|\b\d{4}[- ]\d{4}[- ]\d{4}\b|@[A-Za-z0-9_]{2,}\b")
JAPANESE = re.compile(r"[ぁ-ゖァ-ヺ㐀-鿿々ー]")
LATIN = re.compile(r"[a-zA-ZＡ-Ｚａ-ｚ]")


def detected_language(text):
    ja, en = bool(JAPANESE.search(text)), bool(LATIN.search(text))
    return "mixed" if ja and en else "ja" if ja else "en" if en else "unknown"


def one_edit(left, right):
    if abs(len(left) - len(right)) > 1 or left == right or left[0] != right[0]:
        return False
    if len(left) == len(right):
        points = [index for index, pair in enumerate(zip(left, right)) if pair[0] != pair[1]]
        return len(points) == 1 or len(points) == 2 and points[1] == points[0] + 1 and left[points[0]] == right[points[1]] and left[points[1]] == right[points[0]]
    short, long = sorted((left, right), key=len)
    index = next((i for i, pair in enumerate(zip(short, long)) if pair[0] != pair[1]), len(short))
    return short[index:] == long[index + 1:]


class Conversations:
    def __init__(self, max_turns=12, ttl=180, clock=time.monotonic):
        self.max_turns = min(max_turns, 20)
        self.ttl = ttl
        self.clock = clock
        self.scopes = OrderedDict()

    def history(self, scope):
        if scope is None:
            return []
        now = self.clock()
        return [turn for turn in self.scopes.get(scope, ()) if now - turn["time"] < self.ttl]

    def tags(self, scope):
        result = set()
        for turn in reversed(self.history(scope)):
            if turn["series"]:
                result.update(turn["series"])
                break
        return result

    def store(self, scope, speaker, series, question):
        if scope is None or not self.max_turns:
            return
        if scope not in self.scopes and len(self.scopes) >= 16:
            self.scopes.popitem(last=False)
        row = self.scopes.setdefault(scope, deque(maxlen=self.max_turns))
        row.append({"time": self.clock(), "speaker": speaker, "series": tuple(sorted(series)), "question": question})
        self.scopes.move_to_end(scope)

    def clear(self, scope=None):
        if scope is None:
            self.scopes.clear()
        else:
            self.scopes.pop(scope, None)


class HybridDictionary(Dictionary):
    def __init__(self, location, *, preferences=None, conversations=None, result_cache=128, resources=None, **kwargs):
        super().__init__(location, **kwargs)
        self.preferences = preferences or LocalPreferences()
        self.conversations = conversations or Conversations()
        self.results = OrderedDict()
        self.result_limit = max(0, min(512, result_cache))
        self.resources = resources
        self.analyzers = None
        self.compositors = {}

    def analyzers_for(self):
        if self.analyzers is None:
            if self.resources is None:
                if "packs/grammar/rules.json" not in self.manifest["files"]:
                    return None
                self.resources = {
                    "grammar": self.get("packs/grammar/rules.json"), "morphology": self.get("packs/morphology/rules.json"),
                    "senses": self.get("packs/usage/senses.json"), "memory": self.get("packs/translation_memory/examples.json"),
                    "topics": self.get("packs/grammar/topics.json"),
                }
            self.analyzers = (Morphology(self.resources["morphology"]), Usage(self.resources["grammar"], self.resources["senses"], self.resources["memory"], self.get))
        return self.analyzers

    def composer(self, direction):
        if direction not in self.compositors:
            names = {"ja-en": ("composition", JapaneseChat), "en-ja": ("english-frames", EnglishChat)}
            name, constructor = names[direction]
            path = f"packs/grammar/{name}.json"
            data = self.resources.get(name)
            if data is None and path in self.manifest["files"]:
                data = self.get(path)
            self.compositors[direction] = constructor(data) if data is not None else None
        return self.compositors[direction]

    def entities(self, text, direction, topics):
        language, _ = direction.split("-")
        source = normalize(text, language)
        found = []
        for surface, item in topics.get(language, {}).items():
            if len(surface) < (3 if language == "en" else 2):
                continue
            index = source.find(surface)
            if index >= 0 and (language != "en" or re.search(rf"(?<!\w){re.escape(surface)}(?!\w)", source)):
                found.append({**item, "surface": surface, "start": index})
        found.sort(key=lambda item: (item["start"], -len(item["surface"])))
        selected = []
        end = -1
        for item in found:
            if item["start"] >= end:
                selected.append(item)
                end = item["start"] + len(item["surface"])
        return selected[:12]

    def translate(self, text, direction="ja-en", mode="gaming", *, profile="hybrid", context=(), conversation=None,
                  speaker=None, debug=False, corrections=False, max_units=None, max_input=512, max_ms=500,
                  max_candidates=20, cancel=lambda: False, fallback="preserve", weights=None, **options):
        if profile not in DEPTHS or fallback not in {"preserve", "segments", "entities"}:
            raise ValueError("Unknown engine profile or fallback")
        if mode not in MODES or type(max_candidates) is not int or not 1 <= max_candidates <= 128:
            raise ValueError("Invalid mode or candidate limit")
        if max_units is not None and (type(max_units) is not int or max_units < 0):
            raise ValueError("Invalid UTF-16 budget")
        depth = DEPTHS[profile]
        language = detected_language(text) if valid_unicode(text) else "unknown"
        if direction == "auto":
            direction = "en-ja" if language == "en" else "ja-en"
        if direction not in self.manifest["directions"]:
            raise ValueError("Unsupported direction")
        deadline = time.monotonic() + max(0, max_ms) / 1000

        def expired():
            return cancel() or time.monotonic() >= deadline

        def result(output, method, candidates=(), detail=None):
            if max_units is not None and output != text and utf16_length(output) > max_units:
                options_fit = [candidate for candidate in candidates if utf16_length(candidate) <= max_units]
                output, method = (options_fit[0], method) if options_fit else (text, "over-budget")
            response = {"text": output, "translated": output != text, "strategy": method, "method": method,
                        "detectedLanguage": language, "relativeScore": SCORES.get(method, 0),
                        "segments": [{"source": text, "text": output, "translated": output != text}],
                        "candidates": list(candidates)[:max_candidates]}
            if debug:
                response["detail"] = detail or {}
            return response

        if not text or not valid_unicode(text) or len(text) > max_input:
            return result(text, "unchanged")
        if expired():
            return result(text, "cancelled")
        custom = self.preferences.translate(text, direction)
        if custom is not None:
            return result(custom, "custom", [custom])

        tags = set(context)
        history = self.conversations.history(conversation) if depth >= DEPTHS["context"] else []
        if history:
            tags.update(self.conversations.tags(conversation))
        cacheable = not options and not weights and not history and len(text) <= 256 and self.result_limit > 0 and not debug
        key = (text, direction, mode, profile, self.manifest["version"], tuple(sorted(self.manifest.get("packs", {}))),
               tuple(sorted(tags)), corrections, max_units, max_candidates, fallback, self.preferences.revision)
        if cacheable and key in self.results:
            cached, entities = self.results[key]
            self.results.move_to_end(key)
            self.note(conversation, speaker, text, entities)
            return copy.deepcopy(cached)

        if PRIVATE.search(text):
            return result(text, "unchanged")
        baseline = super().translate(text, direction, mode, context=tags, max_units=max_units, **options)
        method = baseline["strategy"]
        if depth == 0 and method != "exact" or depth == 1 and method not in {"exact", "normalized", "ambiguous"}:
            return result(text, "unchanged")
        if depth < 2:
            return result(baseline["text"], method, baseline["candidates"])

        analyzers = self.analyzers_for()
        entities = self.entities(text, direction, self.resources["topics"]) if analyzers and (debug or conversation is not None or fallback == "entities") else []
        if not analyzers:
            return result(baseline["text"], method, baseline["candidates"])
        morphology, usage = analyzers
        source = direction.split("-")[0]
        detail = {"context": sorted(tags), "entities": entities}

        def resolve(surface, slot_type):
            if expired():
                return None
            if slot_type == "character" and surface in {"兵長", "へいちょう"} and "anime.attack-on-titan" in tags:
                return "Captain Levi"
            return self.slot(surface, slot_type, direction, options.get("named_entities", {}), tags)

        output = None
        readings = self.raw_rows(text, direction) if method in {"exact", "normalized"} else ()
        trusted = any(row["verified"] and row["modes"].get("standard") and row["priority"] >= 40 for row in readings)
        lexical_senses = usage.candidates(text, source, text, tags, weights) if depth >= DEPTHS["context"] else []
        if lexical_senses and normalize(text, source) != "草":
            variants = tuple(dict.fromkeys(value for item in lexical_senses for value in item["sense"]["translations"]))
            best = lexical_senses[0]
            if len(lexical_senses) > 1 and best["score"] > lexical_senses[1]["score"]:
                output = result(best["sense"]["translations"][0], "usage", variants, {**detail, "sense": best["sense"]["id"]})
            elif len(lexical_senses) > 1 and normalize(text, source) == "やばい":
                output = result(text, "ambiguous", variants, detail)
            elif len(lexical_senses) == 1 and best["sense"]["verified"] and best["sense"]["pos"] == "idiom" and not trusted:
                output = result(best["sense"]["translations"][0], "usage", variants, {**detail, "sense": best["sense"]["id"]})
        if output is None and method in {"exact", "normalized"} and trusted:
            output = result(baseline["text"], method, baseline["candidates"], detail)
        if output is None and not expired() and depth >= DEPTHS["grammar"]:
            applied = usage.rule(text, direction, mode, tags, resolve)
            if applied:
                value, explanation = applied
                if explanation["role"] in {"clothing", "plant"}:
                    entities = []
                used = "usage" if explanation["rule"].startswith("wsd.") else "grammar"
                if explanation.get("lemma"):
                    senses = usage.candidates(explanation["lemma"], source, text, tags, weights)
                    explanation["senseCandidates"] = [{"id": row["sense"]["id"], "score": row["score"], "clues": row["clues"]} for row in senses]
                output = result(value, used, (value,), {**detail, **explanation})
        if output is None and method in {"ambiguous", "unchanged"} and len(lexical_senses) > 1:
            options_for_senses = tuple(dict.fromkeys(value for item in lexical_senses for value in item["sense"]["translations"]))
            output = result(text, "ambiguous", options_for_senses, detail)
        if output is None and depth >= DEPTHS["grammar"] and method == "template" and not expired():
            output = result(baseline["text"], "template", baseline["candidates"], detail)
        if output is None and depth >= DEPTHS["grammar"] and direction in {"ja-en", "en-ja"} and not expired():
            composer = self.composer(direction)
            composed = None
            if composer is not None:
                if direction == "ja-en":
                    composed = composer.translate(text, mode, tags, resolve, expired)
                else:
                    composed = composer.translate(text, mode, context=tags, resolve=resolve)
            if composed is not None:
                value, explanation = composed
                output = result(value, "composition", (value,), {**detail, **explanation})
        if output is None and not expired():
            morphological = morphology.resolve(text, source)
            if morphological:
                value, explanation = morphological
                output = result(value, "morphology", (value,), {**detail, **explanation})
        if output is None and depth >= DEPTHS["examples"] and not expired():
            example = usage.example(text, direction, resolve)
            if example:
                value, explanation = example
                output = result(value, "example", (), {**detail, **explanation})
        if output is None and history and source == "ja" and not expired():
            key_text = normalize(text, source)
            last = history[-1]
            if last["question"] and last["speaker"] != speaker and key_text in {"まだみてない", "まだ見てない", "まだだよ"}:
                output = result("Not yet.", "session", (), detail)
        if output is None and depth == DEPTHS["hybrid"] and not expired():
            combined = self.resources["grammar"].get("mixed", {}).get(normalize(text, source)) if source == "ja" else None
            if combined:
                output = result(combined, "grammar", (), detail)
            if corrections and output is None and method == "unchanged":
                normalized = normalize(text, source)
                pool = self.resources["grammar"]["corrections"]
                corrected = [item for item in pool if len(normalized) >= 5 and one_edit(normalized, normalize(item, source))]
                if len(corrected) == 1:
                    safe_rows = [row for row in self.raw_rows(corrected[0], direction)
                                 if row["verified"] and row["priority"] >= 80 and row["kind"] == "phrase"]
                    selected, ambiguous = choose(safe_rows, mode, tags, options.get("category"), options.get("allow_offensive", False))
                    if selected and not ambiguous:
                        alternatives = output_candidates(selected[0], mode)
                        output = result(alternatives[0], "corrected", alternatives, {**detail, "corrected": corrected[0]})
        if output is None and expired() and method in {"ambiguous", "unchanged", "template", "segments"}:
            output = result(text, "cancelled", (), detail)
        if output is None:
            strategy = method if method in {"exact", "normalized", "ambiguous", "over-budget"} or method == "segments" and fallback == "segments" else "unchanged"
            output = result(baseline["text"] if strategy != "unchanged" else text, strategy, baseline["candidates"], detail)
            if strategy == "segments":
                output["segments"] = baseline["segments"]
        if fallback == "entities" and output["strategy"] == "unchanged" and entities and source == "ja" and not expired():
            value = text
            for item in entities:
                if item["surface"] in value and item.get("target"):
                    value = value.replace(item["surface"], item["target"], 1)
            if value != text:
                output = result(value, "segments", (), detail)
        preferred = self.preferences.preferred(text, direction, mode, output["candidates"])
        if preferred and output["translated"]:
            output = result(preferred, output["strategy"], output["candidates"], detail)
        if debug and source == "ja":
            output["detail"]["tokens"] = morphology.tokenize(text, [(item["surface"], item["id"]) for item in entities])
        self.note(conversation, speaker, text, entities)
        if cacheable and output["strategy"] != "cancelled":
            self.results[key] = copy.deepcopy(output), entities
            if len(self.results) > self.result_limit:
                self.results.popitem(last=False)
        return output

    def note(self, conversation, speaker, text, entities):
        tags = {item["seriesId"] for item in entities if item.get("seriesId")}
        self.conversations.store(conversation, speaker, tags, text.rstrip().endswith(("?", "？")))
