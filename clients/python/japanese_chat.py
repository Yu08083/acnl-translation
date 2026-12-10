import re
from functools import lru_cache

from normalize import normalize


QUESTION = re.compile(r"(?:[?？][!?！？]*)\s*$")
FUTURE = re.compile(r"^(?:tomorrow\b|the day after tomorrow\b|later\b|next\b|tonight\b|right now\b|now\b|at [0-9])")
CLOCK = re.compile(r"(午前|午後)?([0-9]{1,2})時(?:(半)|([0-9]{1,2})分)?(?:に)?")
MID_ADVERBS = {"already", "still", "just", "probably", "really", "always", "never"}
DETERMINER = re.compile(r"^(a|an|the|some) ")
MODAL = {"potential": "can", "want": "want to", "prohibition": "must not", "obligation": "have to"}
DYNAMIC = {
    "trade": ("item", "food"), "sendable": ("item",), "pickable": ("item",), "viewing": ("anime", "film"),
    "visible": ("resident", "npc"), "person": ("resident", "npc", "character"),
    "item": ("item",), "food": ("food",), "place": ("place",), "game": ("game",),
}


def ordered(mapping):
    return sorted(mapping.items(), key=lambda item: -len(item[0]))


def subject(text, plural=False):
    key = text.lower()
    third = not plural and key not in {"i", "you", "we", "they"}
    return {"text": text, "third": third, "be": "am" if key == "i" else "is" if third else "are"}


def capital(text):
    return text[:1].upper() + text[1:]


def clock_time(match):
    meridiem, hour, half, minute = match.groups()
    number = int(hour)
    minutes = 30 if half else int(minute) if minute else None
    if not (1 <= number <= 12 if meridiem else number <= 23) or minutes is not None and minutes >= 60:
        return None
    tail = " AM" if meridiem == "午前" else " PM" if meridiem else ""
    return f"at {number}" + (f":{minutes:02}" if minutes is not None else "") + tail


def sentence(predicate, aspect, state, values, mode, question):
    forms = predicate["english"]
    subjects = [(descriptor, value) for _, descriptor, value in values if descriptor.get("asSubject")]
    if len(subjects) > 1 or subjects and "subject" in state:
        return None
    if subjects and aspect in {"want", "obligation", "request", "polite_request", "permission", "volitional", "unnecessary"}:
        return None
    explicit = state.get("subject")
    if subjects:
        _, noun = subjects[0]
        explicit = subject(noun["text"], noun.get("pluralSubject", False))
    if question and (predicate.get("statementOnly") or aspect == "negative" and explicit is None):
        return None
    actor = explicit or subject("you" if question and aspect != "permission" else predicate.get("defaultSubject", "I"))
    who, third, be = actor["text"], actor["third"], actor["be"]
    affirmative = forms["third" if third else "base"]
    use_do, use_have = ("does", "has") if third else ("do", "have")
    use_was = "were" if be == "are" else "was"
    time = state.get("time", "")
    adverb = state.get("adverb", "")
    if adverb == "still" and aspect == "perfect_negative":
        adverb = "yet"
    if adverb == "already" and aspect in {"negative", "perfect_negative"}:
        return None
    middle = adverb if adverb in MID_ADVERBS else ""
    ending = "" if middle else adverb
    compact = mode not in {"formal", "literal"}
    future = bool(FUTURE.match(time))
    convertible = {
        "do": "don't", "does": "doesn't", "did": "didn't", "will": "won't", "can": "can't",
        "have": "haven't", "has": "hasn't", "must": "mustn't", "could": "couldn't",
    }

    def negative(auxiliary):
        return convertible[auxiliary] if compact else ("cannot" if auxiliary == "can" else auxiliary + " not")

    def finish(parts, form="base", suffix=question, continuation=""):
        bits = [*parts, forms[form], *arguments, continuation, ending, time]
        return capital(" ".join(part for part in bits if part)) + ("?" if suffix else "")

    arguments = []
    for _, descriptor, value in sorted(values, key=lambda row: row[1].get("order", row[0])):
        if not descriptor.get("asSubject") and not descriptor.get("suppress"):
            prefix = descriptor.get("prefix")
            if prefix == "to" and value["text"] == "home":
                prefix = None
            arguments.append(" ".join(part for part in (prefix, value["text"]) if part))
    if (adjective := predicate.get("progressiveState")) and aspect in {"progressive", "past_progressive", "perfect_negative"}:
        aux = use_was if aspect == "past_progressive" else be
        neg = "not" if aspect == "perfect_negative" else ""
        bits = [*((aux, who) if question else (who, aux)), neg, middle, adjective, *arguments, ending, time]
        return capital(" ".join(part for part in bits if part)) + ("?" if question else "")
    if predicate.get("progressiveResult") and aspect == "progressive":
        return finish((use_have, who, middle) if question else (who, use_have, middle), "participle")
    if aspect in {"polite", "plain"} or aspect == "progressive" and predicate.get("progressiveAsPlain"):
        if question:
            return finish(("will" if future and aspect != "progressive" else use_do, who, middle))
        if future:
            lead = (who + "'ll",) if compact and who in {"I", "you", "we", "they", "he", "she"} else (who, "will")
            return finish((*lead, middle))
        return finish((who, middle), "third" if third else "base")
    if aspect == "just":
        frame_id = predicate["id"]
        if frame_id in {"pick-up", "buy", "buy-store", "buy-price"} and values:
            object_noun = next(value for _, descriptor, value in values if descriptor["kind"] in {"trade", "pickable"})
            pronoun = "them" if object_noun.get("pluralSubject") else "it"
            verb = "bring" if question else "brought"
            return finish(("did", who, middle) if question else (who, middle), "base" if question else "past",
                          continuation=f"and {verb} {pronoun} back")
        if frame_id in {"eat", "drink"}:
            return finish(("did", who, middle) if question else (who, middle), "base" if question else "past", continuation="before coming")
        return None
    if aspect in {"past", "polite_past"}:
        return finish(("did", who, middle)) if question else finish((who, middle), "past")
    if aspect in {"negative", "past_negative", "potential_negative", "potential_past_negative", "perfect_negative"}:
        aux = {"negative": "will" if future else use_do, "past_negative": "did", "potential_negative": "can",
               "potential_past_negative": "could", "perfect_negative": use_have}[aspect]
        form = "participle" if aspect == "perfect_negative" else "base"
        return finish((aux, who, "not", middle), form) if question else finish((who, negative(aux), middle), form)
    if aspect in {"progressive", "past_progressive"}:
        aux = use_was if aspect == "past_progressive" else be
        return finish((aux, who, middle) if question else (who, aux, middle), "progressive")
    if aspect in {"request", "polite_request"}:
        if explicit and who != "you":
            return None
        return finish(("could you" if question else "please", middle))
    if aspect == "permission":
        return finish(("can", who, middle), suffix=True)
    if aspect == "volitional":
        return None if explicit and who != "we" else finish(("let's", middle), suffix=False)
    if aspect == "never":
        return finish((use_have, who, "never") if question else (who, use_have, "never"), "participle")
    if aspect == "unnecessary":
        if question:
            return finish(("is it okay if", who if explicit else "I", negative(use_do)))
        return finish((who if explicit else "you", negative(use_do), "have to"))
    if aspect in MODAL:
        modal = MODAL[aspect]
        if aspect == "potential":
            return finish((modal, who, middle) if question else (who, modal, middle))
        if aspect == "prohibition":
            return None if question else finish((who if explicit else "you", negative("must"), middle))
        if question:
            return finish((use_do, who, middle, modal))
        return finish((who, middle, ("wants to" if aspect == "want" else "has to") if third else modal))
    return None


class JapaneseChat:
    def __init__(self, data):
        if data["version"] != 1:
            raise ValueError("Unsupported composition data")
        self.predicates = data["predicates"]
        self.nouns = data["nouns"]
        self.forms = {}
        for key, analyses in ordered(data["forms"]):
            if key:
                self.forms.setdefault(key[-1], []).append((key, analyses))
        self.modifiers = [(role, ordered(data[name])) for role, name in (("subject", "subjects"), ("time", "times"), ("adverb", "adverbs"))]
        self.colors = ordered(data["colors"])
        self.counters = sorted({counter for group in self.nouns.values() for node in group.values()
                                for counter in node.get("counters", ())}, key=lambda value: (-len(value), value))

    def quantity(self, text):
        match = re.match(r"([1-9][0-9]{0,3})(?![0-9])", text)
        if match:
            rest = text[match.end():]
            counter = next((value for value in self.counters if rest.startswith(value)), None)
            if counter:
                return match[1], counter, rest[len(counter):].strip()
        return None

    def modifier_states(self, text):
        states = [(text, {})]
        for value, state in states:
            if "time" not in state:
                for clock in CLOCK.finditer(value):
                    if clock.start() and not (clock.end() == len(value) and value[clock.start() - 1] in "にはをでがへ,、 "):
                        continue
                    if time := clock_time(clock):
                        remaining = value[:clock.start()] + value[clock.end():]
                        states.append((remaining.strip(" 、,"), {**state, "time": time}))
            for field, entries in self.modifiers:
                if field in state:
                    continue
                for surface, meaning in entries:
                    if not value.startswith(surface):
                        continue
                    tail = value[len(surface):].lstrip(" 、,")
                    if field == "subject":
                        if not tail.startswith(("は", "が")):
                            continue
                        tail = tail[1:].lstrip(" 、,")
                    elif field == "time" and tail.startswith("は"):
                        tail = tail[1:].lstrip(" 、,")
                    states.append((tail, {**state, field: meaning}))
                    if len(states) >= 18:
                        return states
        return states

    def partitions(self, text, arguments, budget, chosen=()):
        if budget[0] <= 0:
            return
        budget[0] -= 1
        remaining = [(i, arg) for i, arg in enumerate(arguments) if all(value[0] != i for value in chosen)]
        if not text:
            if not remaining:
                yield chosen
            return
        for index, descriptor in remaining:
            for particle in descriptor["particles"]:
                position = text.rfind(particle)
                while position > 0 and budget[0]:
                    raw = text[:position].strip(" 、,")
                    tail = text[position + len(particle):].strip(" 、,")
                    if particle in {"に", "で", "へ", "から"} and tail.startswith("は"):
                        tail = tail[1:].lstrip(" 、,")
                    count = self.quantity(tail)
                    if count:
                        yield from self.partitions(count[2], arguments, budget, (*chosen, (index, descriptor, raw, count[:2], particle)))
                    yield from self.partitions(tail, arguments, budget, (*chosen, (index, descriptor, raw, None, particle)))
                    position = text.rfind(particle, 0, position)
            if descriptor.get("bare") and len(remaining) == 1:
                yield from self.partitions("", arguments, budget, (*chosen, (index, descriptor, text, None, "")))

    def noun(self, raw, kind, count, resolve):
        if not raw:
            return None
        if kind == "price" and not count:
            matched = re.fullmatch(r"([0-9]{1,9})べる", raw)
            if matched:
                return {"text": matched[1] + (" Bell" if int(matched[1]) == 1 else " Bells"), "known": True}
        words = self.nouns.get(kind, {})
        direct = list((color, raw[len(prefix):]) for prefix, color in self.colors if raw.startswith(prefix))
        direct.append(("", raw))
        lead = self.quantity(raw)
        if lead and lead[2].startswith("の") and (count is None or count == lead[:2]):
            direct.extend((color, lead[2][1 + len(prefix):]) for prefix, color in self.colors if lead[2][1:].startswith(prefix))
            direct.append(("", lead[2][1:]))
            count = lead[:2]
        for color, surface in direct:
            row = words.get(surface)
            current_count = count
            if row is None:
                split = re.search(r"[0-9]", surface)
                if split:
                    end_count = self.quantity(surface[split.start():])
                    if end_count and not end_count[2] and (current_count is None or current_count == end_count[:2]):
                        row = words.get(surface[:split.start()])
                        current_count = end_count[:2]
            if row is None:
                continue
            value = row["text"]
            if current_count:
                number, counter = current_count
                if counter not in row.get("counters", ()) or "plural" not in row:
                    continue
                plural = int(number) != 1
                word = row["plural"] if plural else DETERMINER.sub("", row.get("singular", value))
                return {"text": " ".join(part for part in (number, color, word) if part), "known": True, "pluralSubject": plural}
            if color:
                article = DETERMINER.match(value)
                determiner = article[1] if article else ""
                if determiner in {"a", "an"}:
                    determiner = "an" if color[0] in "aeiou" else "a"
                value = " ".join(part for part in (determiner, color, DETERMINER.sub("", value)) if part)
            return {"text": value, "known": True, "pluralSubject": row.get("subjectPlural", row["text"] == row.get("plural"))}
        if count is None and lead is None:
            candidates = {value for slot in DYNAMIC.get(kind, ()) if (value := resolve(raw, slot))}
            if len(candidates) == 1:
                return {"text": candidates.pop(), "known": False}
        return None

    def clause(self, text, question, mode, context, resolve, stop):
        best = {}
        best_score = -1
        budget = [164]
        endings = (text, text[:-2] if text.endswith("よね") else text[:-1] if text.endswith(("よ", "ね")) else "")
        for body in endings:
            if not body:
                continue
            for ending, analyses in self.forms.get(body[-1], ()):
                if not body.endswith(ending) or not budget[0] or stop():
                    continue
                prefix = body[:-len(ending)].strip(" 、,")
                for state_body, state in self.modifier_states(prefix):
                    for analysis in analyses:
                        predicate = self.predicates[analysis["id"]]
                        if not set(predicate.get("requiresContext", ())) <= context:
                            continue
                        for parts in self.partitions(state_body, predicate["arguments"], budget):
                            if stop():
                                return None
                            values = []
                            focus = {}
                            for index, descriptor, raw, quantity, particle in parts:
                                found = self.noun(raw, descriptor["kind"], quantity, resolve)
                                if found is None:
                                    break
                                if particle == "も" and "adverb" not in state:
                                    focus["adverb"] = "too"
                                values.append((index, descriptor, found))
                            if len(values) != len(parts):
                                continue
                            state_for_output = {**state, **focus}
                            aspect = predicate.get("aspectOverride", {}).get(analysis["aspect"], analysis["aspect"])
                            outcome = sentence(predicate, aspect, state_for_output, values, mode, question or analysis.get("question", False))
                            if not outcome:
                                continue
                            affinity = len(context & set(predicate.get("context", ())))
                            score = affinity * 16 + len(ending) * 8 + sum(bool(value[2]["known"]) for value in values) * 3 + len(state)
                            if score < best_score:
                                continue
                            if score > best_score:
                                best.clear()
                            best_score = score
                            best[outcome] = {"rule": analysis["id"], "aspect": aspect,
                                             "arguments": [value[2]["text"] for value in values]}
            if best:
                break
        return next(iter(best.items())) if len(best) == 1 else None

    def translate(self, text, mode, context, resolve, stop=lambda: False):
        if len(text) > 96 or stop():
            return None
        question = bool(QUESTION.search(text))
        key = normalize(text, "ja")
        dynamic_budget = 9

        @lru_cache(maxsize=18)
        def bounded(surface, slot):
            nonlocal dynamic_budget
            if dynamic_budget <= 0 or stop():
                return None
            dynamic_budget -= 1
            return resolve(surface, slot)

        simple = self.clause(key, question, mode, context, bounded, stop)
        if simple:
            return simple
        for marker, english in (("けど", "but"), ("ので", "so"), ("から", "so")):
            if key.count(marker) != 1 or stop():
                continue
            first, second = (part.strip(" 、,") for part in key.split(marker, 1))
            if not first or not second or question:
                continue
            left = self.clause(first, False, mode, context, bounded, stop)
            right = self.clause(second, False, mode, context, bounded, stop) if left else None
            if left and right:
                following = right[0] if right[0].startswith(("I ", "I'")) else right[0][:1].lower() + right[0][1:]
                return f"{left[0]}, {english} {following}", {"connector": marker, "clauses": [left[1], right[1]]}
        return None
