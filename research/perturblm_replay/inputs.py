"""Verify a private data root, or explicitly fetch missing inputs over HTTPS."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import subprocess
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from perturb_lm.engineering.replay_paths import private_path

HERE = Path(__file__).resolve().parent
MANIFESTS = HERE / "manifests"
PINS = {
    "cp.json": "488702f582bb2c356c78a6519ad3b7d9319ed3c53b1b145d044841de49e47494",
    "rx.tsv": "bd70303b800db39a4e3e8d74abd1d437d36174e36d43aaabc07b59dc52a1bbc8",
}
UNIPROT = "https://rest.uniprot.org/uniprotkb/stream?format=tsv&query=proteome%3AUP000005640%20AND%20reviewed%3Atrue&fields=accession,gene_primary,gene_synonym,protein_name,cc_function"
HGNC = "https://storage.googleapis.com/public-download-files/hgnc/tsv/tsv/hgnc_complete_set.txt?generation=1797603829964486"


@dataclass(frozen=True)
class Asset:
    path: str
    url: str
    size: int
    sha: str


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def assets(parts: set[str]) -> Iterator[Asset]:
    for f, sha in PINS.items():
        if digest(MANIFESTS / f) != sha:
            raise ValueError(f"Unexpected manifest: {f}")
    if "cp" in parts:
        cp = json.loads((MANIFESTS / "cp.json").read_text())
        for path, sha, size in cp["inputs"]:
            yield Asset(
                "cp/" + path,
                "https://media.githubusercontent.com/media/" + cp["source"] + path,
                size,
                sha,
            )
    if "rx" in parts:
        with (MANIFESTS / "rx.tsv").open() as f:
            for row in csv.DictReader(f, delimiter="\t"):
                yield Asset("rx/" + row["path"], row["url"], int(row["bytes"]), row["sha256"])
    if "uniprot" in parts:
        yield Asset(
            "human.tsv",
            UNIPROT,
            15069929,
            "4857dda889a5ad2d5d2cf39ada13e14e02413e0b0cd5f1713e59537a32438aed",
        )
    if "hgnc" in parts:
        yield Asset(
            "hgnc_complete_set.txt",
            HGNC,
            17077322,
            "fc4222387a3a348f28f535ceb61155ac4924812ce980af51b7a36c9db09a2165",
        )


def verify(path: Path, a: Asset) -> None:
    if (
        path.is_symlink()
        or not path.is_file()
        or path.stat().st_size != a.size
        or digest(path) != a.sha
    ):
        raise ValueError(
            f"{a.path} is absent or differs from the frozen snapshot. "
            "Keep the expected digest and obtain the exact version from its provider."
        )


def download_rx(a: Asset, dest: Path) -> None:
    """Use system curl for the provider's HTTPS redirects. Never print signed URLs."""
    dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        leaf = Path(tmp) / "partial"
        command = [
            "curl",
            "-q",
            "--proto",
            "=https",
            "--proto-redir",
            "=https",
            "-fsSL",
            "--connect-timeout",
            "30",
            "--max-time",
            "1800",
            "--max-filesize",
            str(a.size),
            "--output",
            str(leaf),
            a.url,
        ]
        process = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if process.returncode:
            raise RuntimeError(
                f"{a.path} download failed (curl exit {process.returncode}). "
                "Use a provider-approved client and verify the file offline."
            )
        verify(leaf, a)
        os.link(leaf, dest)


def download(a: Asset, dest: Path) -> None:
    """Write verified bytes atomically. Never clobber an existing file."""
    if a.path.startswith("rx/"):
        download_rx(a, dest)
        return

    import requests
    from requests.adapters import BaseAdapter

    class RejectHTTP(BaseAdapter):
        def send(self, *args, **kwargs):
            raise ValueError("Refusing a non-HTTPS redirect")

        def close(self):
            pass

    dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with requests.Session() as s, tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        s.mount("http://", RejectHTTP())
        s.trust_env = False
        leaf = Path(tmp) / "partial"
        try:
            with s.get(a.url, timeout=(20, 120), stream=True) as r, leaf.open("xb") as target:
                r.raise_for_status()
                for block in r.iter_content(1024 * 1024):
                    if target.tell() + len(block) > a.size:
                        raise ValueError(f"Exceeds expected size: {a.path}")
                    target.write(block)
        except requests.RequestException as exc:
            # Keep signed redirect URLs and other request context out of messages.
            raise RuntimeError(
                f"{a.path} download failed ({type(exc).__name__}). "
                "See the input guide for manual placement."
            ) from None
        verify(leaf, a)
        os.link(leaf, dest)


def stage(
    root: Path,
    parts: set[str],
    fetch: bool = False,
    rx_authorized: bool = False,
    *,
    use_curl: bool = False,
) -> list[Asset]:
    root = root.resolve()
    if root.is_relative_to(HERE.parents[1]):
        raise ValueError("Choose a private data root outside the repository")
    if fetch and "rx" in parts and not rx_authorized:
        raise ValueError(
            "Review the RxRx3-core agreement first. Supply --rx-authorized "
            "only if download and use on this system are authorized."
        )
    items = list(assets(parts))
    for a in items:
        dest = root / a.path
        if dest.resolve() != dest or not dest.is_relative_to(root):
            raise ValueError(f"Unexpected path or link: {a.path}")
        if fetch and not dest.exists():
            if use_curl:
                download_rx(a, dest)
            else:
                download(a, dest)
        verify(dest, a)
        print(f"Verified {a.path} ({a.size} bytes)", flush=True)
    return items


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", required=True)
    parser.add_argument(
        "--parts", nargs="+", choices=["cp", "rx", "uniprot", "hgnc"], required=True
    )
    parser.add_argument(
        "--fetch", action="store_true", help="Download missing files. Default is offline."
    )
    parser.add_argument(
        "--rx-authorized",
        action="store_true",
        help="Confirm authorization to acquire the licensed data here.",
    )
    parser.add_argument(
        "--curl", action="store_true", help="Use system curl for all HTTPS downloads."
    )
    args = parser.parse_args()
    try:
        local_data_root = private_path(args.data_root)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    os.umask(0o077)
    items = stage(
        local_data_root, set(args.parts), args.fetch, args.rx_authorized, use_curl=args.curl
    )
    print(f"{len(items)} verified files, {sum(a.size for a in items)} bytes")


if __name__ == "__main__":
    main()
