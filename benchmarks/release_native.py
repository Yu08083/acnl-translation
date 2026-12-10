import argparse
import gzip
import hashlib
import json
import os
import platform
import shutil
import subprocess
import tempfile
from pathlib import Path
from time import perf_counter_ns


ROOT = Path(__file__).resolve().parents[1]
CASES = {
    ("ja-en", "gaming"): {
        "こん": "Hey", "こんにちは": "Hello", "あり": "Thx", "おか": "WB", "草": "LOL", "りょ": "Got it",
        "フレぼ": "LF friends", "改札あけた": "Gate's open", "こんぶ": "Kelp", "しずえ": "Isabelle",
    },
    ("ja-en", "standard"): {
        "ミカサすきじゃない": "I don't like Mikasa", "ワンピース見てる": "Watching One Piece",
        "ワンピース見た？": "Have you seen One Piece?", "ワンピース見た?": "Have you seen One Piece?",
        "青いバラ3本ほしい": "I want 3 blue roses", "青いバラ３本ほしい": "I want 3 blue roses",
        "青いバラ1本ほしい": "青いバラ1本ほしい", "青いバラ0本ほしい": "青いバラ0本ほしい",
        "まだ進撃みてない": "I haven't watched AOT yet", "5時に集合": "Meet at 5", "２１時に集合": "Meet at 21",
        "25時に集合": "25時に集合",
    },
    ("en-ja", "gaming"): {"THX": "あり", "Isabelle": "しずえ", "Attack on Titan": "進撃の巨人"},
}
PROBES = ("ワンピース着てる", "草生えた", "庭に草が生えた", "明日あそべる？", "進撃の巨人のミカサ", "リゼロのレム", "デスノートのレム",
          "マイクラやってる？", "東京行きたい", "ラーメン食べたい", "通信落ちた", "写真とって")


def run(executable, file, arguments, source=None):
    return subprocess.run([str(executable), str(file), *arguments], input=source, capture_output=True, check=False)


def translate(executable, file, mode, phrases):
    process = run(executable, file, ["--stdin", mode], ("\n".join(phrases) + "\n").encode("utf-8"))
    process.check_returncode()
    return process.stdout.decode("utf-8", errors="strict").splitlines()


def compressed_size(file):
    with tempfile.TemporaryFile() as output:
        with file.open("rb") as source, gzip.GzipFile(fileobj=output, mode="wb", compresslevel=9, mtime=0) as compressed:
            shutil.copyfileobj(source, compressed, 256 * 1024)
        return output.tell()


def verify(executable, file, expected, version):
    with file.open("rb") as source:
        checksum = hashlib.file_digest(source, "sha256").hexdigest()
    size = file.stat().st_size
    if size != expected["size"] or checksum != expected["sha256"]:
        raise ValueError(f"Manifest size or SHA-256 mismatch: {file.name}")
    start = perf_counter_ns()
    process = run(executable, file, ["--check"])
    elapsed = (perf_counter_ns() - start) / 1_000_000
    process.check_returncode()
    actual, keys = process.stdout.decode("ascii").split()
    if version != actual:
        raise ValueError(f"Unexpected binary version: {file.name}: {actual}")
    gzip_size = compressed_size(file)
    return {"binaryBytes": size, "gzipBytes": gzip_size, "gzipRatio": gzip_size / size,
            "sha256": checksum, "keys": int(keys), "fullVerificationMs": elapsed}


def benchmark(executable, path, direction, queries):
    raw, normalized = ("ww", "WW") if direction == "ja-en" else ("thx", "THX")
    if translate(executable, path, "gaming", [raw])[0] == raw:
        return {"status": "missing-ascii-fixture", "input": raw}
    process = run(executable, path, ["--benchmark", raw, "zzznativeunregisteredtest", normalized, str(queries)])
    if process.returncode:
        return {"status": "benchmark-exit", "code": process.returncode, "input": raw}
    return {"status": "ok", "input": raw, "measurements": json.loads(process.stdout)}


def template_benchmark(executable, path, queries):
    phrase = "Do you play Minecraft?"
    process = run(executable, path, ["--benchmark", "thx", "zzznativeunregisteredtest", "THX", str(queries), phrase])
    if process.returncode:
        return {"status": "benchmark-exit", "input": phrase, "code": process.returncode}
    return {"status": "ok", "direction": "en-ja", "input": phrase,
            "measurements": json.loads(process.stdout)["templateWarm"]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("executable", type=Path)
    parser.add_argument("--api", type=Path, default=ROOT / "docs/api/v1")
    parser.add_argument("--version", default="1.1.0")
    parser.add_argument("--queries", type=int, default=250)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.queries < 1:
        parser.error("--queries must be positive")
    executable = args.executable.resolve()
    manifest = json.loads((args.api / "manifest.json").read_text(encoding="utf-8"))
    if manifest["version"] != args.version:
        parser.error(f"Expected API version {args.version}; current version is {manifest['version']}")
    report = {"version": args.version, "system": platform.platform(),
              "processor": platform.processor() or os.environ.get("PROCESSOR_IDENTIFIER"), "queryRepetitions": args.queries,
              "directions": {}, "requiredExamples": [], "nativeCoverageProbes": []}
    for direction in ("ja-en", "en-ja"):
        paths = manifest["directions"][direction]
        relative = paths["binary"]
        path = args.api / relative
        detail = verify(executable, path, manifest["files"][relative], args.version)
        if detail["keys"] != manifest["stats"]["searchKeys"][direction.split("-", 1)[0]]:
            raise ValueError(f"Binary key count differs from manifest: {direction}")
        simple = args.api / paths["simple"]
        report["directions"][direction] = {**detail, "simpleJsonBytes": simple.stat().st_size,
                                           "simpleJsonGzipBytes": compressed_size(simple),
                                           "benchmark": benchmark(executable, path, direction, args.queries)}
        for (case_direction, mode), cases in CASES.items():
            if direction != case_direction:
                continue
            answers = translate(executable, path, mode, cases)
            for source, answer in zip(cases, answers, strict=True):
                report["requiredExamples"].append({"direction": direction, "mode": mode, "source": source,
                                                    "expected": cases[source], "actual": answer, "passed": answer == cases[source]})
        if direction == "ja-en":
            report["nativeCoverageProbes"] = [{"input": source, "output": answer} for source, answer in zip(
                PROBES, translate(executable, path, "standard", PROBES), strict=True
            )]
    report["templateBenchmark"] = template_benchmark(executable, args.api / manifest["directions"]["en-ja"]["binary"], args.queries)
    output = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(output, encoding="utf-8", newline="\n")
    else:
        print(output, end="")
    return 0 if all(item["passed"] for item in report["requiredExamples"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
