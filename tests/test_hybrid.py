import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "clients/python")]

from hybrid import Conversations, HybridDictionary
from preferences import LocalPreferences


class HybridTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dictionary = HybridDictionary(ROOT / "docs/api/v1")

    def test_regressions(self):
        pairs = {
            "こん": "Hey", "こんぶ": "Kelp", "ミカサすき": "I like Mikasa", "ミカサすきじゃない": "I don't like Mikasa",
            "ワンピース見てる": "Watching One Piece", "ワンピースみてる": "Watching One Piece", "ワンピース着てる": "Wearing a dress",
            "草": "LOL", "草生えた": "LOL", "草を抜く": "Pull weeds", "庭に草が生えた": "Grass grew in the garden",
            "通信落ちた": "Got disconnected", "試験落ちた": "Failed the exam", "眠いから落ちる": "I'm sleepy, so I'm logging off",
            "写真とって": "Take a pic", "アイテムとって": "Pick up the item", "やばいこの曲": "This song is insane",
            "やばい遅刻する": "Oh no, I'm gonna be late", "行かなくていい": "You don't have to go", "行っちゃだめ": "You mustn't go",
            "青いバラ3本ほしい": "I want 3 blue roses", "明日あそべる？": "Can u play tomorrow?", "まだ進撃みてない": "Haven't watched AOT yet",
            "ミカサ cute": "Mikasa is cute", "フレンドとplayしたい": "I wanna play with my friend", "今日AFKする": "I'll be AFK today",
            "thx あり": "Thanks", "ミカサが一番好き": "Mikasa is my favorite", "進撃の巨人見た？": "Seen Attack on Titan?",
        }
        for source, target in pairs.items():
            with self.subTest(source=source):
                self.assertEqual(self.dictionary.translate(source, max_ms=1800)["text"], target)

    def test_unseen_compositions_and_debug(self):
        pairs = {"面接に落ちた": "Failed the interview", "公園で草が生えた": "Grass grew in the park",
                 "みんなとplayしたい": "I wanna play with everyone", "赤いバラを4本ください": "Can I have 4 red roses?",
                 "明後日フレンドに白いバラを6本あげる": "I'll give my friend 6 white roses the day after tomorrow."}
        for source, target in pairs.items():
            with self.subTest(source=source):
                translation = self.dictionary.translate(source, debug=True)
                self.assertEqual(translation["text"], target)
                self.assertIn("tokens", translation["detail"])
        response = self.dictionary.translate("写真を撮って", mode="literal")
        self.assertEqual(response["text"], "Take a photo")
        self.assertEqual(self.dictionary.translate("青いバラ1本ほしい")["text"], "青いバラ1本ほしい")

    def test_context_lifetime_and_privacy(self):
        moment = [0]
        context = Conversations(ttl=5, clock=lambda: moment[0])
        dictionary = HybridDictionary(ROOT / "docs/api/v1", conversations=context)
        dictionary.translate("進撃みた？", conversation="room", speaker="a")
        self.assertEqual(dictionary.translate("まだみてない", conversation="room", speaker="b")["text"], "Not yet.")
        self.assertEqual(dictionary.translate("兵長もすき", conversation="room", speaker="b")["text"], "I like Captain Levi too")
        self.assertEqual(dictionary.translate("兵長もすき", conversation="other", speaker="b")["text"], "兵長もすき")
        moment[0] = 6
        self.assertEqual(dictionary.translate("兵長もすき", conversation="room", speaker="b")["text"], "兵長もすき")
        url = "ありがとう https://example.org/1234-5678-9012 @my_name"
        self.assertEqual(dictionary.translate(url)["text"], url)
        plant_result = "Grass grew" if "packs/grammar/composition.json" in dictionary.manifest["files"] else "草生えた"
        self.assertEqual(dictionary.translate("草生えた", context=["botany"])["text"], plant_result)

    def test_custom_dictionary_and_learning(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "preferences.json"
            prefs = LocalPreferences(path, enabled_learning=True)
            dictionary = HybridDictionary(ROOT / "docs/api/v1", preferences=prefs)
            first = dictionary.translate("こん")
            prefs.edit("こん", "Heya")
            self.assertEqual(dictionary.translate("こん")["text"], "Heya")
            prefs.edit("こん", "Heya", enabled=False)
            self.assertEqual(dictionary.translate("こん")["text"], first["text"])
            for _ in range(2):
                prefs.observe("こん", "ja-en", "gaming", "Hi", ["Hey", "Hi"])
            self.assertIsNone(prefs.preferred("こん", "ja-en", "gaming", ["Hey", "Hi"]))
            prefs.observe("こん", "ja-en", "gaming", "Hi", ["Hey", "Hi"])
            self.assertEqual(LocalPreferences(path, enabled_learning=True).preferred("こん", "ja-en", "gaming", ["Hey", "Hi"]), "Hi")
            prefs.reset(learning_only=True)
            self.assertIsNone(prefs.preferred("こん", "ja-en", "gaming", ["Hey", "Hi"]))

    def test_budget_and_correction(self):
        self.assertEqual(self.dictionary.translate("こん", cancel=lambda: True)["strategy"], "cancelled")
        self.assertEqual(self.dictionary.translate("ミカサすきじゃない", max_units=5)["text"], "ミカサすきじゃない")
        self.assertEqual(self.dictionary.translate("こんにちわ", corrections=True)["text"], "Hello")
        self.assertEqual(self.dictionary.translate("good mornign", "en-ja", corrections=True)["text"], "おはよう")
        self.assertEqual(self.dictionary.translate("ミカザ", corrections=True)["text"], "ミカザ")


if __name__ == "__main__":
    unittest.main()
