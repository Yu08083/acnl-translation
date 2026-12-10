import contextlib
import functools
import http.server
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "clients/python")]

from client import Dictionary
from generate_delta import apply_delta, generate_delta
from generate_manifest import digest, generate_manifest
from model import write_json
from normalize import bucket, normalize
from update import read_pointer, rollback, update


RELEASE = ROOT / "docs/api/v1"


class TranslationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dictionary = Dictionary(RELEASE)

    def test_chat_examples(self):
        for source, target in {"こん":"Hey", "こんちゃ":"Hi", "こんにちは":"Hello", "あり":"Thx", "おか":"WB",
                               "草":"LOL", "りょ":"Got it", "フレぼ":"LF friends", "改札あけた":"Gate's open",
                               "まじ？":"Fr?", "おｋ":"OK", "おk":"OK", "おけ":"OK", "オケ":"OK", "ＯＫ":"OK",
                               "wwwww":"LMAO", "ありがとー":"Thanks", "おいフル":"Perfect fruit"}.items():
            with self.subTest(source=source):
                self.assertEqual(self.dictionary.translate(source)["text"], target)

    def test_reverse(self):
        for source, target in {"hey":"こん", "hi":"こん", "hello":"こんにちは", "thx":"あり", "THX":"あり", "wb":"おか", "lol":"草"}.items():
            with self.subTest(source=source):
                self.assertEqual(self.dictionary.translate(source, "en-ja")["text"], target)

    def test_safe_matching(self):
        self.assertNotIn("Hey", self.dictionary.translate("こんぶ")["text"])
        self.assertEqual(self.dictionary.translate("草を抜く")["text"], "草を抜く")
        self.assertNotEqual(self.dictionary.translate("草", context=["botany"])["text"], "LOL")
        for text in ("未登録テスト文字列×ぴょぉ", "", "あ" * 4300, "\ud800"):
            self.assertEqual(self.dictionary.translate(text)["text"], text)

    def test_names_and_templates(self):
        self.assertEqual(self.dictionary.translate("しずえ")["text"], "Isabelle")
        self.assertEqual(self.dictionary.translate("3分まって")["text"], "Wait 3 min")
        self.assertNotEqual(self.dictionary.translate("りんごほしい")["text"], "りんごほしい")
        self.assertEqual(self.dictionary.translate("ホゲホゲほしい")["text"], "ホゲホゲほしい")

    def test_entertainment_translation(self):
        for source, target in {"進撃の巨人": "Attack on Titan", "進撃": "AOT", "ミカサ": "Mikasa",
                               "ミカサすき": "I like Mikasa", "五条悟": "Satoru Gojo", "鬼滅みた？": "Seen Demon Slayer?",
                               "リゼロ": "Re:Zero", "領域展開": "Domain Expansion", "推しキャラ": "Fav character",
                               "ネタバレ": "Spoilers", "進撃の巨人のミカサ": "Mikasa from Attack on Titan",
                               "12話みた": "Watched ep 12", "2期みてる": "Watching season 2"}.items():
            with self.subTest(source=source):
                self.assertEqual(self.dictionary.translate(source)["text"], target)
        for source, target in {"Mikasa": "ミカサ", "AOT": "進撃", "Attack on Titan": "進撃の巨人",
                               "Watched ep 12": "12話みた", "I like Mikasa": "ミカサすき"}.items():
            with self.subTest(source=source):
                self.assertEqual(self.dictionary.translate(source, "en-ja")["text"], target)

    def test_entertainment_collisions_and_packs(self):
        self.assertEqual(self.dictionary.translate("進撃の巨人", context=["titan"])["text"], "Attack Titan")
        self.assertEqual(self.dictionary.translate("ナルト", context=["food"])["text"], "Naruto fish cake")
        self.assertEqual(self.dictionary.translate("ナルト")["text"], "ナルト")
        self.assertEqual(self.dictionary.translate("ワンピース")["text"], "ワンピース")
        self.assertEqual(self.dictionary.translate("ワンピース", context=["clothing"])["text"], "Dress")
        self.assertEqual(self.dictionary.translate("レム")["text"], "レム")
        matches = self.dictionary.search("レム", category="media.character")
        self.assertTrue({"anime.re-zero", "anime.death-note"} <= {row.get("seriesId") for row in matches})
        self.assertEqual(self.dictionary.translate("レム", context=["anime.re-zero"])["text"], "Rem")
        self.assertTrue({"base", "entertainment"} <= set(self.dictionary.manifest["packs"]))

    def test_normalization(self):
        self.assertEqual(normalize("  ＡＢＣ１２３  ", "en"), "abc123")
        self.assertEqual(normalize("  ﾋﾟﾝｸ？  ", "ja"), "ぴんく")
        self.assertEqual(normalize("WｗW", "ja"), "ww")
        with self.assertRaises(UnicodeDecodeError):
            b"\xff\xc0\x80".decode("utf-8")

    def test_cli_batch(self):
        result = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "clients/python/cli.py")],
                                input="こん\nあり\n", capture_output=True, text=True, encoding="utf-8", check=True)
        self.assertEqual(result.stdout.splitlines(), ["Hey", "Thx"])


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


@contextlib.contextmanager
def host(directory):
    handler = functools.partial(QuietHandler, directory=directory)
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


def test_release(path, version, changed=False, previous=None):
    metadata = {"version": version, "updatedAt": "2026-12-11T00:00:00Z", "minimumClientVersion": "1.0.0",
                "binaryFormatVersion": 1}
    targets = {"ja-en": {"simple": "ja-en.json", "binary": "ja-en.bin", "shards": {}, "rawShards": {}}}
    for file in ("stats.json", "version.json", "templates.json", "categories/index.json", "sources.json", "ja-en.json"):
        write_json(path / file, {})
    (path / "ja-en.bin").write_bytes(b"a" * 50000 + (b"B" if changed else b"b"))
    deltas = []
    if previous:
        delta = "deltas/1.0.0/ja-en.bin.acdp"
        generate_delta(previous / "ja-en.bin", path / "ja-en.bin", path / delta)
        deltas.append({"from": "1.0.0", "to": version, "target": "ja-en.bin", "path": delta,
                       "baseSha256": digest(previous / "ja-en.bin")})
    write_json(path / "deltas/index.json", deltas)
    return generate_manifest(path, metadata, targets, {}, deltas)


class UpdateTest(unittest.TestCase):
    def test_update_delta_interruption_rollback(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old, new, store = (root / name for name in ("old", "new", "cache"))
            test_release(old, "1.0.0")
            manifest = test_release(new, "1.0.1", True, old)
            with host(old) as url:
                active, state = update(url, store)
                self.assertEqual(state, "updated")
                self.assertEqual(update(url, store)[1], "current")
            with self.assertRaises(OSError):
                update(url, store)
            self.assertEqual(read_pointer(store, "current"), active)
            with host(new) as url:
                with self.assertRaises(InterruptedError):
                    update(url, store, cancel=lambda: True)
                self.assertEqual(read_pointer(store, "current"), active)
                cached_base = active / "ja-en.bin"
                detail = manifest["files"]["ja-en.bin"]
                patch = new / manifest["deltas"][0]["path"]
                apply_delta(cached_base, patch, root / "reconstructed", detail["sha256"], detail["size"])
                self.assertEqual(digest(root / "reconstructed"), detail["sha256"])
                patch.write_bytes(b"broken")
                target = new / "ja-en.bin"
                data = target.read_bytes()
                target.write_bytes(b"x" * len(data))
                with self.assertRaises(ValueError):
                    update(url, store)
                self.assertEqual(read_pointer(store, "current"), active)
                target.write_bytes(data)
                published, state = update(url, store)
                self.assertEqual(state, "updated")
                self.assertEqual(digest(published / "ja-en.bin"), detail["sha256"])
            with host(old) as url:
                self.assertEqual(update(url, store)[1], "stale-manifest")
            self.assertEqual(rollback(store), active)
            self.assertEqual(read_pointer(store, "current"), active)


if __name__ == "__main__":
    unittest.main()
