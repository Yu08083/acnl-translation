import json
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clients/python"))
from english_chat import EnglishChat


class EnglishChatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = EnglishChat()

    def translation(self, source, **options):
        result = self.engine.translate(source, **options)
        self.assertIsNotNone(result, source)
        return result[0]

    def check_cases(self, cases, **options):
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(self.translation(source, **options), expected)

    def test_particles_move_around_new_objects(self):
        self.check_cases({
            "Did you pick up the coconut yesterday?": "そっちは昨日ヤシのみを拾った？",
            "Did you pick the coconut up yesterday?": "そっちは昨日ヤシのみを拾った？",
            "Could you pick three peaches up by the beach?": "浜辺の近くでモモ3個を拾ってくれる？",
            "Could you pick us up by the airport?": "空港の近くで迎えに来てくれる？",
            "I'll pick you up at seven tomorrow.": "明日7時に迎えに行くね",
            "Could you drop the fossil off at my house?": "私の家に化石を届けてくれる？",
            "We set the chair down yesterday.": "私たちは昨日イスを置いた",
            "Can you pick up the pace?": "ペースを上げてくれる？",
            "Can you pick the phone up?": "電話に出てくれる？",
        })

    def test_audio_refusal_light_and_ambiguous_reference(self):
        self.check_cases({
            "She turned down his invitation.": "彼女は彼の誘いを断った",
            "She turned down the radio.": "彼女はラジオの音量を下げた",
            "Could you turn the lights up?": "照明を明るくしてくれる？",
            "Please turn the microphone off.": "マイクを消して",
            "Can you not turn the music up?": "音楽の音量を上げないでくれる？",
        })
        self.assertIsNone(self.engine.translate("I turned it down."))
        self.assertIsNone(self.engine.translate("I turned it down.", context=("audio", "offer")))
        self.assertEqual(self.translation("I turned it down.", context=("audio",)), "それを下げた")
        self.assertEqual(self.translation("I turned it down.", context=("offer",)), "それを断った")

    def test_negation_aspect_requests_and_register(self):
        self.check_cases({
            "Don't put the watering can away yet!": "まだジョウロをしまわないで",
            "I've picked up two turnips.": "カブ2個を拾った",
            "I haven't picked the net up yet.": "まだあみを拾ってない",
            "I hadn't picked the net up yet.": "まだあみを拾ってなかった",
            "I couldn't turn the volume down.": "音量を下げられなかった",
            "Let's not close the gate.": "改札を閉めないでおこう",
            "I'm coming over later.": "あとで遊びに行くね",
            "Can I open the gate?": "改札を開けてもいい？",
            "Open the gate?": "改札を開けてくれる？",
        })
        self.check_cases({
            "Could you pick up the watering can?": "ジョウロを拾っていただけますか？",
            "I haven't opened the gate yet.": "まだ改札を開けていません",
            "Let's play Mario Kart.": "一緒にマリオカートで遊びましょう",
        }, mode="formal")

    def test_multiplayer_roles_time_and_counts(self):
        self.check_cases({
            "Wait five minutes at the museum.": "博物館で5分待って",
            "Could you give me two cherries?": "サクランボ2個を渡してくれる？",
            "They bought the table for 3,400 bells.": "あの人たちは3400ベルでテーブルを買った",
            "I traded two shells for a fossil.": "貝がら2個を化石と交換した",
            "Would you like to play Minecraft tonight?": "今夜マイクラで遊ばない？",
            "At 7 p.m., can you come over?": "午後7時に遊びに来てくれる？",
        })

    def test_demonstratives_and_bounded_incomplete_actions(self):
        self.check_cases({
            "Could you pick that shovel up?": "そのスコップを拾ってくれる？",
            "I dropped these fossils off at the shop.": "お店にこれらの化石を届けた",
            "I haven't planted those tulips.": "まだそれらのチューリップを植えていない",
            "I haven't planted tulips.": "チューリップを植えていない",
            "I haven't played this game.": "このゲームで遊んでいない",
        }, mode="standard")

    def test_typed_resolver_and_unrecognized_remainders(self):
        def resolver(surface, role):
            return {("Rosie", "person"): "ブーケ", ("Pearl Lagoon", "place"): "パール島"}.get((surface, role))

        self.check_cases({
            "Will you pick Rosie up at Pearl Lagoon?": "パール島でブーケを迎えに行ってくれる？",
            "Rosie will plant two roses at Pearl Lagoon.": "ブーケはパール島でバラ2本を植える",
        }, resolve=resolver)
        self.assertEqual(self.translation("Can you pick 400 apples up?"), "リンゴ400個を拾ってくれる？")
        for phrase in ("Can you pick Rosie up?", "Pick up a glitterflame.", "Pick the peach up before the meteor shower.",
                       "She turned it sideways.", "Could you pick up the pear and then close the gate?", "Pick up the pear @",
                       "Go to the beach at 28:15.", "Should we put the chair down at the head of the bed?"):
            with self.subTest(phrase=phrase):
                self.assertIsNone(self.engine.translate(phrase))
        self.assertIsNone(self.engine.translate("pick up " + "unregistered " * 35))

    def test_resource_json_has_unique_keys_and_frame_ids(self):
        def unique(items):
            output = dict(items)
            self.assertEqual(len(output), len(items))
            return output

        data = json.loads((ROOT / "data/hybrid/english-frames.json").read_text(encoding="utf-8"), object_pairs_hook=unique)
        frames = data["frames"]
        self.assertEqual(len({frame["id"] for frame in frames}), len(frames))
        self.assertTrue(all(frame["head"] in data["verbs"] for frame in frames))


if __name__ == "__main__":
    unittest.main()
