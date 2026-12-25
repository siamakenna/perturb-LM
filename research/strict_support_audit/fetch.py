"""Bounded public reconstruction of the 12 documented plates. No original local ledger assumed."""

import concurrent.futures
import gzip
import hashlib
import json
import re
import subprocess
import sys

from perturb_lm.engineering.replay_paths import private_path

P = private_path(sys.argv[1])
P.mkdir(parents=True, exist_ok=True)
rev = (
    "jump-cellpainting/2024_Chandrasekaran_NatureMethods_CPJUMP1/"
    "56845c7d4dc322652952783d91dae0ffef47829f/"
)


def get(url, n):
    return subprocess.check_output(
        [
            "curl",
            "-q",
            "--fail",
            "--silent",
            "--show-error",
            "--proto",
            "=https",
            "--retry",
            "2",
            "--max-redirs",
            "0",
            "--max-filesize",
            str(n),
            "--max-time",
            "40",
            url,
        ]
    )


def fetch(i):
    plate = f"BR{i:08d}"
    path = (
        f"profiles/2020_11_04_CPJUMP1/{plate}/{plate}_normalized_feature_select_negcon_batch.csv.gz"
    )
    dest = P / path
    if dest.resolve() != dest or dest.is_symlink():
        raise ValueError("Refusing a linked profile path")
    dest.parent.mkdir(parents=True, exist_ok=True)
    ptr = get("https://raw.githubusercontent.com/" + rev + path, 4096).decode()
    match = re.fullmatch(
        r"version https://git-lfs.github.com/spec/v1\noid sha256:([0-9a-f]{64})\nsize (\d+)\n?",
        ptr,
    )
    if not match or int(match[2]) > 2**21:
        raise ValueError(plate)
    data = (
        dest.read_bytes()
        if dest.exists()
        else get("https://media.githubusercontent.com/media/" + rev + path, int(match[2]))
    )
    if len(data) != int(match[2]) or hashlib.sha256(data).hexdigest() != match[1]:
        raise ValueError(plate)
    if not dest.exists():
        with dest.open("xb") as f:
            f.write(data)
    with gzip.open(dest) as f:
        if len(f.read(2**25)) >= 2**25:
            raise ValueError(plate)
    return [path, match[1], len(data)]


with concurrent.futures.ThreadPoolExecutor(4) as pool:
    rows = list(pool.map(fetch, range(116991, 117003)))
print(json.dumps(dict(source=rev, inputs=rows), indent=2))
