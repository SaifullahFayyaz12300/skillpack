"""Find duplicate file contents: ``skillpack dupfiles [PATH]``.

``duplicates`` judges whole skills against each other (near-duplicate
instructions); ``dupfiles`` is the file-level counterpart: every
regular file under one skill folder or a whole library directory is
grouped by identical content, so a template, image, or data file
copied into several skills shows up as one group with the bytes the
extra copies waste::

    skills (library): 42 file(s) scanned, 3 duplicate group(s), \
5 redundant cop(ies), 1234 wasted byte(s)
      512 byte(s) each, 3 copies, 1024 wasted byte(s), sha256:9f2c…
        alpha/template.md
        beta/template.md
        gamma/template.md

Files are grouped by size first and only same-size files are hashed
(SHA-256, streamed), so unique-size files are never read. Empty
files are identical to each other and form a group with zero wasted
bytes. Hard links to one inode are listed as copies but waste
nothing: wasted bytes count distinct inodes, not paths.

``PATH`` is one skill folder (it contains ``SKILL.md``) or a library
directory whose immediate, non-hidden subfolders containing
``SKILL.md`` are its skills, as with ``links``/``outline``; it
defaults to the current directory. Symlinks are never followed — a
symlinked ``PATH`` is refused and symlinked files/folders inside are
skipped and counted — and caches (``__pycache__``, ``.git``,
``.pytest_cache``, ``.mypy_cache``, ``.ruff_cache``, ``.DS_Store``,
``Thumbs.db``, ``.pyc``/``.pyo``) are excluded, as is anything that
is not a regular file. A file that cannot be read, or whose size
changes while it is hashed, is reported as an error on that file and
never stops the rest; a missing path, a plain file, or a directory
that is neither a skill nor a library is an error for the whole
command. Read-only: nothing is written or deleted — deciding which
copy to keep is the author's call.
"""

from __future__ import annotations

import hashlib
import os
import stat
from dataclasses import dataclass, field
from pathlib import Path

from .core import SkillpackError
from .prune import CACHE_DIRS, CACHE_FILES, CACHE_SUFFIXES
from .validate import SKILL_FILENAME

_IGNORED_DIRS = CACHE_DIRS | {".git"}
_CHUNK_BYTES = 64 * 1024


@dataclass
class DuplicateFileGroup:
    """Files with byte-identical content, and what the copies waste."""

    sha256: str
    size: int  # bytes per copy
    paths: list[str] = field(default_factory=list)  # root-relative POSIX
    distinct_inodes: int = 0  # < len(paths) when hard links share one

    @property
    def copies(self) -> int:
        return len(self.paths)

    @property
    def redundant_copies(self) -> int:
        """Copies beyond the first, by path."""
        return max(0, self.copies - 1)

    @property
    def wasted_bytes(self) -> int:
        """Bytes held by extra copies; hard links waste nothing."""
        return self.size * max(0, self.distinct_inodes - 1)

    def to_dict(self) -> dict:
        return {
            "sha256": self.sha256,
            "size": self.size,
            "copies": self.copies,
            "redundant_copies": self.redundant_copies,
            "distinct_inodes": self.distinct_inodes,
            "wasted_bytes": self.wasted_bytes,
            "paths": list(self.paths),
        }


@dataclass
class DupFilesReport:
    """Duplicate-content groups in one skill or a whole library."""

    path: str
    kind: str  # "skill" | "library"
    groups: list[DuplicateFileGroup] = field(default_factory=list)
    files_scanned: int = 0
    bytes_scanned: int = 0
    files_hashed: int = 0
    skipped_symlinks: int = 0
    errors: list[dict] = field(default_factory=list)

    @property
    def any_duplicates(self) -> bool:
        return bool(self.groups)

    @property
    def summary(self) -> dict:
        return {
            "files_scanned": self.files_scanned,
            "bytes_scanned": self.bytes_scanned,
            "files_hashed": self.files_hashed,
            "groups": len(self.groups),
            "duplicate_files": sum(g.copies for g in self.groups),
            "redundant_copies": sum(
                g.redundant_copies for g in self.groups),
            "wasted_bytes": sum(g.wasted_bytes for g in self.groups),
            "skipped_symlinks": self.skipped_symlinks,
            "errors": len(self.errors),
        }

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "kind": self.kind,
            "summary": self.summary,
            "groups": [group.to_dict() for group in self.groups],
            "errors": list(self.errors),
        }


@dataclass
class _Candidate:
    path: Path
    label: str  # root-relative POSIX path
    size: int
    inode: tuple[int, int]  # (st_dev, st_ino)


def _scan(root: Path) -> tuple[list[_Candidate], int, list[dict]]:
    """Every regular file under *root*, caches/symlinks excluded.

    Returns (candidates, skipped_symlink_count, errors). Directory
    read failures land in errors rather than stopping the scan.
    """
    candidates: list[_Candidate] = []
    skipped_symlinks = 0
    errors: list[dict] = []

    def walk(folder: Path) -> None:
        nonlocal skipped_symlinks
        try:
            entries = sorted(os.scandir(folder),
                             key=lambda e: (e.name.casefold(), e.name))
        except OSError as exc:
            label = folder.relative_to(root).as_posix() or "."
            errors.append({"path": label,
                           "error": f"could not read: {exc}"})
            return
        for entry in entries:
            label = Path(entry.path).relative_to(root).as_posix()
            try:
                if entry.is_symlink():
                    skipped_symlinks += 1
                    continue
                info = entry.stat(follow_symlinks=False)
            except OSError as exc:
                errors.append({"path": label,
                               "error": f"could not stat: {exc}"})
                continue
            if stat.S_ISDIR(info.st_mode):
                if entry.name not in _IGNORED_DIRS:
                    walk(Path(entry.path))
            elif stat.S_ISREG(info.st_mode):
                if entry.name in CACHE_FILES or Path(
                        entry.name).suffix in CACHE_SUFFIXES:
                    continue
                candidates.append(_Candidate(
                    path=Path(entry.path), label=label,
                    size=info.st_size,
                    inode=(info.st_dev, info.st_ino)))
            # Anything else (fifo, socket, device) is not a file a
            # skill can ship; never open it.

    walk(root)
    candidates.sort(key=lambda c: c.label)
    return candidates, skipped_symlinks, errors


def _hash_file(candidate: _Candidate) -> str:
    """SHA-256 of one file, streamed; size must not change mid-read."""
    digest = hashlib.sha256()
    read = 0
    with open(candidate.path, "rb") as handle:
        while True:
            chunk = handle.read(_CHUNK_BYTES)
            if not chunk:
                break
            digest.update(chunk)
            read += len(chunk)
    if read != candidate.size:
        raise OSError(
            f"size changed while reading "
            f"({candidate.size} -> {read} byte(s))")
    return digest.hexdigest()


def find_duplicate_files(path: str | Path = ".") -> DupFilesReport:
    """Group identical file contents under the skill/library at *path*.

    Per-file read problems are reported in the report's ``errors``
    and never stop the rest. A missing path, a symlinked path, a
    plain file, a directory that is neither a skill nor a library
    with skill folders, or a folder with no regular files to scan
    (only symlinks/caches, say) raises :class:`SkillpackError`.
    Nothing is written.
    """
    root = Path(path).expanduser()
    if root.is_symlink():
        raise SkillpackError(
            f"refusing to follow a symlink: {path}")
    if root.is_file():
        raise SkillpackError(
            f"not a skill or library directory: {path} — pass a "
            "skill folder or a library directory of skill folders")
    if not root.is_dir():
        raise SkillpackError(f"no such file or directory: {path}")
    if (root / SKILL_FILENAME).is_file():
        kind = "skill"
    elif any(not child.name.startswith(".") and not child.is_symlink()
             and child.is_dir()
             and (child / SKILL_FILENAME).is_file()
             for child in root.iterdir()):
        kind = "library"
    else:
        raise SkillpackError(
            f"no {SKILL_FILENAME} in {path} and no skill folders "
            "inside it — pass a skill folder or a library directory")

    candidates, skipped_symlinks, errors = _scan(root)
    if not candidates:
        raise SkillpackError(
            f"no files to scan in {path} "
            "(symlinks are not followed, caches are excluded)")

    by_size: dict[int, list[_Candidate]] = {}
    for candidate in candidates:
        by_size.setdefault(candidate.size, []).append(candidate)

    grouped: dict[tuple[int, str], list[_Candidate]] = {}
    files_hashed = 0
    for size in sorted(by_size):
        same_size = by_size[size]
        if len(same_size) < 2:
            continue  # unique size: cannot have an identical twin
        for candidate in same_size:
            files_hashed += 1
            try:
                digest = _hash_file(candidate)
            except OSError as exc:
                errors.append({"path": candidate.label,
                               "error": f"could not read: {exc}"})
                continue
            grouped.setdefault((size, digest), []).append(candidate)

    groups = [
        DuplicateFileGroup(
            sha256=digest, size=size,
            paths=sorted(c.label for c in members),
            distinct_inodes=len({c.inode for c in members}))
        for (size, digest), members in grouped.items()
        if len(members) > 1
    ]
    groups.sort(key=lambda g: (-g.wasted_bytes, -g.size,
                               g.paths[0] if g.paths else ""))
    errors.sort(key=lambda e: e["path"])
    return DupFilesReport(
        path=str(path), kind=kind, groups=groups,
        files_scanned=len(candidates),
        bytes_scanned=sum(c.size for c in candidates),
        files_hashed=files_hashed,
        skipped_symlinks=skipped_symlinks,
        errors=errors)


def render_dupfiles(report: DupFilesReport) -> str:
    """The report as text: one block per duplicate group."""
    summary = report.summary
    lines = [f"{report.path} ({report.kind}): "
             f"{summary['files_scanned']} file(s) scanned, "
             f"{summary['groups']} duplicate group(s), "
             f"{summary['redundant_copies']} redundant cop(ies), "
             f"{summary['wasted_bytes']} wasted byte(s)"]
    if not report.groups:
        lines.append("  (no duplicate file contents)")
    for group in report.groups:
        hardlinked = (", hard-linked" if group.distinct_inodes
                      < group.copies else "")
        lines.append(
            f"  {group.size} byte(s) each, {group.copies} copies, "
            f"{group.wasted_bytes} wasted byte(s){hardlinked}, "
            f"sha256:{group.sha256[:12]}")
        lines.extend(f"    {label}" for label in group.paths)
    if summary["skipped_symlinks"]:
        lines.append(
            f"{summary['skipped_symlinks']} symlink(s) skipped "
            "(never followed)")
    for error in report.errors:
        lines.append(f"{error['path']} — error: {error['error']}")
    return "\n".join(lines) + "\n"
