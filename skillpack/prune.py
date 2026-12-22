"""Clean the junk out of a skills directory: ``skillpack prune``.

``doctor`` reports what is wrong with a library; ``prune`` removes the
parts that are unambiguously junk and can never be a skill:

- **orphan lockfile entries** — recorded installs whose folder is gone.
  Left in place, ``update`` would resurrect a skill the user deleted
  by hand, and ``outdated``/``verify`` report it forever.
- **empty folders** — a non-hidden folder holding no files at all
  (only empty sub-folders, or only the caches below). It loads as
  nothing and fails validation as a missing SKILL.md; it is the
  leftover of a half-finished copy. Empty sub-folders inside a skill
  folder go too; the skill folder itself never does while it holds
  real files.
- **broken symlinks** — a link whose target no longer exists.
- **caches** — ``__pycache__`` / ``.pytest_cache`` / ``.mypy_cache`` /
  ``.ruff_cache`` folders, ``.DS_Store`` / ``Thumbs.db`` files, and
  stray ``.pyc`` / ``.pyo`` bytecode, at the top level or inside skill
  folders. They are excluded from packs, hashes, and bundles already;
  prune deletes the bytes instead of just ignoring them, and reports
  how many bytes each item reclaims.

Anything with real content is never touched: a folder holding files
(valid skill or not), a stray file, a working symlink, and hidden
folders (VCS internals, tool state — including hidden folders inside
a skill, such as its ``.git``) are all left exactly as found —
deciding their fate is the user's call, via ``remove`` or by hand.
Symlinks are never followed: a link is only ever removed when it is
itself broken, and nothing behind a link is read or deleted.
``--dry-run`` reports the same list and deletes nothing.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .core import SkillpackError
from .lockfile import forget_install, read_lock

#: Folder names that are always disposable cache, wherever they sit.
CACHE_DIRS = frozenset(
    {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"})
#: File names that are always disposable OS/cache junk.
CACHE_FILES = frozenset({".DS_Store", "Thumbs.db"})
#: File suffixes that are always disposable compiled bytecode.
CACHE_SUFFIXES = frozenset({".pyc", ".pyo"})

_KINDS = ("orphan-lock", "empty-dir", "broken-symlink", "cache")


@dataclass
class PruneItem:
    """One piece of junk found (and, unless dry-run, removed)."""

    kind: str  # "orphan-lock" | "empty-dir" | "broken-symlink" | "cache"
    name: str  # skill name, or path relative to the skills directory
    detail: str
    bytes: int = 0  # bytes reclaimed (0 for lock entries and links)

    def to_dict(self) -> dict:
        return {"kind": self.kind, "name": self.name,
                "detail": self.detail, "bytes": self.bytes}


@dataclass
class PruneReport:
    """Outcome of pruning one skills directory."""

    target: Path
    dry_run: bool = False
    items: list[PruneItem] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.items)

    @property
    def total_bytes(self) -> int:
        """Bytes reclaimed (or, on a dry run, that would be)."""
        return sum(item.bytes for item in self.items)

    @property
    def summary(self) -> dict:
        """Item counts by kind, every kind present, plus the total."""
        counts = {kind: 0 for kind in _KINDS}
        for item in self.items:
            counts[item.kind] = counts.get(item.kind, 0) + 1
        return {**counts, "total": self.count}

    def to_dict(self) -> dict:
        return {
            "target": str(self.target),
            "dry_run": self.dry_run,
            "count": self.count,
            "total_bytes": self.total_bytes,
            "summary": self.summary,
            "items": [item.to_dict() for item in self.items],
        }


def _is_cache_file(path: Path) -> bool:
    return path.name in CACHE_FILES or path.suffix in CACHE_SUFFIXES


def _tree_bytes(folder: Path) -> int:
    """Bytes held by real files under *folder*; links count as 0."""
    total = 0
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames[:] = [d for d in dirnames
                       if not (Path(dirpath) / d).is_symlink()]
        for name in filenames:
            path = Path(dirpath) / name
            if not path.is_symlink():
                try:
                    total += path.stat().st_size
                except OSError:
                    pass  # vanished mid-scan; its bytes are gone anyway
    return total


def _only_junk(folder: Path) -> bool:
    """True when *folder* holds nothing but empty folders and caches.

    A symlink or a real file anywhere below makes it False — that is
    content whose fate is the user's call. Hidden folders below the
    top count as content too (tool/VCS state), except cache folders.
    """
    for child in folder.iterdir():
        if child.is_symlink():
            return False
        if child.is_dir():
            if child.name in CACHE_DIRS:
                continue
            if child.name.startswith(".") or not _only_junk(child):
                return False
        elif not _is_cache_file(child):
            return False
    return True


def _find_caches(folder: Path) -> list[Path]:
    """Cache folders/files inside *folder*, outermost first.

    Never descends into a symlink or a hidden folder (a skill's own
    ``.git`` internals are not prune's business); cache folders are
    matched by name before the hidden check, so ``.pytest_cache``
    still counts.
    """
    found: list[Path] = []
    for child in sorted(folder.iterdir(), key=lambda p: p.name):
        if child.is_symlink():
            continue
        if child.is_dir() and child.name in CACHE_DIRS:
            found.append(child)
        elif child.is_dir() and not child.name.startswith("."):
            found.extend(_find_caches(child))
        elif child.is_file() and _is_cache_file(child):
            found.append(child)
    return found


def _find_empty_subdirs(folder: Path) -> list[Path]:
    """Empty sub-folders inside *folder*, outermost first.

    A sub-folder holding only empty folders and caches qualifies;
    its caches are reported separately by :func:`_find_caches`, so
    only the folder itself is listed here. Hidden and symlinked
    folders are never entered or listed.
    """
    found: list[Path] = []
    for child in sorted(folder.iterdir(), key=lambda p: p.name):
        if child.is_symlink() or not child.is_dir():
            continue
        if child.name in CACHE_DIRS or child.name.startswith("."):
            continue
        if _only_junk(child):
            found.append(child)
        else:
            found.extend(_find_empty_subdirs(child))
    return found


def _remove(path: Path) -> None:
    """Delete *path* (file, link, or folder tree) or raise clearly."""
    try:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()
    except OSError as exc:
        raise SkillpackError(f"could not prune {path}: {exc}") from exc


def prune_library(target_dir: str | Path,
                  dry_run: bool = False) -> PruneReport:
    """Remove unambiguous junk from the skills directory at *target_dir*.

    Raises :class:`SkillpackError` when the directory does not exist —
    silently succeeding on a typo'd path would hide the real library —
    or when an item cannot be deleted. With *dry_run* the report
    lists exactly what would be removed (including the bytes each
    item would reclaim) and nothing is deleted. A folder holding
    real files — a valid skill above all — is never deleted, and
    symlinks are never followed.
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
                    _remove(child)
            continue
        if child.is_file():
            if _is_cache_file(child):
                report.items.append(PruneItem(
                    "cache", child.name, "cache file",
                    bytes=child.stat().st_size))
                if not dry_run:
                    _remove(child)
            continue
        if not child.is_dir() or child.name.startswith("."):
            if child.is_dir() and child.name in CACHE_DIRS:
                report.items.append(PruneItem(
                    "cache", child.name, "cache folder",
                    bytes=_tree_bytes(child)))
                if not dry_run:
                    _remove(child)
            continue  # other hidden folders are tool/VCS state
        if child.name in CACHE_DIRS:
            report.items.append(PruneItem(
                "cache", child.name, "cache folder",
                bytes=_tree_bytes(child)))
            if not dry_run:
                _remove(child)
            continue
        if _only_junk(child):
            # Nothing but caches/empty folders: report the caches for
            # their bytes, then the folder itself, and delete once.
            for cache in _find_caches(child):
                report.items.append(PruneItem(
                    "cache", str(cache.relative_to(root)),
                    "cache in an otherwise empty folder",
                    bytes=(_tree_bytes(cache) if cache.is_dir()
                           else cache.stat().st_size)))
            report.items.append(PruneItem(
                "empty-dir", child.name,
                "folder holding no real files — loads as nothing"))
            if not dry_run:
                _remove(child)
            continue
        for cache in _find_caches(child):
            report.items.append(PruneItem(
                "cache", str(cache.relative_to(root)),
                "cache inside a skill folder",
                bytes=(_tree_bytes(cache) if cache.is_dir()
                       else cache.stat().st_size)))
            if not dry_run:
                _remove(cache)
        for empty in _find_empty_subdirs(child):
            report.items.append(PruneItem(
                "empty-dir", str(empty.relative_to(root)),
                "empty folder inside a skill folder"))
            if not dry_run:
                _remove(empty)

    return report
