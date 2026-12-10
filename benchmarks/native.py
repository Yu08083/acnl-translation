import argparse
import gzip
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from time import perf_counter_ns


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from generate_binary import generate_binary
from generate_delta import apply_delta, generate_delta
from generate_manifest import digest


SCALES = (1_000, 10_000, 50_000, 100_000, 300_000, 500_000, 1_000_000)
TEMPLATES = [{"id": "synthetic.quantity", "pattern": "take {number}", "slots": {"number": "number"},
              "modes": {"standard": "{number}個どうぞ"}, "category": "synthetic", "priority": 1}]


def rows(count, changed=False):
    for index in range(count):
        key = f"term{index:07}"
        yield key, [{"source": key, "category": "synthetic", "modes": {"standard": f"{'word' if changed and index == count // 2 else 'text'}{index:07}"}}]


def milliseconds(start):
    return (perf_counter_ns() - start) / 1_000_000


def measure(executable, root, count, queries):
    original, target, patch, applied = (root / name for name in ("old.bin", "new.bin", "changes.acdp", "applied.bin"))
    started = perf_counter_ns()
    generate_binary(original, rows(count), "1.0.0", source_language="en", templates=TEMPLATES)
    generation = milliseconds(started)
    hit = f"term{count * 7 // 13 + 5:07}"
    process = subprocess.run([executable, str(original), "--benchmark", hit, "unknown", hit.upper(), str(queries), "take 2"],
                             check=True, capture_output=True, encoding="utf-8")
    result = json.loads(process.stdout)
    with original.open("rb") as source, gzip.open(root / "old.bin.gz", "wb", compresslevel=9) as compressed:
        shutil.copyfileobj(source, compressed, 256 * 1024)
    generate_binary(target, rows(count, changed=True), "1.0.1", source_language="en", templates=TEMPLATES)
    started = perf_counter_ns()
    generate_delta(original, target, patch)
    delta_generation = milliseconds(started)
    target_hash = digest(target)
    started = perf_counter_ns()
    apply_delta(original, patch, applied, target_hash, target.stat().st_size)
    delta_application = milliseconds(started)
    assert digest(applied) == target_hash
    return dict(binaryBytes=original.stat().st_size, gzipBytes=(root / "old.bin.gz").stat().st_size,
                generationMs=generation, updateBytes=patch.stat().st_size, deltaGenerationMs=delta_generation,
                deltaApplicationMs=delta_application, **result)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("executable", type=Path)
    parser.add_argument("--queries", type=int, default=250)
    parser.add_argument("--scales", type=int, nargs="+", default=SCALES)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    samples = []
    report = dict(dataset="synthetic-sequential", system=platform.platform(), processor=platform.processor() or os.environ.get("PROCESSOR_IDENTIFIER"),
                  queryRepetitions=args.queries, samples=samples)
    with tempfile.TemporaryDirectory(prefix="acnl-benchmark-") as temp:
        started = perf_counter_ns()
        for scale in args.scales:
            samples.append(measure(str(args.executable.resolve()), Path(temp), scale, args.queries))
            print(f"{scale:,} keys ({milliseconds(started) / 1000:.1f} s)", file=sys.stderr)
    output = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(output, encoding="utf-8", newline="\n")
    else:
        print(output, end="")


if __name__ == "__main__":
    main()
