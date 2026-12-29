"""Bound local index and embedding paths to explicit operator-controlled roots."""

from __future__ import annotations

import os
import re
import stat
import tempfile
from pathlib import Path

_COMPONENT = re.compile(r"[\w .@()+,=-]{1,255}")


def _is_link(path: Path) -> bool:
    """Reject symlinks and Windows reparse points, including junctions."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0)
        & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    )


def artifact_path(value: str | Path) -> Path:
    """Accept local project files, the private workspace and owned temporary subtrees.

    The calling process controls the working directory. Files outside these roots
    can be indexed by running the CLI from their parent directory. Keep the tree
    stable during use. This is a local tool, not a multi-user file service.
    """
    candidate = Path(value).absolute()
    if ".." in candidate.parts:
        raise ValueError("Parent traversal is not allowed in artifact paths")
    work = Path.cwd()
    private = Path.home() / "perturblm-private"
    # macOS exposes the system temp directory with two spellings (/var and
    # /private/var). Canonicalize that trusted prefix only, never a user link.
    temporary_alias = Path(tempfile.gettempdir())
    temporary = temporary_alias.resolve()
    if candidate.is_relative_to(temporary_alias):
        candidate = temporary / candidate.relative_to(temporary_alias)
    for base in (work, private, temporary):
        if base == Path(base.anchor) or _is_link(base) or not candidate.is_relative_to(base):
            continue
        parts = candidate.relative_to(base).parts
        if not parts or (base == temporary and len(parts) < 2):
            continue
        path = base
        for i, part in enumerate(parts):
            match = _COMPONENT.fullmatch(part)
            if not match or part.endswith((" ", ".")) or part.casefold() == ".git":
                raise ValueError("Invalid artifact path component")
            path = path / match.group(0)
            if _is_link(path):
                raise ValueError("Links are not allowed in artifact paths")
            if base == temporary and i == 0:
                if os.name == "nt":
                    raise ValueError(
                        "Windows temporary ownership cannot be verified by POSIX mode bits; "
                        "use a path under the working directory or the private workspace"
                    )
                info = path.stat()
                if (
                    not stat.S_ISDIR(info.st_mode)
                    or (hasattr(os, "getuid") and info.st_uid != os.getuid())
                    or info.st_mode & 0o022
                ):
                    raise ValueError("Use an owned, non-shared temporary directory")
        if path.resolve() != path or not path.is_relative_to(base):
            raise ValueError("Artifact escaped the selected directory")
        return path
    raise ValueError("Use a path under the working directory or the private workspace")


def artifact_file(directory: Path, name: str) -> Path:
    """Reject linked or special files before writing or reading an index component."""
    path = directory / name
    if _is_link(path):
        raise ValueError("An index component may not be a link")
    if path.exists():
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("An index component must be a regular, unlinked file")
    return path
