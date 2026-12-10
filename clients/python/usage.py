import re
from collections import defaultdict

from client import capture_slots, template_parts
from model import VARIABLE, fallback_mode
from normalize import bucket, normalize


def question_mark(text):
    return bool(re.search(r"[?？][!?！？]*\s*$", text))


class Usage:
    def __init__(self, grammar, senses, memory, loader=None):
        self.grammar = grammar
        self.classes = {key: {normalize(word, "ja"): result for word, result in group.items()}
                        for key, group in grammar["classes"].items()}
        self.rules = defaultdict(list)
        for rule in grammar["rules"]:
            direction = rule.get("direction", "ja-en")
            language = direction.split("-")[0]
            for pattern in rule["patterns"]:
                self.rules[direction].append((rule, pattern, template_parts(normalize(pattern, language))))
        self.senses = defaultdict(list)
        self.shards = senses.get("shards", {}) if isinstance(senses, dict) else {}
        self.loader = loader
        if not isinstance(senses, dict):
            for sense in senses:
                language = sense["lang"]
                self.senses[language, normalize(sense["lemma"], language)].append(sense)
        self.memory = []
        for example in memory:
            source, target = example["direction"].split("-")
            phrase, translation = example[source], example[target]
            slot = example["slot"]
            pattern = phrase.replace(slot[source], "{value}", 1)
            output = translation.replace(slot[target], "{value}", 1)
            if pattern != phrase and output != translation:
                self.memory.append((example, template_parts(normalize(pattern, source)), output))

    def candidates(self, lemma, language, text="", tags=(), weights=None):
        key = normalize(lemma, language)
        original = normalize(text, language)
        weights = {"clues": 5, "context": 3, "verified": 1, **(weights or {})}
        candidates = []
        lookup = f"{language}:{key}"
        path = self.shards.get(bucket(lookup))
        senses = self.loader(path).get(lookup, ()) if path and self.loader else self.senses.get((language, key), ())
        for sense in senses:
            clues = [word for word in sense.get("cues", ()) if normalize(word, language) in original]
            matched = set(tags) & set(sense.get("tags", ()))
            score = weights["clues"] * len(clues) + weights["context"] * len(matched)
            if score:
                score += weights["verified"] * int(sense.get("verified", False))
            candidates.append({"sense": sense, "score": score, "clues": clues, "context": sorted(matched)})
        return sorted(candidates, key=lambda candidate: (-candidate["score"], candidate["sense"]["id"]))

    def rule(self, text, direction, mode, context, resolve, *, maximum_rules=240):
        normalized = normalize(text, direction.split("-")[0])
        is_question = question_mark(text)
        for rule, pattern, parts in self.rules[direction][:maximum_rules]:
            if set(rule.get("block", ())) & set(context):
                continue
            if is_question != question_mark(pattern) and not pattern.endswith(("ますか", "ですか")):
                continue

            def value(surface, slot_type):
                if slot_type in self.classes:
                    if slot_type == "camera" and surface == "写真" and mode in {"gaming", "compact", "casual"}:
                        return "a pic"
                    return self.classes[slot_type].get(surface)
                if slot_type == "quantity_plural":
                    return surface if len(surface) <= 6 and surface.isascii() and surface.isdigit() and int(surface) >= 2 else None
                if slot_type == "weed_verb":
                    return {"抜く": "Pull", "抜いた": "Pulled", "抜いて": "Pull"}.get(surface)
                if slot_type == "laughter_ending":
                    return "laughter" if surface in {"生えた", "生える", "はえた"} else None
                return resolve(surface, slot_type)

            captures = capture_slots(parts, normalized, rule["types"], value)
            if captures is None:
                continue
            output = rule.get("overrides", {}).get(pattern) or fallback_mode({"modes": rule["output"]}, mode)
            result = VARIABLE.sub(lambda match: captures[match[1]], output)
            return result, {"rule": rule["id"], "lemma": rule.get("lemma"), "role": rule["role"], "arguments": captures}
        return None

    def example(self, text, direction, resolve, maximum_examples=64):
        key = normalize(text, direction.split("-")[0])
        for example, pattern, output in self.memory[:maximum_examples]:
            if example["direction"] != direction:
                continue
            values = capture_slots(pattern, key, {"value": example["slot"]["type"]}, resolve)
            if values is not None:
                return output.replace("{value}", values["value"]), {"example": example["id"], "role": example["role"], "arguments": values}
        return None
