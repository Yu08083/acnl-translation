import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from model import ROOT


SCALES = "1000,10000,50000,100000,300000,500000,1000000"


def build_native(output):
    compiler = os.environ.get("CXX") or shutil.which("g++") or shutil.which("clang++")
    if not compiler:
        raise SystemExit("A C++17 compiler is required")
    source = ROOT / "clients/cpp/src"
    files = [str(file) for file in sorted(source.glob("*.cpp"))]
    command = [compiler, "-O2", "-std=c++17", "-I", str(ROOT / "clients/cpp/include"), *files, "-o", str(output)]
    if sys.platform == "win32":
        command.append("-lpsapi")
    subprocess.run(command, check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", default=SCALES)
    parser.add_argument("--queries", type=int, default=250)
    parser.add_argument("--output", type=Path, default=ROOT / "benchmarks/native-synthetic.json")
    parser.add_argument("--executable", type=Path)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        executable = args.executable or Path(directory) / ("acnl-dict.exe" if sys.platform == "win32" else "acnl-dict")
        if not args.executable:
            build_native(executable)
        subprocess.run([sys.executable, str(ROOT / "benchmarks/native.py"), str(executable.resolve()),
                        "--queries", str(args.queries), "--scales", *args.sizes.split(","), "--output", str(args.output.resolve())], check=True)


if __name__ == "__main__":
    main()
