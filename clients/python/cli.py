import argparse
import json
import sys
from pathlib import Path

from hybrid import DEPTHS, HybridDictionary
from model import ROOT
from preferences import LocalPreferences
from providers import MockProvider, TranslationRouter
from update import read_pointer


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dictionary", default=str(ROOT / "docs/api/v1"))
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--direction", default="ja-en")
    parser.add_argument("--mode", default="gaming", choices=("standard", "casual", "compact", "gaming", "formal", "literal"))
    parser.add_argument("--profile", choices=DEPTHS, default="hybrid")
    parser.add_argument("--engine", choices=("local", "hybrid", "online", "compare"), default="local")
    parser.add_argument("--consent-online", action="store_true")
    parser.add_argument("--mock-text")
    parser.add_argument("--preferences", type=Path)
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--correct-typos", action="store_true")
    parser.add_argument("--category")
    parser.add_argument("--context", action="append", default=[])
    parser.add_argument("--max-units", type=int)
    parser.add_argument("--search", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--allow-offensive", action="store_true")
    parser.add_argument("text", nargs="?")
    args = parser.parse_args()
    try:
        path = read_pointer(args.cache, "current") if args.cache else args.dictionary
        if path is None:
            raise ValueError("No offline dictionary")
        dictionary = HybridDictionary(path, preferences=LocalPreferences(args.preferences))
        provider = MockProvider(lambda request: args.mock_text) if args.mock_text is not None else None
        router = TranslationRouter(dictionary, provider=provider)
        source = [args.text] if args.text is not None else (line.rstrip("\r\n") for line in sys.stdin)
        for line in source:
            if args.search:
                result = dictionary.search(line, args.direction, args.category)
                print(json.dumps(result, ensure_ascii=False))
            else:
                result = router.translate(line, args.direction, args.mode, engine=args.engine, consent=args.consent_online,
                                          context=args.context, category=args.category, max_units=args.max_units,
                                          allow_offensive=args.allow_offensive, profile=args.profile, debug=args.debug,
                                          corrections=args.correct_typos)
                print(json.dumps(result, ensure_ascii=False) if args.json else result["text"])
    except (OSError, KeyError, ValueError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
