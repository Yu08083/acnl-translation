import hashlib
import json
import re
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from itertools import islice
from threading import Lock
from typing import Protocol


PLACEHOLDER = re.compile(r"\[\[ACNL_(\d{4})\]\]")
RESERVED = re.compile(r"(?:\[\s*\[\s*)?ACNL\s*_", re.IGNORECASE)
URL = re.compile(r"(?i)(?:https?://|www\.)[^\s<>\[\]\"'。、「」！？、，（）【】]+")
CODE = re.compile(r"(?i)(?<![0-9a-f])(?:DA[-‐‑− ]?)?(?:[0-9a-f]{4}[-‐‑− ]){2}[0-9a-f]{4}(?![0-9a-f])")
QUANTITY = re.compile(r"[+−-]?\d+(?:[.,．，:/／：]\d+)*(?:万|億)?")
MENTION = re.compile(r"(?<![\w@])@[A-Za-z0-9_]{1,32}(?![A-Za-z0-9_])")
JAPANESE = re.compile(r"[ぁ-ゖァ-ヺ㐀-鿿々ー]")
LATIN = re.compile(r"[a-zA-ZＡ-Ｚａ-ｚ]")
ENGINES = frozenset(("local", "hybrid", "online", "compare"))


@dataclass(frozen=True)
class ProviderRequest:
    text: str
    direction: str
    mode: str
    timeout_seconds: float = 5


class Provider(Protocol):
    identifier: str
    revision: str

    def supports(self, direction: str) -> bool: ...

    def translate(self, request: ProviderRequest) -> str: ...


class MockProvider:
    identifier = "mock"

    def __init__(self, handler: Callable[[ProviderRequest], str] | None = None, *,
                 directions=("ja-en", "en-ja"), revision="1"):
        self.handler = handler
        self.directions = frozenset(directions)
        self.revision = revision
        self.calls = 0

    def supports(self, direction):
        return direction in self.directions

    def translate(self, request):
        self.calls += 1
        return self.handler(request) if self.handler else request.text


def amount(value):
    if value is None:
        return None
    try:
        parsed = Decimal(str(value))
    except InvalidOperation as error:
        raise ValueError("Invalid pricing amount") from error
    if not parsed.is_finite() or parsed < 0:
        raise ValueError("Invalid pricing amount")
    return parsed


@dataclass(frozen=True)
class Pricing:
    free_characters: int = 0
    per_million_characters: Decimal | str | None = "0"
    currency: str = "USD"

    def __post_init__(self):
        if type(self.free_characters) is not int or self.free_characters < 0:
            raise ValueError("Invalid free character allowance")
        if not re.fullmatch(r"[A-Z]{3}", self.currency):
            raise ValueError("Invalid pricing currency")
        object.__setattr__(self, "per_million_characters", amount(self.per_million_characters))


def valid_text(text, maximum):
    return isinstance(text, str) and 0 < len(text) <= maximum and not any(
        ord(char) == 0 or 0xD800 <= ord(char) <= 0xDFFF for char in text
    )


def names_from_entities(entities):
    if isinstance(entities, Mapping):
        for names in entities.values():
            if isinstance(names, Mapping):
                yield from names.keys()


def resolved_direction(direction, text, local=None):
    if direction != "auto":
        return direction
    if local and local.get("detectedLanguage"):
        return "en-ja" if local["detectedLanguage"] == "en" else "ja-en"
    return "en-ja" if LATIN.search(text) and not JAPANESE.search(text) else "ja-en"


def name_matches(text, name):
    left = r"(?<![A-Za-z0-9_])" if name[0].isascii() and name[0].isalnum() else ""
    right = r"(?![A-Za-z0-9_])" if name[-1].isascii() and name[-1].isalnum() else ""
    return ((match.start(), match.end()) for match in re.finditer(left + re.escape(name) + right, text))


@dataclass(frozen=True)
class ProtectedText:
    text: str
    values: tuple[str, ...]

    def restore(self, response):
        matches = list(PLACEHOLDER.finditer(response))
        expected = [f"{index:04d}" for index in range(len(self.values))]
        if [match[1] for match in matches] != expected or RESERVED.search(PLACEHOLDER.sub("", response)):
            return None
        source = list(PLACEHOLDER.finditer(self.text))
        for index in range(1, len(matches)):
            if source[index - 1].end() < source[index].start() and matches[index - 1].end() == matches[index].start():
                return None
        return PLACEHOLDER.sub(lambda match: self.values[int(match[1])], response)


def protect_text(text, protected_terms=(), named_entities=None):
    if RESERVED.search(text):
        raise ValueError("Reserved placeholder in input")
    terms = set()
    if isinstance(protected_terms, str):
        protected_terms = (protected_terms,)
    for values in (protected_terms, names_from_entities(named_entities)):
        for index, value in enumerate(islice(values, 129)):
            if index == 128:
                raise ValueError("Too many protected terms")
            if valid_text(value, 128):
                terms.add(value)
            if len(terms) > 128:
                raise ValueError("Too many protected terms")
    spans = []
    for match in URL.finditer(text):
        url = match[0].rstrip(".,!?;:")
        while url.endswith(")") and url.count(")") > url.count("("):
            url = url[:-1]
        end = match.start() + len(url)
        if end > match.start():
            spans.append((match.start(), end))
    for pattern in (CODE, QUANTITY, MENTION):
        spans.extend(match.span() for match in pattern.finditer(text))
    for term in terms:
        spans.extend(name_matches(text, term))
    masked, originals = [], []
    end = 0
    for start, stop in sorted(spans, key=lambda span: (span[0], -span[1])):
        if start < end:
            continue
        if len(originals) >= 128:
            raise ValueError("Too many protected spans")
        masked.extend((text[end:start], f"[[ACNL_{len(originals):04d}]]"))
        originals.append(text[start:stop])
        end = stop
    masked.append(text[end:])
    return ProtectedText("".join(masked), tuple(originals))


class TranslationRouter:
    def __init__(self, dictionary, provider: Provider | None = None, *, pricing=Pricing(),
                 local_threshold=0.8, max_request_characters=2048, max_total_characters=20000,
                 max_estimated_cost=None, cache_entries=128, cache_bytes=128 * 1024, save_callback=None,
                 timeout_seconds=5):
        if not 0 <= local_threshold <= 1:
            raise ValueError("Invalid local threshold")
        limits = (max_request_characters, max_total_characters, cache_entries, cache_bytes)
        if any(type(limit) is not int or limit < 0 for limit in limits):
            raise ValueError("Invalid provider or cache limit")
        if not 0 < timeout_seconds <= 60:
            raise ValueError("Invalid provider timeout")
        self.dictionary = dictionary
        self.provider = provider
        self.pricing = pricing
        self.local_threshold = local_threshold
        self.max_request_characters = max_request_characters
        self.max_total_characters = max_total_characters
        self.max_estimated_cost = amount(max_estimated_cost)
        self.cache_entries = cache_entries
        self.cache_bytes = cache_bytes
        self.save_callback = save_callback
        self.timeout_seconds = timeout_seconds
        self._cache = OrderedDict()
        self._cached_bytes = 0
        self._characters = 0
        self._requests = 0
        self._hits = 0
        self._lock = Lock()

    def _cost(self, billable):
        if not billable:
            return Decimal(0)
        if self.pricing.per_million_characters is None:
            return None
        return self.pricing.per_million_characters * billable / 1000000

    def _quote(self, characters, *, cached=False):
        count = 0 if cached else characters
        free = min(count, max(0, self.pricing.free_characters - self._characters))
        billable = count - free
        cost = self._cost(billable)
        return {"requestCharacters": characters, "sendCharacters": count, "freeCharacters": free,
                "billableCharacters": billable, "estimatedCost": None if cost is None else str(cost),
                "currency": self.pricing.currency, "cached": cached}

    @property
    def usage(self):
        with self._lock:
            free = min(self._characters, self.pricing.free_characters)
            paid = self._characters - free
            cost = self._cost(paid)
            return {"attemptedRequests": self._requests, "cacheHits": self._hits, "sentCharacters": self._characters,
                    "freeCharacters": free, "billableCharacters": paid,
                    "estimatedCost": None if cost is None else str(cost), "currency": self.pricing.currency}

    def _request_data(self, provider, text, direction, mode, protected_terms, named_entities):
        if not valid_text(text, self.max_request_characters):
            return None, None, None
        protected = protect_text(text, protected_terms, named_entities)
        request = ProviderRequest(protected.text, direction, mode, self.timeout_seconds)
        original = hashlib.sha256(text.encode("utf-8")).hexdigest()
        identity = json.dumps((provider.identifier, provider.revision, request.direction, request.mode, request.text, original),
                              ensure_ascii=False, separators=(",", ":"))
        return protected, request, hashlib.sha256(identity.encode("utf-8")).hexdigest()

    def estimate(self, text, direction="ja-en", mode="gaming", *, protected_terms=(), named_entities=None, use_cache=True):
        provider = self.provider
        if provider is None or not valid_text(text, self.max_request_characters):
            return None
        direction = resolved_direction(direction, text)
        if not provider.supports(direction):
            return None
        _, request, key = self._request_data(provider, text, direction, mode, protected_terms, named_entities)
        with self._lock:
            characters = len(request.text)
            cached = bool(use_cache and key in self._cache)
            quote = self._quote(characters, cached=cached)
            quote["allowed"] = characters <= self.max_request_characters and (cached or self._within_budget(characters))
            return quote

    def _within_budget(self, characters):
        total = self._characters + characters
        estimated = self._cost(max(0, total - self.pricing.free_characters))
        return total <= self.max_total_characters and (self.max_estimated_cost is None or (
            estimated is not None and estimated <= self.max_estimated_cost
        ))

    def _remember(self, key, output):
        size = len(key) + len(output.encode("utf-8"))
        if not self.cache_entries or size > self.cache_bytes:
            return
        previous = self._cache.pop(key, None)
        if previous is not None:
            self._cached_bytes -= previous[1]
        while self._cache and (len(self._cache) >= self.cache_entries or self._cached_bytes + size > self.cache_bytes):
            _, (_, previous_size) = self._cache.popitem(last=False)
            self._cached_bytes -= previous_size
        self._cache[key] = output, size
        self._cached_bytes += size

    def _provider_result(self, text, direction, mode, protected_terms, named_entities, use_cache):
        provider = self.provider
        if provider is None:
            return None, "unavailable", None
        try:
            if not provider.supports(direction):
                return None, "unsupported-direction", None
            protected, request, key = self._request_data(provider, text, direction, mode, protected_terms, named_entities)
        except ValueError:
            return None, "invalid-protected-input", None
        except Exception:
            return None, "provider-error", None
        if request is None or len(request.text) > self.max_request_characters:
            return None, "request-limit", None
        characters = len(request.text)
        with self._lock:
            if use_cache and key in self._cache:
                self._hits += 1
                self._cache.move_to_end(key)
                response = self._cache[key][0]
                return protected.restore(response), "cached", self._quote(characters, cached=True)
            quote = self._quote(characters)
            if not self._within_budget(characters):
                return None, "budget-limit", quote
            self._requests += 1
            self._characters += characters
            try:
                response = provider.translate(request)
            except Exception:
                return None, "provider-error", quote
            if not valid_text(response, self.max_request_characters * 4):
                return None, "invalid-response", quote
            restored = protected.restore(response)
            if restored is None:
                return None, "token-verification-failed", quote
            if use_cache:
                self._remember(key, response)
            return restored, "translated", quote

    def _local_good(self, local):
        score = local.get("relativeScore")
        known = local["translated"] or local.get("strategy") in {"custom", "exact", "normalized", "template"} and local.get("candidates")
        if isinstance(score, (int, float)) and not isinstance(score, bool):
            score = score / 100 if score > 1 else score
            return known and score >= self.local_threshold
        return bool(known) and local.get("strategy") in {"custom", "exact", "normalized", "template"}

    def translate(self, text, direction="ja-en", mode="gaming", *, engine="local", consent=False,
                  protected_terms=(), save=False, use_cache=True, **local_options):
        engine = engine.casefold()
        if engine not in ENGINES:
            raise ValueError("Unsupported translation engine")
        local = self.dictionary.translate(text, direction, mode, **local_options)
        result = dict(local)
        if engine == "compare":
            result["comparison"] = {"local": local["text"], "online": None}
        if engine == "local":
            result["provider"] = {"status": "disabled"}
            return result
        if local.get("strategy") == "cancelled":
            result["provider"] = {"status": "cancelled"}
            return result
        if engine == "hybrid" and self._local_good(local):
            result["provider"] = {"status": "skipped-local-confidence"}
            return result
        if consent is not True:
            result["provider"] = {"status": "consent-required"}
            return result
        direction = resolved_direction(direction, text, local)
        translated, status, quote = self._provider_result(text, direction, mode, protected_terms,
                                                          local_options.get("named_entities"), use_cache)
        unit_limit = local_options.get("max_units")
        if translated is not None and unit_limit is not None and len(translated.encode("utf-16-le")) // 2 > unit_limit:
            translated, status = None, "output-limit"
        result["provider"] = {"id": self.provider.identifier if self.provider is not None else None,
                              "status": status, "quote": quote, "usage": self.usage}
        if engine == "compare":
            result["comparison"] = {"local": local["text"], "online": translated}
        elif translated is not None and translated != text:
            result.update(text=translated, translated=True, strategy="provider", relativeScore=None,
                          segments=[{"source": text, "text": translated, "translated": True}], candidates=[translated])
            if "method" in result:
                result["method"] = "provider"
        if translated is not None and save is True and self.save_callback:
            try:
                self.save_callback(text, translated, direction, mode)
                result["provider"]["saved"] = True
            except Exception:
                result["provider"]["saved"] = False
        return result
