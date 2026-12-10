import json
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path


RULES = Path(__file__).resolve().parents[2] / "data/hybrid/english-frames.json"
TOKEN = re.compile(r"\d{1,2}:\d{2}(?:am|pm)?|\d{1,3}(?:,\d{3})+|[^\W_]+(?:['-][^\W_]+)*|[:,]", re.IGNORECASE)
APOSTROPHES = str.maketrans({"’": "'", "‘": "'", "ʼ": "'"})
CONTRACTIONS = {
    "i'm": "i am", "you're": "you are", "we're": "we are", "they're": "they are", "he's": "he is", "she's": "she is",
    "i'll": "i will", "you'll": "you will", "we'll": "we will", "they'll": "they will", "he'll": "he will", "she'll": "she will",
    "i've": "i have", "you've": "you have", "we've": "we have", "they've": "they have",
    "don't": "do not", "doesn't": "does not", "didn't": "did not", "can't": "can not", "cannot": "can not", "couldn't": "could not",
    "won't": "will not", "wouldn't": "would not", "shouldn't": "should not", "mustn't": "must not", "isn't": "is not",
    "aren't": "are not", "wasn't": "was not", "weren't": "were not", "haven't": "have not", "hasn't": "has not", "hadn't": "had not",
}
SUBJECTS = {"i": "", "you": "そっちは", "we": "私たちは", "they": "あの人たちは", "he": "彼は", "she": "彼女は"}
PEOPLE = {"me": "私", "you": "あなた", "us": "私たち", "him": "彼", "her": "彼女"}
POINTERS = {"it": "それ", "this": "これ", "that": "それ", "them": "それら", "these": "これら", "those": "それら"}
POSSESSIVES = {"my": "私の", "your": "あなたの", "our": "私たちの", "their": "あの人たちの", "his": "彼の", "her": "彼女の"}
DEMONSTRATIVES = {"this": "この", "that": "その", "these": "これらの", "those": "それらの"}
NOUN_MODIFIERS = {**dict.fromkeys(("a", "an", "the", "some", "any"), ""), **POSSESSIVES, **DEMONSTRATIVES}
DEFINITE_MODIFIERS = {"the", *POSSESSIVES, *DEMONSTRATIVES}
AUXILIARIES = frozenset("am is are was were have has had do does did can could will would may should must".split())
MODIFIERS = frozenset(("please", "not", "already", "just", "still"))
PAST_MARKERS = frozenset(("was", "were", "did", "had"))
BE = frozenset(("am", "is", "are", "was", "were"))
HAVE = frozenset(("have", "has", "had"))
TIMES = {
    "now": ("今", ""), "right now": ("今すぐ", ""), "tomorrow": ("明日", "future"),
    "tomorrow morning": ("明日の朝", "future"), "tonight": ("今夜", "future"), "later": ("あとで", "future"),
    "today": ("今日", ""), "this morning": ("今朝", ""), "this afternoon": ("今日の午後", ""),
    "yesterday": ("昨日", "past"), "last night": ("昨夜", "past"), "earlier": ("さっき", "past"),
    "after that": ("そのあと", ""), "soon": ("もうすぐ", "future"),
}
NUMBERS = {name: value for value, name in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()
)}
GODAN = {
    "う": ("わ", "い", "お", "って", "え"), "く": ("か", "き", "こ", "いて", "け"), "ぐ": ("が", "ぎ", "ご", "いで", "げ"),
    "す": ("さ", "し", "そ", "して", "せ"), "つ": ("た", "ち", "と", "って", "て"), "ぬ": ("な", "に", "の", "んで", "ね"),
    "ぶ": ("ば", "び", "ぼ", "んで", "べ"), "む": ("ま", "み", "も", "んで", "め"), "る": ("ら", "り", "ろ", "って", "れ"),
}
PLACE_PARTICLES = {"at": "で", "in": "で", "on": "に", "from": "から", "by": "の近くで", "to": "に"}
RECIPIENT_PARTICLES = {"to": "に", "with": "と", "for": "を"}
PENDING_ACTIONS = frozenset(("catch.creature", "dig.up", "pick.collect", "put.away", "plant.grow", "water.plant",
                             "open.gate", "close.gate", "save.data"))


@dataclass(frozen=True)
class Word:
    source: str
    key: str


@dataclass(frozen=True)
class Noun:
    text: str
    role: str
    pronoun: str = ""
    definite: bool = False


@dataclass(frozen=True)
class Subject:
    key: str = ""
    text: str = ""


@dataclass(frozen=True)
class Clause:
    head: str
    words: tuple[Word, ...]
    subject: Subject
    mood: str
    tense: str
    negative: bool
    modal: str
    adverbs: tuple[str, ...]
    already_yet: str
    time: tuple[str, ...]
    motion: str = ""


def tokenize(text):
    body = unicodedata.normalize("NFKC", text).translate(APOSTROPHES).strip()
    body = re.sub(r"(?i)\b([ap])\.m\.?(?=\W|$)", r"\1m", body)
    punctuation = re.search(r"[.!?]+$", body)
    question = bool(punctuation and "?" in punctuation[0])
    if punctuation:
        body = body[:punctuation.start()].rstrip()
    words = []
    end = 0
    for match in TOKEN.finditer(body):
        if body[end:match.start()].strip():
            return (), question
        source = match[0]
        key = source.lower()
        if key in CONTRACTIONS:
            words.extend(Word(word, word) for word in CONTRACTIONS[key].split())
        else:
            words.append(Word(source, key))
        end = match.end()
    if body[end:].strip() or len(words) > 34:
        return (), question
    return tuple(words), question


def key(words):
    return " ".join(word.key for word in words).replace(" : ", ": ")


def original(words):
    return " ".join(word.source for word in words).replace(" : ", ": ")


def number(word):
    if word in NUMBERS:
        return NUMBERS[word]
    stripped = word.replace(",", "")
    if re.fullmatch(r"[0-9]{1,8}", stripped):
        return int(stripped)
    return None


def clock_time(words):
    if len(words) == 2 and words[1].key in {"am", "pm"}:
        hour = number(words[0].key)
        text = f"{hour}{words[1].key}" if hour is not None else ""
    else:
        text = key(words).replace(" ", "")
    match = re.fullmatch(r"([0-9]{1,2})(?::([0-9]{2}))?(am|pm)?", text)
    if not match:
        value = number(text)
        return f"{value}時" if value is not None and 0 <= value <= 23 else None
    hour, minute, period = match.groups()
    hour, minute = int(hour), int(minute or 0)
    if minute > 59 or period and not 1 <= hour <= 12 or not period and hour > 23:
        return None
    marker = {"am": "午前", "pm": "午後", None: ""}[period]
    return f"{marker}{hour}時{minute}分" if minute else f"{marker}{hour}時"


def time_phrase(words):
    mapped = TIMES.get(key(words))
    if mapped:
        return (*mapped, 0)
    if len(words) in {2, 3} and words[0].key in {"at", "by"}:
        clock = clock_time(words[1:])
        if clock:
            return clock + ("までに" if words[0].key == "by" else "に"), "", 1
    if len(words) not in {2, 3}:
        return None
    first = words[0].key if len(words) == 3 else "for"
    value, unit = (word.key for word in words[-2:])
    amount = 1 if value in {"a", "an"} else number(value)
    if first not in {"in", "for"} or amount is None or not 0 < amount <= 1440:
        return None
    suffix = {"minute": "分", "minutes": "分", "min": "分", "mins": "分", "hour": "時間", "hours": "時間",
              "second": "秒", "seconds": "秒", "sec": "秒", "secs": "秒"}.get(unit)
    if suffix:
        return f"{amount}{suffix}{'後に' if first == 'in' else ''}", "future" if first == "in" else "", 2
    return None


def timings(words):
    leading, trailing = [], []
    for direction, found in (("left", leading), ("right", trailing)):
        for _ in range(2):
            for count in range(min(4, len(words) - 1), 0, -1):
                phrase = words[:count] if direction == "left" else words[-count:]
                mapped = time_phrase(phrase)
                if mapped:
                    found.append(mapped)
                    words = words[count:] if direction == "left" else words[:-count]
                    if direction == "left" and words and words[0].key == ",":
                        words = words[1:]
                    break
            else:
                break
    values = sorted((*leading, *reversed(trailing)), key=lambda value: value[2])
    tense = {tense for _, tense, _ in values if tense}
    return words, tuple(value for value, _, _ in values), tense.pop() if len(tense) == 1 else ""


def modifiers(words):
    selected = []
    while words and words[0].key in MODIFIERS and len(selected) < 3:
        selected.append(words[0].key)
        words = words[1:]
        if selected[-1] == "please" and words and words[0].key == ",":
            words = words[1:]
    return words, tuple(selected)


def safe_name(value):
    return isinstance(value, str) and 0 < len(value) <= 80 and all(32 <= ord(char) and not 0xD800 <= ord(char) <= 0xDFFF for char in value)


def inflect(lemma, kind, form):
    if form == "base":
        return lemma
    if kind == "godan":
        stem = lemma[:-1]
        negative, polite, volitional, joining, potential = GODAN[lemma[-1]]
        if lemma.endswith(("行く", "いく")):
            joining = "って"
        negative, polite, volitional, joining, potential = stem + negative, stem + polite, stem + volitional + "う", stem + joining, stem + potential + "る"
    elif kind == "ichidan":
        stem = lemma[:-1]
        negative, polite, volitional, joining, potential = stem, stem, stem + "よう", stem + "て", stem + "られる"
    elif kind == "suru":
        stem = lemma[:-2]
        negative, polite, volitional, joining, potential = stem + "し", stem + "し", stem + "しよう", stem + "して", stem + "できる"
    else:
        stem = lemma[:-2]
        if lemma.endswith("来る"):
            stem = lemma[:-1]
            starts = (stem, stem, stem + "よう", stem + "て", stem + "られる")
        else:
            starts = (stem + "こ", stem + "き", stem + "こよう", stem + "きて", stem + "こられる")
        negative, polite, volitional, joining, potential = starts
    past = joining[:-1] + ("だ" if joining.endswith("で") else "た")
    return {"neg": negative + "ない", "neg-past": negative + "なかった", "te": joining, "past": past,
            "polite": polite + "ます", "polite-past": polite + "ました", "polite-neg": polite + "ません",
            "polite-neg-past": polite + "ませんでした", "volitional": volitional, "potential": potential}[form]


def predicate(lemma, kind, clause, mode):
    formal = mode == "formal"
    te = inflect(lemma, kind, "te")
    negative = inflect(lemma, kind, "neg")
    if clause.mood == "request":
        ending = negative + "で" if clause.negative else te
        return ending + ("いただけますか？" if formal else "くれる？")
    if clause.mood == "permission":
        return (negative + "でも" if clause.negative else te + "も") + ("よろしいですか？" if formal else "いい？")
    if clause.mood == "imperative":
        ending = negative + "で" if clause.negative else te
        return ending + ("ください" if formal else "")
    if clause.mood in {"proposal", "invitation"}:
        if clause.negative:
            if clause.mood == "invitation":
                return negative + ("でおきませんか？" if formal else "でおく？")
            return negative + ("でおきましょう" if formal else "でおこう")
        if clause.mood == "invitation":
            return (inflect(lemma, kind, "polite-neg") + "か" if formal else negative) + "？"
        return inflect(lemma, kind, "polite")[:-1] + "しょう" if formal else inflect(lemma, kind, "volitional")
    if clause.modal in {"can", "could"}:
        lemma, kind = inflect(lemma, kind, "potential"), "ichidan"
    elif clause.modal == "should":
        ending = negative if clause.negative else inflect(lemma, kind, "past")
        return ending + ("ほうがいいです" if formal else "ほうがいい") + ("か？" if formal and clause.mood == "question" else "？" if clause.mood == "question" else "")
    elif clause.modal == "must":
        if clause.negative:
            return te + ("はいけません" if formal else "はだめ")
        return negative[:-1] + ("ければなりません" if formal else "きゃ")
    if clause.tense in {"progressive", "progressive-past"} or clause.tense in {"perfect", "perfect-past"} and clause.negative:
        lemma = inflect(lemma, kind, "te") + ("いる" if formal or mode == "standard" else "る")
        kind = "ichidan"
    past = clause.tense in {"past", "progressive-past", "perfect-past"} or clause.tense == "perfect" and not clause.negative
    if formal:
        form = "polite" + ("-neg" if clause.negative else "") + ("-past" if past else "")
    else:
        form = ("neg-past" if past else "neg") if clause.negative else ("past" if past else "base")
    output = inflect(lemma, kind, form)
    if clause.mood == "question":
        return output + ("か？" if formal else "？")
    if (clause.modal == "will" or clause.tense == "planned") and clause.subject.key == "i" and mode in {"gaming", "casual"}:
        return output + "ね"
    return output


class EnglishChat:
    def __init__(self, rule_data=None):
        self.data = rule_data if rule_data is not None else json.loads(RULES.read_text(encoding="utf-8"))
        self.heads = defaultdict(list)
        for head, forms in self.data["verbs"].items():
            third, past, progressive = forms[:3]
            for word, tag in ((head, "base"), (third, "third"), (past, "past"), (progressive, "progressive"),
                              (forms[3] if len(forms) > 3 else past, "participle")):
                self.heads[word].append((head, tag))
        self.frames = defaultdict(list)
        for frame in self.data["frames"]:
            self.frames[frame["head"]].append(frame)
        self.lexicon = {role: {name: (target, counter) for names, target, counter in entries for name in names}
                        for role, entries in self.data["nouns"].items()}

    def subject(self, words, typed):
        if not words:
            return Subject(), words
        first = words[0].key
        if first in SUBJECTS:
            return Subject(first, SUBJECTS[first]), words[1:]
        if first in self.heads or first in AUXILIARIES:
            return Subject(), words
        for index in range(1, min(4, len(words) - 1) + 1):
            if words[index].key in self.heads or words[index].key in AUXILIARIES or words[index].key in MODIFIERS:
                name = typed(original(words[:index]), "person")
                if name:
                    return Subject("person", name + "は"), words[index:]
        return Subject(), words

    def clauses(self, words, question, typed):
        if not words:
            return
        final_please = words[-1].key == "please"
        if final_please:
            words = words[:-1]
            if words and words[-1].key == ",":
                words = words[:-1]
        yet = words[-1].key if words and words[-1].key in {"yet", "already"} else ""
        if yet:
            words = words[:-1]
        words, time, time_tense = timings(words)
        words, before = modifiers(words)
        if not words:
            return
        sequence = tuple(word.key for word in words)
        subject, mood, modal, motion = Subject(), "", "", ""
        if sequence[0] == "let's" or sequence[:4] == ("why", "do", "not", "we"):
            words, mood = words[1 if sequence[0] == "let's" else 4:], "proposal"
        elif sequence[:4] in {("do", "you", "want", "to"), ("would", "you", "like", "to")}:
            words, mood = words[4:], "invitation"
        elif sequence[:3] == ("do", "you", "wanna"):
            words, mood = words[3:], "invitation"
        elif sequence[:3] == ("would", "you", "mind"):
            words, mood, modal = words[3:], "request", "mind"
        elif sequence[:2] == ("do", "not"):
            words, mood, before = words[2:], "imperative", (*before, "not")
        elif sequence[0] in AUXILIARIES:
            modal = sequence[0]
            subject, words = self.subject(words[1:], typed)
            if not subject.key and not (modal in {"can", "could"} and words and words[0].key == "not"):
                return
            if subject.key == "you" and modal in {"can", "could", "will", "would"}:
                mood = "request"
            elif subject.key in {"i", "we"} and modal in {"can", "could", "may"}:
                mood = "permission"
            else:
                mood = "question" if subject.key else "statement"
        else:
            subject, words = self.subject(words, typed)
            words, subject_modifiers = modifiers(words)
            before += subject_modifiers
            if words and subject.key and words[0].key in AUXILIARIES:
                modal = words[0].key
                words = words[1:]
            if subject.key:
                mood = "question" if question else "statement"
        if mood == "statement" and modal in {"would", "may"}:
            return
        words, after = modifiers(words)
        adverbs = (*before, *after)
        negative = "not" in adverbs
        if adverbs.count("not") > 1 or not words:
            return
        if len(words) > 1 and words[0].key in {"come", "go"} and words[1].key == "pick":
            motion, words = words[0].key, words[1:]
        for head, form in self.heads.get(words[0].key, ()):
            if modal in BE or modal == "mind":
                if form != "progressive":
                    continue
                tense = "progressive-past" if modal in PAST_MARKERS else "progressive"
            elif modal in HAVE:
                if form != "participle":
                    continue
                tense = "perfect-past" if modal == "had" else "perfect"
            elif modal:
                if form != "base":
                    continue
                tense = "past" if modal in PAST_MARKERS else "present"
                if modal == "could" and mood == "statement" and (time_tense == "past" or negative and not time_tense):
                    tense = "past"
            else:
                if form == "participle" or form == "third" and not subject.key or form == "past" and not subject.key:
                    continue
                if form == "progressive" and subject.key or mood and not subject.key and form != "base":
                    continue
                if form == "base" and time_tense == "past" and (head, "past") in self.heads[words[0].key]:
                    continue
                if form == "past" and time_tense == "future":
                    continue
                tense = "past" if form == "past" else "progressive" if form == "progressive" else "present"
            if not mood:
                if form == "progressive":
                    selected_mood = "question" if question else "statement"
                else:
                    selected_mood = "request" if question else "imperative"
            else:
                selected_mood = mood
            if tense == "progressive" and time_tense == "future" and selected_mood in {"statement", "question"}:
                tense = "planned"
            if negative and yet == "yet" and modal == "did":
                tense = "perfect"
            effective_modal = modal if modal in {"can", "could", "will", "should", "must"} else ""
            yield Clause(head, words[1:], subject, selected_mood, tense, negative, effective_modal, adverbs, yet, time, motion)

    def nouns(self, words, roles, context, typed):
        if not 0 < len(words) <= 9:
            return
        surface = key(words)
        if surface in PEOPLE:
            if "person" in roles:
                yield Noun(PEOPLE[surface], "person", surface, True)
            return
        if surface in POINTERS:
            for role in roles:
                if context.intersection(self.data["referenceContexts"].get(role, ())):
                    yield Noun(POINTERS[surface], role, surface, True)
            return
        if surface in {"no", "not"} or words[0].key in {"no", "not"}:
            return
        prefix = ""
        definite = False
        if len(words) > 1 and words[0].key in NOUN_MODIFIERS:
            prefix = NOUN_MODIFIERS[words[0].key]
            definite = words[0].key in DEFINITE_MODIFIERS
            words = words[1:]
        quantity = number(words[0].key) if len(words) > 1 else None
        if quantity is not None:
            if not quantity:
                return
            words = words[1:]
        surface = key(words)
        for role in roles:
            matching = self.lexicon.get(role, {}).get(surface)
            if matching:
                name, counter = matching
                if quantity is None:
                    yield Noun(prefix + name, role, definite=definite)
                elif counter:
                    output = f"{quantity}{name}" if counter == "currency" else f"{name}{quantity}{counter}"
                    yield Noun(prefix + output, role, definite=definite)
            elif quantity is None and role in {"person", "place", "item", "plant", "game", "catchable"}:
                mapped = typed(original(words), role)
                if mapped:
                    yield Noun(prefix + mapped, role, definite=definite)

    def arguments(self, frame, words, context, typed):
        particle = frame.get("particle")
        if particle:
            cuts = [(words[:index], words[index + 1:]) for index, word in enumerate(words[:10])
                    if word.key == particle and (index == 0 or frame.get("separable", True))]
        else:
            cuts = [((), words)]
        roles = frame.get("object", "").split("|") if frame.get("object") else ()
        places = frame.get("place", "").split("|") if frame.get("place") else ()
        recipient, exchange, price = frame.get("recipient"), frame.get("exchange"), frame.get("price")
        connectors = {*places, recipient, exchange, price}

        def extras(words):
            timing = ""
            for cut in range(min(4, len(words)), 0, -1):
                if cut < len(words) and words[cut].key not in connectors:
                    continue
                boundary = time_phrase(words[:cut])
                if boundary:
                    timing, words = boundary[0], words[cut:]
                    break
            if words and len(words) > 1:
                marker, words = words[0].key, words[1:]
                if marker in places:
                    for noun in self.nouns(words, ("place",), context, typed):
                        spring = frame.get("placeCase", PLACE_PARTICLES[marker])
                        yield noun.text + spring + timing, None
                if marker == recipient:
                    for noun in self.nouns(words, ("person",), context, typed):
                        yield noun.text + RECIPIENT_PARTICLES[marker] + timing, noun
                if marker == exchange:
                    for noun in self.nouns(words, ("item", "plant"), context, typed):
                        yield noun.text + "と" + timing, None
                if marker == price:
                    for noun in self.nouns(words, ("price",), context, typed):
                        if re.match(r"^[1-9][0-9]*ベル$", noun.text):
                            yield noun.text + "で" + timing, None
            elif not words and not frame.get("placeRequired"):
                yield timing, None

        for before, after in cuts:
            if not roles:
                if not before:
                    for extra, other in extras(after):
                        yield None, extra, other
                continue
            if before:
                splits = [(before, after)]
            else:
                splits = [(after[:index], after[index:]) for index in range(1, min(9, len(after)) + 1)
                          if index == len(after) or after[index].key in connectors]
            for noun_words, complement in splits:
                for extra, other in extras(complement):
                    for noun in self.nouns(noun_words, roles, context, typed):
                        yield noun, extra, other
            if frame.get("indirect") and not before:
                for index in range(1, min(4, len(after) - 1) + 1):
                    for other in self.nouns(after[:index], ("person",), context, typed):
                        for noun in self.nouns(after[index:], roles, context, typed):
                            yield noun, other.text + "に", other

    def render(self, frame, clause, noun, extra, other, mode):
        lemma, kind = frame["jp"], frame["kind"]
        obj = noun.text + frame.get("case", "を") if noun else ""
        if frame.get("towards") and noun and (noun.pronoun in {"me", "us"} or clause.motion == "come"):
            lemma, kind = frame["towards"], "kuru"
        if frame["id"] in {"pick.ride", "drop.ride"} and noun.pronoun in {"me", "you", "us"}:
            obj = ""
        if clause.motion and frame["id"] != "pick.ride":
            return None
        if frame["id"] == "give.item" and other and other.pronoun in {"me", "us"}:
            lemma = "渡す" if clause.mood == "request" else "くれる"
            kind = "godan" if clause.mood == "request" else "ichidan"
            extra = ""
        if frame["id"] == "come.over" and clause.subject.key == "i":
            lemma, kind = "遊びに行く", "godan"
        subject = clause.subject.text if clause.mood in {"statement", "question"} else ""
        if clause.mood == "proposal" and frame["id"] in {"play.game", "play.together"} and not extra:
            subject = "一緒に"
        adverb = ""
        if clause.already_yet == "yet":
            if clause.negative or clause.mood == "question":
                adverb = "まだ" if clause.negative else "もう"
            else:
                return None
        elif clause.already_yet == "already" or "already" in clause.adverbs:
            adverb = "もう"
        elif "just" in clause.adverbs:
            if clause.tense in {"past", "perfect", "perfect-past"}:
                adverb = "さっき"
            else:
                adverb = "とりあえず" if clause.mood in {"request", "imperative"} else "今ちょうど"
        elif "still" in clause.adverbs:
            adverb = "まだ"
        elif noun and noun.definite and clause.negative and clause.tense in {"perfect", "perfect-past"} and frame["id"] in PENDING_ACTIONS:
            adverb = "まだ"
        arguments = obj + extra if frame.get("exchange") and extra.endswith("と") and other is None else extra + obj
        return subject + "".join(clause.time) + adverb + arguments + predicate(lemma, kind, clause, mode)

    def translate(self, text, mode="gaming", *, context=(), resolve=None):
        if not isinstance(text, str) or not 0 < len(text) <= 256 or any(char in text for char in ("\r", "\n", "\x00")):
            return None
        words, question = tokenize(text)
        if not words:
            return None
        context = frozenset((context,) if isinstance(context, str) else context)
        checked = {}

        def typed(surface, role):
            if resolve is None or len(surface) > 80:
                return None
            lookup = (surface, role)
            if lookup not in checked:
                if len(checked) >= 24:
                    return None
                mapped = resolve(surface, role)
                checked[lookup] = mapped if safe_name(mapped) else None
            return checked[lookup]

        candidates = {}
        for clause in self.clauses(words, question, typed):
            for frame in self.frames.get(clause.head, ())[:16]:
                for noun, extra, other in self.arguments(frame, clause.words, context, typed):
                    result = self.render(frame, clause, noun, extra, other, mode)
                    if result:
                        candidates[result] = {"rule": frame["id"], "mood": clause.mood, "tense": clause.tense,
                                              "negative": clause.negative, "head": clause.head,
                                              "objectRole": noun.role if noun else None}
                    if len(candidates) > 1:
                        return None
        return next(iter(candidates.items()), None)
