"""Library statistics: what a skills directory actually contains.

``list`` names the skills and ``doctor`` judges their health; ``stats``
measures the library itself — how many skills, how big, how much
instruction text an assistant would load, where each skill came from,
and how much of the library is versioned, authored, recorded in the
lockfile, or broken. Nothing is written and nothing is fetched.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from .core import list_skills
from .lockfile import read_lock
from .validate import SKILL_FILENAME

# Same exclusions as pack/export: caches and VCS state are not part of
# a skill and must not inflate its size.
_IGNORED_DIRS = {"__pycache__", ".git", ".pytest_cache"}
_IGNORED_FILES = {".DS_Store"}


def _source_kind(source: str | None) -> str:
    """Classify a recorded install source for the breakdown."""
    if not source:
        return "unrecorded"
    if source.startswith("github:"):
        return "github"
    if source.endswith(".skillpack.zip"):
        return "archive"
    return "local"


def _measure(folder: Path) -> tuple[int, int]:
    """(file count, total bytes) under *folder*, caches excluded.

    Symlinked directories are not followed, so a link loop cannot hang
    the walk; a symlinked file counts at its own link size.
    """
    files = 0
    total = 0
    for dirpath, dirnames, filenames in os.walk(folder, followlinks=False):
        dirnames[:] = [d for d in dirnames if d not in _IGNORED_DIRS]
        for name in filenames:
            if name in _IGNORED_FILES or name.endswith(".pyc"):
                continue
            files += 1
            try:
                total += (Path(dirpath) / name).lstat().st_size
            except OSError:
                pass  # vanished mid-walk; count the file, not its size
    return files, total


def _skill_md_measure(folder: Path) -> tuple[int, int]:
    """(lines, words) of SKILL.md — the instruction text itself."""
    try:
        text = (folder / SKILL_FILENAME).read_text(
            encoding="utf-8", errors="replace")
    except OSError:
        return 0, 0
    return len(text.splitlines()), len(text.split())


@dataclass
class SkillStats:
    """Measurements for one skill folder."""

    name: str
    path: Path
    ok: bool
    version: str | None
    author: str | None
    source: str | None
    files: int
    bytes: int
    skill_md_lines: int
    skill_md_words: int
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def source_kind(self) -> str:
        return _source_kind(self.source)

    @property
    def supporting_files(self) -> int:
        """Files besides SKILL.md (templates, examples, scripts...)."""
        return max(0, self.files - 1)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "path": str(self.path),
            "ok": self.ok,
            "version": self.version,
            "author": self.author,
            "source": self.source,
            "source_kind": self.source_kind,
            "files": self.files,
            "supporting_files": self.supporting_files,
            "bytes": self.bytes,
            "skill_md_lines": self.skill_md_lines,
            "skill_md_words": self.skill_md_words,
            "errors": self.errors,
            "warnings": self.warnings,
        }


@dataclass
class LibraryStats:
    """Measurements for a whole skills directory."""

    directory: Path
    skills: list[SkillStats]
    orphan_lock_entries: list[str] = field(default_factory=list)

    @property
    def summary(self) -> dict:
        kinds: dict[str, int] = {}
        for skill in self.skills:
            kinds[skill.source_kind] = kinds.get(skill.source_kind, 0) + 1
        return {
            "skills": len(self.skills),
            "valid": sum(1 for s in self.skills if s.ok),
            "invalid": sum(1 for s in self.skills if not s.ok),
            "with_version": sum(1 for s in self.skills if s.version),
            "with_author": sum(1 for s in self.skills if s.author),
            "recorded": sum(1 for s in self.skills if s.source),
            "unrecorded": sum(1 for s in self.skills if not s.source),
            "orphan_lock_entries": len(self.orphan_lock_entries),
            "files": sum(s.files for s in self.skills),
            "bytes": sum(s.bytes for s in self.skills),
            "skill_md_words": sum(s.skill_md_words for s in self.skills),
            "sources": kinds,
        }

    @property
    def largest(self) -> SkillStats | None:
        """The biggest skill by total bytes, or None when empty."""
        return max(self.skills, key=lambda s: s.bytes, default=None)

    @property
    def longest(self) -> SkillStats | None:
        """The skill with the most SKILL.md words, or None when empty."""
        return max(self.skills, key=lambda s: s.skill_md_words, default=None)

    def to_dict(self) -> dict:
        return {
            "directory": str(self.directory),
            "summary": self.summary,
            "orphan_lock_entries": self.orphan_lock_entries,
            "skills": [s.to_dict() for s in self.skills],
        }


_SORTS = {
    "name": lambda s: s.name,
    "size": lambda s: (-s.bytes, s.name),
    "words": lambda s: (-s.skill_md_words, s.name),
}


def library_stats(directory: str | Path, sort: str = "name") -> LibraryStats:
    """Measure every skill folder in *directory*.

    Invalid folders are measured too (with their errors attached) —
    a broken skill still takes space and still needs fixing. Lockfile
    entries whose folder is gone are reported as orphans. *sort* is
    ``name``, ``size`` (largest first), or ``words`` (longest SKILL.md
    first). Raises :class:`~skillpack.core.SkillpackError` when
    *directory* is not a directory.
    """
    if sort not in _SORTS:
        raise ValueError(
            f"unknown sort {sort!r} — expected one of {sorted(_SORTS)}")
    root = Path(directory).expanduser()
    lock = read_lock(root)
    skills = []
    for info in list_skills(root):
        files, total = _measure(info.path)
        lines, words = _skill_md_measure(info.path)
        entry = lock.get(info.name)
        skills.append(SkillStats(
            name=info.name,
            path=info.path,
            ok=info.result.ok,
            version=info.result.version,
            author=info.result.author,
            source=entry.source if entry else None,
            files=files,
            bytes=total,
            skill_md_lines=lines,
            skill_md_words=words,
            errors=list(info.result.errors),
            warnings=list(info.result.warnings),
        ))
    skills.sort(key=_SORTS[sort])
    present = {s.name for s in skills}
    orphans = sorted(name for name in lock if name not in present)
    return LibraryStats(directory=root, skills=skills,
                        orphan_lock_entries=orphans)
