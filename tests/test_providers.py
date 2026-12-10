import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "clients/python"))
from providers import MockProvider, Pricing, TranslationRouter, protect_text


class LocalDictionary:
    def translate(self, text, direction, mode, **options):
        translated = text in {"こん", "候補"}
        score = {"こん": 0.98, "候補": 20}.get(text, 0)
        output = {"こん": "Hey", "候補": "Local candidate"}.get(text, text)
        return {"text": output, "translated": translated, "relativeScore": score, "strategy": "exact" if translated else "unchanged",
                "segments": [{"source": text, "text": output, "translated": translated}], "candidates": [output] if translated else []}


class ProviderTests(unittest.TestCase):
    def test_default_offline_consent_and_hybrid_threshold(self):
        provider = MockProvider(lambda request: "Online candidate")
        router = TranslationRouter(LocalDictionary(), provider)
        self.assertEqual(router.translate("候補")["text"], "Local candidate")
        result = router.translate("候補", engine="online", consent="true")
        self.assertEqual(result["provider"]["status"], "consent-required")
        self.assertEqual(router.translate("こん", engine="hybrid", consent=True)["provider"]["status"], "skipped-local-confidence")
        self.assertEqual(provider.calls, 0)
        self.assertEqual(router.translate("候補", engine="hybrid", consent=True)["text"], "Online candidate")
        self.assertEqual(provider.calls, 1)

    def test_masks_urls_codes_quantities_and_supplied_names(self):
        requests = []

        def render(request):
            requests.append(request)
            return "Send [[ACNL_0000]] [[ACNL_0001]] [[ACNL_0002]] [[ACNL_0003]]"

        original = "https://example.test/url、1234-5678-9012、アリスに３本"
        provider = MockProvider(render)
        router = TranslationRouter(LocalDictionary(), provider)
        options = {"named_entities": {"player": {"アリス": "Alice"}}}
        estimate = router.estimate(original, **options)
        self.assertEqual(provider.calls, 0)
        self.assertTrue(estimate["allowed"])
        result = router.translate(original, engine="online", consent=True, **options)
        self.assertEqual(result["text"], "Send https://example.test/url 1234-5678-9012 アリス ３")
        self.assertEqual(result["strategy"], "provider")
        self.assertEqual(estimate["sendCharacters"], len(requests[0].text))
        for secret in ("example.test", "1234-5678-9012", "アリス", "３"):
            self.assertNotIn(secret, requests[0].text)
            self.assertNotIn(secret, repr(router._cache))
        self.assertEqual(protect_text("malice met Alice", ["Alice"]).text, "malice met [[ACNL_0000]]")

    def test_unmodified_token_order_count_and_spelling(self):
        original = "Aliceと https://example.test/ で会う"
        cases = (
            "[[ACNL_0001]] [[ACNL_0000]]",
            "[[ACNL_0000]]",
            "[[ACNL_0000]] [[ACNL_0001]] [[ACNL_0001]]",
            "[[ACNL_0000 ]] [[ACNL_0001]]",
            "[[ACNL_0000]][[ACNL_0001]]",
            "[[ACNL_0000]] [[ACNL_0001]] [[ acnl_0010 ]]",
        )
        for response in cases:
            with self.subTest(response=response):
                provider = MockProvider(lambda _: response)
                router = TranslationRouter(LocalDictionary(), provider)
                result = router.translate(original, engine="online", consent=True, protected_terms=["Alice"])
                self.assertEqual(result["text"], original)
                self.assertEqual(result["provider"]["status"], "token-verification-failed")
                self.assertEqual(len(router._cache), 0)

    def test_compare_quota_exact_repeat_cache_and_bypass(self):
        provider = MockProvider(lambda request: "External translation")
        router = TranslationRouter(LocalDictionary(), provider, pricing=Pricing(4, "1000000"),
                                   max_total_characters=7, max_estimated_cost="3", cache_entries=1)
        source = "unknown"
        estimate = router.estimate(source)
        self.assertEqual((estimate["freeCharacters"], estimate["billableCharacters"], estimate["estimatedCost"]), (4, 3, "3"))
        compare = router.translate(source, engine="compare", consent=True)
        self.assertEqual(compare["comparison"], {"local": source, "online": "External translation"})
        self.assertEqual(compare["text"], source)
        repeated = router.translate(source, engine="online", consent=True)
        self.assertEqual(repeated["provider"]["status"], "cached")
        self.assertEqual(repeated["provider"]["quote"]["sendCharacters"], 0)
        self.assertEqual(router.estimate(source)["estimatedCost"], "0")
        self.assertFalse(router.estimate(source, use_cache=False)["allowed"])
        self.assertEqual(router.translate(source, engine="online", consent=True, use_cache=False)["provider"]["status"], "budget-limit")
        self.assertEqual(provider.calls, 1)
        self.assertEqual(router.usage["sentCharacters"], 7)

    def test_different_protected_values_cache_separately_and_evict(self):
        provider = MockProvider(lambda request: "I want " + request.text)
        router = TranslationRouter(LocalDictionary(), provider, cache_entries=1)
        self.assertEqual(router.translate("1", engine="online", consent=True)["text"], "I want 1")
        self.assertEqual(router.translate("2", engine="online", consent=True)["text"], "I want 2")
        self.assertEqual(router.translate("1", engine="online", consent=True)["text"], "I want 1")
        self.assertEqual(provider.calls, 3)
        self.assertEqual(len(router._cache), 1)
        self.assertEqual(len(next(iter(router._cache))), 64)

    def test_rejection_error_unknown_price_and_explicit_save(self):
        def timeout(_):
            raise TimeoutError("private message")

        provider = MockProvider(timeout)
        router = TranslationRouter(LocalDictionary(), provider)
        result = router.translate("候補", engine="online", consent=True)
        self.assertEqual(result["text"], "Local candidate")
        self.assertEqual(result["provider"]["status"], "provider-error")
        self.assertNotIn("private message", repr(result))
        self.assertEqual(router.translate("候補", "fr-ja", engine="online", consent=True)["provider"]["status"], "unsupported-direction")
        self.assertEqual(router.translate("[[ACNL_0000]]", engine="online", consent=True)["provider"]["status"], "invalid-protected-input")
        unknown = TranslationRouter(LocalDictionary(), provider, pricing=Pricing(per_million_characters=None), max_estimated_cost=0)
        self.assertFalse(unknown.estimate("候補")["allowed"])
        self.assertEqual(unknown.translate("候補", engine="online", consent=True)["provider"]["status"], "budget-limit")
        self.assertEqual(provider.calls, 1)

        saved = []
        router = TranslationRouter(LocalDictionary(), MockProvider(lambda _: "📗📘"), save_callback=lambda *entry: saved.append(entry))
        self.assertEqual(router.translate("候補", engine="online", consent=True, save=True, max_units=3)["provider"]["status"], "output-limit")
        router.translate("候補", engine="online", consent=True)
        self.assertEqual(saved, [])
        self.assertTrue(router.translate("候補", engine="online", consent=True, save=True)["provider"]["saved"])
        self.assertEqual(saved, [("候補", "📗📘", "ja-en", "gaming")])

    def test_auto_direction_and_cancelled_local_are_respected(self):
        provider = MockProvider(lambda request: request.direction)
        router = TranslationRouter(LocalDictionary(), provider)
        self.assertEqual(router.translate("whatever", "auto", engine="online", consent=True)["text"], "en-ja")
        self.assertTrue(router.estimate("whatever", "auto")["cached"])
        self.assertEqual(router.translate("そのまま", "auto", engine="online", consent=True)["text"], "ja-en")

        class CancelledDictionary(LocalDictionary):
            def translate(self, *args, **kwargs):
                return {**super().translate(*args, **kwargs), "strategy": "cancelled"}

        router = TranslationRouter(CancelledDictionary(), provider)
        self.assertEqual(router.translate("early exit", engine="online", consent=True)["provider"]["status"], "cancelled")
        self.assertEqual(provider.calls, 2)


if __name__ == "__main__":
    unittest.main()
