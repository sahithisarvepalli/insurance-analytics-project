"""Keep file paths that come from the command line inside the project folder."""

from __future__ import annotations

import os


def safe_path(path: str, base: str | None = None) -> str:
    """Return *path* as an absolute path, refusing anything outside *base*.

    *base* defaults to the current working directory (the repo checkout in CI).
    This stops a command-line argument such as ``../../etc`` from making a
    script read or write files outside the project. Works for files and folders.
    """
    root = os.path.realpath(base or os.getcwd())
    full = os.path.realpath(os.path.join(root, path))
    if full != root and not full.startswith(root + os.sep):
        raise ValueError(f"Path must stay inside {root}: {path}")
    return full
