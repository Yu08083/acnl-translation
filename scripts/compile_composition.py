import json
import sys
from collections import defaultdict

from model import ROOT, SLOTS, fail_unless
from normalize import normalize

sys.path.insert(0, str(ROOT / "clients/python"))

from morphology import paradigms


ASPECTS = {
    "plain", "past", "negative", "past_negative", "progressive", "perfect_negative", "potential",
    "potential_negative", "want", "permission", "prohibition", "volitional", "past_progressive",
    "polite", "polite_past", "never", "just", "request", "polite_request", "unnecessary", "obligation", "potential_past_negative",
}


def jp_forms(verb):
    forms = paradigms(verb)
    progressive = forms["progressive"]
    return {**forms, "progressive_polite": forms["progressive_polite"], "request": progressive[:-1],
            "polite_request": progressive[:-1] + "ください", "prohibition": forms["must_not"],
            "potential_past_negative": forms["potential_negative"][:-2] + "なかった"}


def compile_composition(path):
    source = json.loads(path.read_text(encoding="utf-8"))
    fail_unless(source["version"] == 1, "Unsupported composition data")
    compiled = {key: {normalize(ja, "ja"): value for ja, value in source[key].items()}
                for key in ("subjects", "times", "adverbs", "colors")}
    compiled["nouns"] = {kind: {normalize(ja, "ja"): {**item, **({"counters": [normalize(counter, "ja") for counter in item["counters"]]} if "counters" in item else {})}
                                 for ja, item in entries.items()}
                         for kind, entries in source["nouns"].items()}
    for kind, parents in source.get("nounKinds", {}).items():
        own = compiled["nouns"].get(kind, {})
        compiled["nouns"][kind] = {**own, **{word: item for parent in parents for word, item in compiled["nouns"][parent].items()}}
    forms = defaultdict(list)
    predicates = {}
    for verb in source["verbs"]:
        available = set(verb.get("aspects", ASPECTS))
        fail_unless(available <= ASPECTS, f"Unsupported aspect for {verb['ja']}")
        surfaces = [jp_forms(verb), *(jp_forms({**verb, **reading}) for reading in verb.get("readings", ()))]
        for predicate in verb["predicates"]:
            name = predicate["id"]
            fail_unless(name not in predicates and set(predicate["english"]) == {"base", "past", "participle", "third", "progressive"},
                        f"Invalid predicate {name}")
            for index, argument in enumerate(predicate["arguments"]):
                kind = argument["kind"]
                fail_unless(kind in compiled["nouns"] or kind in SLOTS or kind in {"price", "hour"}, f"Unknown argument kind {kind}")
                fail_unless(not argument.get("bare") or index == len(predicate["arguments"]) - 1,
                            f"Only the final argument may omit its particle in {name}")
            predicates[name] = predicate
            own_aspects = available & set(predicate.get("aspects", ASPECTS))
            variants = []
            for reading in surfaces:
                for generated, surface in reading.items():
                    aspect = "progressive" if generated == "progressive_polite" else generated
                    if aspect not in own_aspects:
                        continue
                    variants.append((surface, aspect, aspect == "permission"))
                    if aspect in {"polite", "polite_past", "potential", "potential_negative"}:
                        variants.append((surface + "か", aspect, True))
            for aspect, extra in verb.get("variants", {}).items():
                if aspect in own_aspects:
                    variants.extend((surface, aspect, aspect == "permission") for surface in extra)
            for surface, aspect, question in sorted(set(variants)):
                forms[normalize(surface, "ja")].append({"id": name, "aspect": aspect, **({"question": True} if question else {})})
    return {"version": 1, **compiled, "predicates": predicates, "forms": dict(forms)}
