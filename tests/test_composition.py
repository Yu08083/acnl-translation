import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "clients/python")]

from compile_composition import compile_composition
from japanese_chat import JapaneseChat


class JapaneseCompositionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = ROOT / "data/hybrid/composition.json"
        cls.composer = JapaneseChat(compile_composition(source))

    def compose(self, text, mode="gaming", context=(), names=None):
        typed = names or {}
        return self.composer.translate(text, mode, set(context), lambda word, kind: typed.get((word, kind)))

    def test_semantic_frames(self):
        for source, target in (
            ("昨日手紙を送らなかった", "I didn't send a letter yesterday"),
            ("手紙を送った？", "Did you send a letter?"),
            ("明日オレンジを買う", "I'll buy an orange tomorrow"),
            ("あみ持ってきて", "Please bring a net"),
            ("住民に手紙を送った", "I sent a letter to a villager"),
            ("村には午後8時に来る？", "Will you come to the town at 8 PM?"),
            ("いまカブ売ってる？", "Are you selling turnips now?"),
            ("回線が落ちたよ", "I got disconnected"),
            ("アプリが落ちたね", "The app crashed"),
            ("検定に落ちた", "I failed the qualification exam"),
            ("棚から石が落ちた", "A rock fell from the shelf"),
            ("白いバラを3本買った", "I bought 3 white roses"),
            ("紫のチューリップ2本売った", "I sold 2 purple tulips"),
            ("ランプを900ベルで売った", "I sold a lamp for 900 Bells"),
            ("カブを1個買った", "I bought 1 turnip"),
            ("スクショ撮って", "Please take a screenshot"),
            ("彼女は学校に行かなくていい？", "Is it okay if she doesn't go to school?"),
            ("家に行く", "I go home"),
            ("改札が開いてるよ", "The gate is open"),
            ("彼女はまだ起きてる？", "Is she still awake?"),
            ("彼女はさっき寝てた", "She was asleep earlier"),
            ("彼はもう家に着いてる", "He has already arrived at home"),
            ("昨日手紙を送れなかった", "I couldn't send a letter yesterday"),
            ("赤いバラを2本買ってきた", "I bought 2 red roses and brought them back"),
        ):
            with self.subTest(source=source):
                result = self.compose(source)
                self.assertIsNotNone(result)
                self.assertEqual(result[0], target)

    def test_unknown_ambiguity_and_grammar_guards(self):
        for source in ("落ちた", "ずいめいを取った", "ビーチを2本買った", "赤いバラを40席買った", "あみといよがを買った",
                       "ジョパルの村に行く", "家に27時に来る", "ウメノを送る", "ものりきを開けた？", "明日駅に行かない？", "回線が落ちた？",
                       "メールを送ってきた"):
            with self.subTest(source=source):
                self.assertIsNone(self.compose(source))

    def test_typed_lookup_limits_and_connector(self):
        result = self.compose("そらにメッセージを送った", names={("そら", "character"): "Sora"})
        self.assertEqual(result[0], "I sent a message to Sora")
        result = self.compose("博物館に行ったけど博物館が開かなかった")
        self.assertIsNone(result)
        result = self.compose("駅に行ったけど雨が降った")
        self.assertEqual(result[0], "I went to the station, but it rained")
        self.assertIsNone(self.composer.translate("手紙を送った", "gaming", set(), lambda *_: None, lambda: True))


if __name__ == "__main__":
    unittest.main()
