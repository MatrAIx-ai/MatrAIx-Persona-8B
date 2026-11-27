"""Guards for client-supplied names and paths that end up joined onto the repo."""

from __future__ import annotations

import ntpath
import posixpath
from typing import Optional

__all__ = ["is_safe_segment", "is_safe_relative_path", "check_task_path"]


def is_safe_segment(value: str) -> bool:
    """A single path component: non-empty, no separators, not ``.`` / ``..``."""
    if not value or value in {".", ".."}:
        return False
    return not any(ch in value for ch in ("/", "\\", "\x00"))


def is_safe_relative_path(value: str) -> bool:
    """A repo-relative path that is not absolute/drive-qualified and has no ``..`` segments."""
    if "\x00" in value:
        return False
    if (
        value.startswith(("/", "\\"))
        or posixpath.isabs(value)
        or ntpath.isabs(value)
        or bool(ntpath.splitdrive(value)[0])
    ):
        return False
    parts = value.replace("\\", "/").split("/")
    return ".." not in parts


def check_task_path(value: Optional[str]) -> Optional[str]:
    if value is not None and not is_safe_relative_path(value):
        raise ValueError("taskPath must stay inside the repository")
    return value
