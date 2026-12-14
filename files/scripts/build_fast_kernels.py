#!/usr/bin/env python3
"""Compile the optional C++ kernels into src/perturb_lm/fastpath/_native/.

Needs only a C++17 compiler (g++ or clang++). The compiled library is a local
build artifact and is ignored by git; without it everything runs on NumPy.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "cpp" / "perturb_fast.cpp"
sys.path.insert(0, str(ROOT / "src"))


def main() -> None:
    from perturb_lm.fastpath.native import DEFAULT_LIBRARY_PATH

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", default=os.environ.get("CXX") or shutil.which("g++") or "c++")
    parser.add_argument("--out", type=Path, default=DEFAULT_LIBRARY_PATH)
    parser.add_argument(
        "--native-arch",
        action="store_true",
        help="Add -march=native (faster, but the library only runs on this CPU type).",
    )
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    command = [
        args.compiler, "-O3", "-std=c++17", "-fPIC", "-shared", "-pthread",
        "-Wall", "-Wextra", str(SOURCE), "-o", str(args.out),
    ]  # fmt: skip
    if args.native_arch:
        command.insert(1, "-march=native")
    print(" ".join(command))
    subprocess.run(command, check=True)
    print(f"Built {args.out}")


if __name__ == "__main__":
    main()
