"""Clean the junk out of a skills directory: ``skillpack prune``.

``doctor`` reports what is wrong with a library; ``prune`` removes the
parts that are unambiguously junk and can never be a skill:

- **orphan lockfile entries** — recorded installs whose folder is gone.
  Left in place, ``update`` would resurrect a skill the user deleted
  by hand, and ``outdated``/``verify`` report it forever.
- **empty folders** — a non-hidden folder holding no files at all
  (only empty sub-folders). It loads as nothing and fails validation
  as a missing SKILL.md; it is the leftover of a half-finished copy.
- **broken symlinks** — a link whose target no longer exists.
- **caches** — ``__pycache__`` / ``.pytest_cache`` folders and
  ``.DS_Store`` files, at the top level or inside skill folders.
  They are excluded from packs, hashes, and bundles already; prune
  deletes the bytes instead of just ignoring them.

Anything with real content is never touched: a folder holding files
(valid skill or not), a stray file, a working symlink, and hidden
folders (VCS internals, tool state) are all left exactly as found —
deciding their fate is the user's call, via ``remove`` or by hand.
``--dry-run`` reports the same list and deletes nothing.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .core import SkillpackError
from .lockfile import forget_install, read_lock

_CACHE_DIRS = {"__pycache__", ".pytest_cache"}
_CACHE_FILES = {".DS_Store"}


@dataclass
class PruneItem:
    """One piece of junk found (and, unless dry-run, removed)."""

    kind: str  # "orphan-lock" | "empty-dir" | "broken-symlink" | "cache"
    name: str  # skill name, or path relative to the skills directory
    detail: str

    def to_dict(self) -> dict:
        return {"kind": self.kind, "name": self.name,
                "detail": self.detail}


@dataclass
class PruneReport:
    """Outcome of pruning one skills directory."""

    target: Path
    dry_run: bool = False
    items: list[PruneItem] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.items)

    def to_dict(self) -> dict:
        return {
            "target": str(self.target),
            "dry_run": self.dry_run,
            "count": self.count,
            "items": [item.to_dict() for item in self.items],
        }


def _is_empty_tree(folder: Path) -> bool:
    """True when *folder* holds no files and no symlinks, at any depth."""
    for child in folder.iterdir():
        if child.is_symlink() or child.is_file():
            return False
        if child.is_dir() and not _is_empty_tree(child):
            return False
    return True


def _find_caches(folder: Path, root: Path) -> list[Path]:
    """Cache folders/files inside *folder*, outermost first."""
    found: list[Path] = []
    for child in sorted(folder.iterdir(), key=lambda p: p.name):
        if child.is_symlink():
            continue
        if child.is_dir() and child.name in _CACHE_DIRS:
            found.append(child)
        elif child.is_dir():
            found.extend(_find_caches(child, root))
        elif child.is_file() and child.name in _CACHE_FILES:
            found.append(child)
    return found


def prune_library(target_dir: str | Path,
                  dry_run: bool = False) -> PruneReport:
    """Remove unambiguous junk from the skills directory at *target_dir*.

    Raises :class:`SkillpackError` when the directory does not exist —
    silently succeeding on a typo'd path would hide the real library.
    With *dry_run* the report lists exactly what would be removed and
    nothing is deleted.
    """
    root = Path(target_dir).expanduser()
    if not root.is_dir():
        raise SkillpackError(
            f"skills directory does not exist: {root} — install a skill "
            "first, or point prune at the right directory")
    report = PruneReport(target=root, dry_run=dry_run)

    # Orphan lockfile entries: recorded, but the folder is gone.
    for name, entry in sorted(read_lock(root).items()):
        if not (root / name).exists() and not (root / name).is_symlink():
            report.items.append(PruneItem(
                "orphan-lock", name,
                f"lockfile entry with no folder (was from {entry.source})"
                " — update would resurrect it"))
            if not dry_run:
                forget_install(root, name)

    for child in sorted(root.iterdir(), key=lambda p: p.name):
        if child.is_symlink():
            if not child.exists():
                report.items.append(PruneItem(
                    "broken-symlink", child.name,
                    "symlink whose target no longer exists"))
                if not dry_run:
                    child.unlink()
            continue
        if child.is_file():
            if child.name in _CACHE_FILES:
                report.items.append(PruneItem(
                    "cache", child.name, "cache file"))
                if not dry_run:
                    child.unlink()
            continue
        if not child.is_dir() or child.name.startswith("."):
            continue  # hidden folders are tool/VCS state, never junk
        if child.name in _CACHE_DIRS:
            report.items.append(PruneItem(
                "cache", child.name, "cache folder"))
            if not dry_run:
                shutil.rmtree(child)
            continue
        if _is_empty_tree(child):
            report.items.append(PruneItem(
                "empty-dir", child.name,
                "folder holding no files — loads as nothing"))
            if not dry_run:
                shutil.rmtree(child)
            continue
        for cache in _find_caches(child, root):
            report.items.append(PruneItem(
                "cache", str(cache.relative_to(root)),
                "cache inside a skill folder"))
            if not dry_run:
                if cache.is_dir():
                    shutil.rmtree(cache)
                else:
                    cache.unlink()

    return report
