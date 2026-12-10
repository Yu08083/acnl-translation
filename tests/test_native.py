import hashlib
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / "clients/cpp"
sys.path.insert(0, str(ROOT / "scripts"))
from generate_binary import generate_binary
from normalize import normalize


def row(source, value, *, category="chat.greeting", priority=10, modes=None, **metadata):
    return dict(source=source, category=category, priority=priority, modes={"standard": value, **(modes or {})}, **metadata)


def template(identifier, pattern, slots, text):
    return dict(id=identifier, pattern=pattern, slots=slots, category="chat", priority=100, modes={"standard": text})


def write(path, values, templates=(), version="1.0.0", language="ja"):
    records = {}
    for entry in values:
        records.setdefault(normalize(entry["source"], language), []).append(entry)
    generate_binary(path, records, version, source_language=language, templates=templates)


def compile_native(output, source):
    compiler = os.environ.get("CXX", "g++")
    sources = [str(NATIVE / "src" / f"{name}.cpp") for name in ("dictionary", "text", "templates", "cache")]
    libraries = ["-lpsapi"] if os.name == "nt" else []
    subprocess.run([compiler, "-O2", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-pedantic",
                    "-I", str(NATIVE / "include"), *sources, str(source), *libraries, "-o", str(output)], check=True)


class NativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which(os.environ.get("CXX", "g++")):
            raise RuntimeError("A C++17 compiler is required for binary interoperability tests")
        cls.temporary = tempfile.TemporaryDirectory(prefix="acnl-native-test-")
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.root = Path(cls.temporary.name)
        binary_suffix = ".exe" if os.name == "nt" else ""
        cls.cli = cls.root / f"acnl-dict{binary_suffix}"
        cls.probe = cls.root / f"native-probe{binary_suffix}"
        cls.japanese = cls.root / "ja-en.bin"
        cls.english = cls.root / "en-ja.bin"
        cls.entertainment = cls.root / "media.bin"
        compile_native(cls.cli, NATIVE / "src/main.cpp")
        compile_native(cls.probe, ROOT / "tests/native_probe.cpp")
        write(cls.japanese, [
            row("こん", "Hey", kind="phrase"), row("こんにちは", "Hello", kind="phrase"),
            row("りょ", "Got it", kind="phrase"), row("あり", "Thx", kind="phrase"),
            row("おか", "WB", kind="phrase"), row("改札あけた", "Gate's open", kind="phrase"),
            row("フレぼ", "LF friends", kind="phrase"), row("草", "LOL", flags=["slang"]),
            row("草", "grass", context=["botany"], flags=["context-required"]),
            row("オケ", "OK"), row("おk", "OK"), row("OK", "OK"), row("ww", "LOL"), row("wwwww", "LMAO"),
            row("が", "Dakuten"), row("カフェ", "Café"), row("リンゴ", "apple", slotTypes=["item"], kind="name"),
            row("こんぶ", "Kelp", slotTypes=["food"]), row("青いバラ", "blue roses", slotTypes=["item"]),
            row("草生えた", "LOL", kind="phrase"), row("庭に草が生えた", "Grass grew in the garden", kind="phrase"),
            row("明日あそべる？", "Can you play tomorrow?", kind="phrase"),
            row("ワンピース", "a dress", category="clothing", slotTypes=["item"]),
            row("しずえ", "Isabelle", category="acnl.npcs", kind="name"),
            row("ありがとう", "Thank you", modes={"compact": "Thx"}),
            row("こうしょう", "negotiation", priority=1), row("こうしょう", "injury", priority=1),
        ], [template("item", "{item}ほしい", {"item": "item"}, "I want {item}"),
            template("player", "{person}どこ？", {"person": "player"}, "Where's {person}?"),
            template("number", "{number}分まって", {"number": "number"}, "Wait {number} min"),
            template("item.quantity", "{item}{number}本ほしい", {"item": "item", "number": "quantity_plural"}, "I want {number} {item}"),
            template("minutes.declare", "{number}分", {"number": "quantity"}, "{number} min"),
            template("minutes.question", "{number}分？", {"number": "quantity"}, "Wait {number} min?"),
            template("time.meet", "{number}時に集合", {"number": "time"}, "Meet at {number}"),
            template("wear", "{item}着てる", {"item": "item"}, "I'm wearing {item}")])
        write(cls.english, [row("thx", "あり", kind="phrase"), row("Isabelle", "しずえ"), row("café", "カフェ"),
                            row("can", "缶", kind="name"), row("morning", "おはよう", kind="phrase")], language="en")
        write(cls.entertainment, [
            row("進撃の巨人", "Attack on Titan", category="media.anime", slotTypes=["anime"], id="aot"),
            row("進撃", "Attack on Titan", category="media.anime", slotTypes=["anime"], id="aot"),
            row("ミカサ", "Mikasa", category="media.character", slotTypes=["character"], seriesId="aot"),
            row("リゼロ", "Re:ZERO", category="media.anime", slotTypes=["anime"], id="rezero"),
            row("デスノート", "Death Note", category="media.anime", slotTypes=["anime"], id="death-note"),
            row("ワンピース", "One Piece", category="media.anime", slotTypes=["anime"], id="op"),
            row("レム", "Rem", category="media.character", slotTypes=["character"], seriesId="rezero"),
            row("レム", "Rem the Shinigami", category="media.character", slotTypes=["character"], seriesId="death-note"),
        ], [template("related", "{anime}の{character}", {"anime": "anime", "character": "character"}, "{character} from {anime}"),
            template("not.like", "{character}すきじゃない", {"character": "character"}, "I don't like {character}"),
            template("watch", "{anime}見てる", {"anime": "anime"}, "I'm watching {anime}"),
            template("not.yet", "まだ{anime}みてない", {"anime": "anime"}, "I haven't watched {anime} yet")])

    def run_cli(self, path, arguments, source=None, expected=0):
        process = subprocess.run([self.cli, path, *arguments], input=source, capture_output=True)
        self.assertEqual(process.returncode, expected, process.stderr.decode("utf-8", errors="replace"))
        return process.stdout.decode("utf-8").splitlines()

    def test_bidirectional_and_safe_fallback(self):
        cases = {
            "こん": "Hey", "こんにちは": "Hello", "あり": "Thx", "おか": "WB", "草": "LOL", "りょ": "Got it",
            "フレぼ": "LF friends", "改札あけた": "Gate's open", "こんぶ": "Kelp", "こんぶがある": "こんぶがある", "草が生えてる": "草が生えてる",
            "知らない文です": "知らない文です", "リンゴほしい": "I want apple", "しずえ": "Isabelle", "２分まって": "Wait 2 min",
            "庭に草が生えた": "Grass grew in the garden", "草生えた": "LOL", "明日あそべる？": "Can you play tomorrow?",
            "青いバラ3本ほしい": "I want 3 blue roses", "青いバラ３本ほしい": "I want 3 blue roses",
            "青いバラ1本ほしい": "青いバラ1本ほしい", "青いバラ０１本ほしい": "青いバラ０１本ほしい", "青いバラ0本ほしい": "青いバラ0本ほしい",
            "2分": "2 min", "2分？": "Wait 2 min?", "2分?": "Wait 2 min?",
            "5時に集合": "Meet at 5", "２１時に集合": "Meet at 21", "25時に集合": "25時に集合",
            "おｋ": "OK", "おk": "OK", "おけ": "OK", "オケ": "OK", "ＯＫ": "OK", "wwwwww": "LMAO", "ｶﾞ": "Dakuten",
            "か\u3099": "Dakuten", "ｶﾌｪ": "Café", "こうしょう": "こうしょう", "": "",
        }
        data = ("\n".join(cases) + "\n").encode()
        self.assertEqual(self.run_cli(self.japanese, ["--stdin"], data), list(cases.values()))
        self.assertEqual(self.run_cli(self.japanese, ["--stdin", "gaming", "botany"], "草\n".encode()), ["grass"])
        self.assertEqual(self.run_cli(self.japanese, ["--stdin", "standard", "", "3"], "ありがとう\n".encode()), ["Thx"])
        self.assertEqual(self.run_cli(self.english, ["--stdin"], "THX\nthx\nIsabelle\ncafe\u0301\n".encode()), ["あり", "あり", "しずえ", "カフェ"])
        self.run_cli(self.japanese, ["--stdin"], b"\xc0\xaf\n", 1)
        self.run_cli(self.japanese, ["--stdin"], b"x" * 4500 + b"\n", 1)

    def test_native_probe(self):
        subprocess.run([self.probe, self.japanese, self.entertainment], check=True)

    def test_unknown_english_clause_keeps_words(self):
        phrases = ["I left the empty can under the bridge.", "Did you paint the can this morning?", "thx! I left the empty can here."]
        expected = phrases[:2] + ["あり! I left the empty can here."]
        result = self.run_cli(self.english, ["--stdin"], ("\n".join(phrases) + "\n").encode())
        self.assertEqual(result, expected)

    def test_binary_validation(self):
        self.assertEqual(self.run_cli(self.japanese, ["--check"])[0].split()[0], "1.0.0")
        damaged = self.root / "damaged.bin"
        original = self.japanese.read_bytes()
        for payload in [b"BAD!" + original[4:], original[:-1], original[:-1] + bytes([original[-1] ^ 1])]:
            damaged.write_bytes(payload)
            self.run_cli(damaged, ["--check"], expected=1)
        for offset in (32, 96):
            payload = bytearray(original)
            struct.pack_into("<I", payload, offset, 0xFFFFFFFC)
            struct.pack_into("<I", payload, 48, 0)
            struct.pack_into("<I", payload, 48, zlib.crc32(payload))
            damaged.write_bytes(payload)
            self.run_cli(damaged, ["--check"], expected=1)

    def test_safe_update_cancel_recovery_and_rollback(self):
        with tempfile.TemporaryDirectory(dir=self.root) as temp:
            prefix = Path(temp) / "en-ja"
            newer = Path(temp) / "candidate.bin"
            write(newer, [row("thx", "Thanks")], language="en", version="1.0.1")
            files = [self.english, newer]
            manifests = [[str(path.stat().st_size), hashlib.sha256(path.read_bytes()).hexdigest()] for path in files]
            self.run_cli(prefix, ["--cached", "thx"], expected=1)
            self.run_cli(prefix, ["--install", files[0], *manifests[0]])
            self.assertEqual(self.run_cli(prefix, ["--cached", "thx"]), ["あり"])
            self.run_cli(prefix, ["--install", files[1], manifests[1][0], "0" * 64], expected=1)
            self.run_cli(prefix, ["--cancel-install", files[1], *manifests[1]], expected=1)
            self.assertEqual(self.run_cli(prefix, ["--cached", "thx"]), ["あり"])
            self.run_cli(prefix, ["--install", files[1], *manifests[1]])
            self.assertEqual(self.run_cli(prefix, ["--cached", "thx"]), ["Thanks"])
            self.run_cli(prefix, ["--install", files[0], *manifests[0]], expected=1)
            self.run_cli(prefix, ["--rollback"])
            self.assertEqual(self.run_cli(prefix, ["--cached", "thx"]), ["あり"])
            newest = max(prefix.parent.glob("*.ready"), key=lambda marker: int.from_bytes(marker.read_bytes()[4:12], "little"))
            newest.with_suffix(".bin").write_bytes(b"interrupted write")
            self.assertEqual(self.run_cli(prefix, ["--cached", "thx"]), ["Thanks"])


if __name__ == "__main__":
    unittest.main()
