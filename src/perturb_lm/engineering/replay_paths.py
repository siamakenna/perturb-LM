"""Constrain local replay CLI arguments to a private, operator-owned workspace."""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path

_COMPONENT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_ .-]{0,199}")


def private_root() -> Path:
    """Choose one of two trusted locations, never a path supplied by the environment."""
    mode = os.environ.get("PERTURBLM_WORKSPACE", "home")
    if mode == "home":
        root = Path.home() / "perturblm-private"
    elif mode == "cwd":
        root = Path.cwd()
    else:
        raise ValueError("PERTURBLM_WORKSPACE must be home or cwd")
    if root.is_symlink():
        raise ValueError("A private root cannot be a link")
    root = root.resolve(strict=True)
    info = root.stat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
        or root == Path.home().resolve()
        or root == Path(root.anchor)
        or root.is_relative_to(Path(__file__).resolve().parents[3])
    ):
        raise ValueError("Use a dedicated owner-only directory with mode 0700")
    return root


def private_path(value: str) -> Path:
    """Validate the relative components before looking up any operator-specified child."""
    base = private_root()
    prefix = str(base) + os.sep
    if not isinstance(value, str) or not value.startswith(prefix):
        raise ValueError("Expected an absolute descendant of the private workspace")
    parts = value[len(prefix) :].split(os.sep)
    if not 1 <= len(parts) <= 12:
        raise ValueError("Invalid private path depth")
    path = base
    for part in parts:
        valid = _COMPONENT.fullmatch(part)
        if valid is None or part.endswith((" ", ".")):
            raise ValueError("Invalid private path component")
        path = path / valid.group(0)
        if path.is_symlink():
            raise ValueError("Links are not allowed in private paths")
    if path.resolve() != path or not path.is_relative_to(base):
        raise ValueError("Path escaped the private workspace")
    return path
