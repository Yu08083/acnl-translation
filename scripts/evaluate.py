import argparse
import json
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

from model import ROOT, read_entries

sys.path.insert(0, str(ROOT / "clients/python"))

from hybrid import DEPTHS, HybridDictionary


def status(case, translation):
    if translation in case["accepted"]:
        return "correct"
    if translation == case["input"]:
        return "untranslated"
    if case.get("preserve"):
        return "overtranslated"
    return "mistranslated"


def run(dictionary_path, cases, resources=None):
    profiles = {}
    for profile in DEPTHS:
        dictionary = HybridDictionary(dictionary_path, result_cache=0, resources=resources)
        groups, counts, timings = defaultdict(Counter), Counter(), []
        intended, methods = defaultdict(Counter), Counter()
        used_cases = []
        for case in cases:
            begin = time.perf_counter_ns()
            result = dictionary.translate(case["input"], case["direction"], profile=profile,
                                          context=case.get("context", ()), corrections=case.get("corrections", False),
                                          max_units=case.get("maxUnits"), conversation=case.get("conversation"),
                                          speaker=case.get("speaker"), max_ms=2500)
            timings.append((time.perf_counter_ns() - begin) / 1e6)
            verdict = status(case, result["text"])
            groups[case["group"]][verdict] += 1
            counts[verdict] += 1
            intended["preserve" if case.get("preserve") else "translate"][verdict] += 1
            methods[result["strategy"]] += 1
            if verdict != "correct":
                used_cases.append({"id": case["id"], "method": result["strategy"], "text": result["text"], "status": verdict})
        profiles[profile] = {"counts": dict(counts), "groups": {key: dict(values) for key, values in groups.items()},
                             "intended": {key: dict(values) for key, values in intended.items()}, "methods": dict(methods),
                             "medianMs": round(statistics.median(timings), 3), "maxMs": round(max(timings), 3), "mismatches": used_cases}
    return {"cases": len(cases), "method": "accepted-rendering match", "profiles": profiles}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dictionary", type=Path, default=ROOT / "docs/api/v1")
    parser.add_argument("--split", choices=("development", "tuning", "holdout", "short-chat", "transfer-v1.2", "composition-probes-v1.2"), default="holdout")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    path = ROOT / "tests/evaluation" / f"{args.split}.jsonl"
    cases = [case for _, _, case in read_entries(path)]
    report = {"dataset": args.split, **run(args.dictionary, cases)}
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
