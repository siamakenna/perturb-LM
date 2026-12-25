"""Constrain local replay CLI arguments to a private, operator-owned workspace."""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path

_COMPONENT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_ .-]{0,199}")


def private_root() -> Path:
    """The local operator controls the environment, independently of command arguments."""
    root = Path(os.environ.get("PERTURBLM_PRIVATE_ROOT", Path.home() / "perturblm-private"))
    if not root.is_absolute() or root.is_symlink():
        raise ValueError("Set a private absolute root without an alias")
    root = root.resolve(strict=True)
    info = root.stat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
        or root == Path.home().resolve()
        or root == Path(root.anchor)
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
        if not _COMPONENT.fullmatch(part) or part.endswith((" ", ".")):
            raise ValueError("Invalid private path component")
        path = path / part
        if path.is_symlink():
            raise ValueError("Links are not allowed in private paths")
    if path.resolve() != path or not path.is_relative_to(base):
        raise ValueError("Path escaped the private workspace")
    return path
