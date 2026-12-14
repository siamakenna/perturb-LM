"""Data and model versioning by content hash, plus an environment fingerprint.

A manifest lists every file with its SHA-256 and size and an aggregate hash over
the sorted entries. The same function versions the CPJUMP1 input files and a
model snapshot directory. ``verify_manifest`` re-hashes and reports any change.
``environment_fingerprint`` records the Python version, key package versions,
the dependency lockfile hash, the git commit, and the compiled C++ library hash,
so any result can be traced to the exact code, data, models, and environment.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any

MANIFEST_VERSION = "perturb_lm_manifest_v1"
TRACKED_PACKAGES = (
    "numpy", "pandas", "scikit-learn", "torch", "transformers", "perturb-lm", "mlflow",
)  # fmt: skip
REPO_ROOT = Path(__file__).resolve().parents[3]
LOCK_DIR = REPO_ROOT / "requirements" / "lock"


def sha256_file(path: Path | str, chunk: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while block := handle.read(chunk):
            digest.update(block)
    return digest.hexdigest()


def file_manifest(paths: list[Path | str], *, root: Path | str | None = None, kind: str = "data"):
    """Manifest for an explicit list of files (paths stored relative to ``root``)."""

    base = Path(root) if root else None
    entries = []
    for path in sorted(Path(p) for p in paths):
        relative = str(path.relative_to(base)) if base and path.is_relative_to(base) else path.name
        entries.append(
            {"path": relative, "sha256": sha256_file(path), "bytes": path.stat().st_size}
        )
    return _finish(entries, kind=kind, root=str(base) if base else None)


def directory_manifest(directory: Path | str, *, kind: str = "model") -> dict[str, Any]:
    """Manifest of every regular file under ``directory`` (e.g. a model snapshot)."""

    directory = Path(directory)
    files = sorted(p for p in directory.rglob("*") if p.is_file() and not p.is_symlink())
    return file_manifest(files, root=directory, kind=kind)


def verify_manifest(manifest: dict[str, Any], root: Path | str) -> list[str]:
    """Return a list of problems (missing or changed files); empty means verified."""

    problems = []
    base = Path(root)
    for entry in manifest["entries"]:
        path = base / entry["path"]
        if not path.exists():
            problems.append(f"missing: {entry['path']}")
        elif sha256_file(path) != entry["sha256"]:
            problems.append(f"changed: {entry['path']}")
    return problems


def write_manifest(manifest: dict[str, Any], path: Path | str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")


def environment_fingerprint() -> dict[str, Any]:
    """Python, platform, package versions, lockfile hashes, git commit, native library hash."""

    packages = {}
    for name in TRACKED_PACKAGES:
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None
    locks = (
        {p.name: sha256_file(p) for p in sorted(LOCK_DIR.glob("*.txt"))}
        if LOCK_DIR.exists()
        else {}
    )
    native = REPO_ROOT / "src" / "perturb_lm" / "fastpath" / "_native"
    libraries = (
        {p.name: sha256_file(p) for p in sorted(native.glob("*perturb_fast*"))}
        if native.exists()
        else {}
    )
    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "packages": packages,
        "lockfiles": locks,
        "native_libraries": libraries,
        "git_commit": _git("rev-parse", "HEAD"),
        "git_dirty": bool(_git("status", "--porcelain")),
    }


def _finish(entries: list[dict[str, Any]], *, kind: str, root: str | None) -> dict[str, Any]:
    aggregate = hashlib.sha256(
        "\n".join(f"{e['path']}\t{e['sha256']}\t{e['bytes']}" for e in entries).encode()
    ).hexdigest()
    return {
        "version": MANIFEST_VERSION,
        "kind": kind,
        "root": root,
        "file_count": len(entries),
        "total_bytes": int(sum(e["bytes"] for e in entries)),
        "aggregate_sha256": aggregate,
        "entries": entries,
    }


def _git(*args: str) -> str | None:
    try:
        out = subprocess.run(
            ["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, timeout=10, check=True
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip()
