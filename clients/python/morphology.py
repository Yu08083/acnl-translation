import re
from collections import defaultdict

from normalize import normalize


GODAN = {
    "う": ("わ", "い", "え", "お", "って", "った"), "く": ("か", "き", "け", "こ", "いて", "いた"),
    "ぐ": ("が", "ぎ", "げ", "ご", "いで", "いだ"), "す": ("さ", "し", "せ", "そ", "して", "した"),
    "つ": ("た", "ち", "て", "と", "って", "った"), "ぬ": ("な", "に", "ね", "の", "んで", "んだ"),
    "ぶ": ("ば", "び", "べ", "ぼ", "んで", "んだ"), "む": ("ま", "み", "め", "も", "んで", "んだ"),
    "る": ("ら", "り", "れ", "ろ", "って", "った"),
}


def paradigms(verb):
    lemma, verb_class = verb["ja"], verb["class"]
    stem = lemma[:-1]
    if verb_class == "ichidan":
        negative = continuative = stem
        potential = stem + "られ"
        passive = potential
        causative = stem + "させ"
        imperative, volitional, conditional = stem + "ろ", stem + "よう", stem + "れば"
        te, past = stem + "て", stem + "た"
    elif verb_class == "godan":
        a, i, e, o, te_end, ta_end = GODAN[lemma[-1]]
        negative, continuative, potential = stem + a, stem + i, stem + e
        passive, causative = negative + "れ", negative + "せ"
        imperative, volitional, conditional = potential, stem + o + "う", potential + "ば"
        te, past = stem + te_end, stem + ta_end
    else:
        negative, continuative, potential, passive, causative, imperative, volitional, conditional, te, past = verb["stems"]
    te, past = verb.get("te", te), verb.get("ta", past)
    return {
        "plain": lemma, "past": past, "negative": negative + "ない", "past_negative": negative + "なかった",
        "potential": potential + "る", "potential_negative": potential + "ない", "passive": passive + "る",
        "causative": causative + "る", "imperative": imperative, "volitional": volitional,
        "conditional": conditional, "want": continuative + "たい", "excess": continuative + "すぎた",
        "progressive": te + "る", "progressive_polite": te + "いる", "past_progressive": te + "た",
        "perfect_negative": te + "ない", "just": te + "きた", "experiential": past + "ことある",
        "never": past + "ことない", "intention": lemma + "つもり", "maybe": lemma + "かも",
        "presumed": past + "はず", "regret": conditional + "よかった", "obligation": negative + "なきゃ",
        "permission": te + "もいい", "unnecessary": negative + "なくていい", "must_not": te[:-1] + ("じゃ" if te.endswith("で") else "ちゃ") + "だめ",
        "obligation_short": negative + "ないと", "possible_double_negative": potential + "なくもない", "impossible": lemma + "わけない",
        "question": potential + "る?", "polite": continuative + "ます", "polite_past": continuative + "ました",
    }


def english_shape(verb, form):
    base, past, participle, progressive, third = verb["en"]
    phrases = {
        "plain": base, "past": past, "negative": "don't " + base, "past_negative": "didn't " + base,
        "potential": "can " + base, "potential_negative": "can't " + base, "passive": "be " + participle,
        "causative": "make someone " + base, "imperative": base, "volitional": "let's " + base,
        "conditional": "if " + verb.get("subject", "you ") + base, "want": "want to " + base, "excess": past + " too much",
        "progressive": progressive, "progressive_polite": progressive, "past_progressive": "was " + progressive,
        "perfect_negative": "haven't " + participle, "just": "just " + past,
        "experiential": "have " + participle + " before", "never": "have never " + participle,
        "intention": "planning to " + base, "maybe": "might " + base, "presumed": "should have " + participle,
        "regret": "should've " + participle, "obligation": "gotta " + base, "permission": "may " + base,
        "unnecessary": "you don't have to " + base, "must_not": "you mustn't " + base,
        "obligation_short": "I gotta " + base, "possible_double_negative": "I could " + base,
        "impossible": "no way I'm " + progressive, "question": "can you " + base + "?", "polite": base, "polite_past": past,
        "third": third,
    }
    return phrases[form]


def initial_capital(text):
    return text[:1].upper() + text[1:]


class Morphology:
    def __init__(self, resources):
        self.japanese = defaultdict(list)
        self.english = defaultdict(list)
        self.lexemes = defaultdict(list)
        for verb in resources["verbs"]:
            forms = paradigms(verb)
            for form, surface in forms.items():
                key = normalize(surface, "ja")
                if form == "question":
                    key += "?"
                if form == "passive" and forms["potential"] == surface:
                    continue
                self.japanese[key].append((verb, form))
                self.lexemes[key[:1]].append((key, verb["ja"], "verb", form))
                self.english[normalize(english_shape(verb, form), "en")].append((verb, form, surface.rstrip("?")))
            self.english[verb["en"][-1]].append((verb, "third", verb["ja"]))
        for word, lemma, pos in resources["words"]:
            key = normalize(word, "ja")
            self.lexemes[key[:1]].append((key, lemma, pos, "plain"))
        self.adjectives = resources["adjectives"]

    def resolve(self, text, language):
        key = normalize(text, language)
        if language == "ja":
            if text.rstrip().endswith(("?", "？")) and key + "?" in self.japanese:
                key += "?"
            forms = self.japanese.get(key, ())
            results = {initial_capital(english_shape(verb, form)) for verb, form in forms}
            if len(results) == 1:
                return results.pop(), {"lemma": forms[0][0]["ja"], "pos": "verb", "form": forms[0][1]}
            return self.adjective(key, text)
        prefix = re.match(r"^(?:i|you|we|they) ", key)
        if prefix:
            key = key[prefix.end():]
        for short, full in (("wanna ", "want to "), ("gonna ", "planning to "), ("got to ", "gotta "), ("have to ", "gotta ")):
            if key.startswith(short):
                key = full + key[len(short):]
                break
        forms = self.english.get(key, ())
        results = {surface for _, _, surface in forms}
        if len(results) == 1:
            return results.pop(), {"lemma": forms[0][0]["en"][0], "pos": "verb", "form": forms[0][1]}
        return None

    def adjective(self, key, original):
        for adjective in self.adjectives:
            base, english = adjective["ja"], adjective["en"]
            stem = base[:-1] if adjective["class"] == "i" else base
            forms = {
                base: (english, "plain"), base + "ね": (f"So {english}, right?", "agreement"),
                base + "よ": (f"It's {english}!", "assertion"), base + "じゃん": (f"That's pretty {english}", "reaction"),
                base + "かも": (f"Might be {english}", "possibility"), base + "っぽい": (f"Seems {english}", "appearance"),
                base + "らしい": (f"Apparently it's {english}", "hearsay"), base + "んだけど": (f"It's so {english} though", "contrast"),
            }
            negative = stem + ("くない" if adjective["class"] == "i" else "じゃない")
            forms[negative] = (f"Isn't it {english}?" if original.endswith(("?", "？")) else f"It's not {english}", "negative")
            if key in forms:
                value, role = forms[key]
                return initial_capital(value), {"lemma": base, "pos": "adjective", "form": role}
        return None

    def tokenize(self, text, names=(), limit=128):
        key = normalize(text, "ja")[:limit]
        named = defaultdict(list)
        for name, entity in names:
            surface = normalize(name, "ja")
            if surface:
                named[surface[0]].append((surface, entity, "proper_noun", "plain"))
        route = [(float("-inf"), []) for _ in range(len(key) + 1)]
        route[0] = (0, [])
        for start in range(len(key)):
            char = key[start]
            score, tokens = route[start]
            candidates = [*named[char], *self.lexemes[char], (char, char, "unknown", "plain")]
            for surface, lemma, pos, form in candidates:
                if not key.startswith(surface, start):
                    continue
                end = start + len(surface)
                value = score + (len(surface) * 2 - 1 + (3 if pos == "proper_noun" else 0) if pos != "unknown" else -3)
                if value > route[end][0]:
                    route[end] = (value, [*tokens, {"text": surface, "lemma": lemma, "pos": pos, "form": form, "start": start, "end": end}])
        return route[-1][1]
