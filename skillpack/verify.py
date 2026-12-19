"""Verify installed skills against their recorded install hashes.

Every install records a SHA-256 for each installed file in the
lockfile (see :mod:`skillpack.lockfile`). ``verify`` recomputes those
hashes so drift is visible before it bites: a hand-edited SKILL.md, a
supporting file deleted by accident, an extra file dropped into the
folder, or a whole skill folder gone while its lock entry remains.

Statuses, per skill:

- ``ok`` — every recorded file is present and unchanged, nothing extra.
- ``modified`` — files changed, were added, or were removed since
  install (each listed separately).
- ``missing`` — recorded in the lockfile, folder gone.
- ``no-baseline`` — recorded before hashes existed (or recorded
  without the folder present), so there is nothing to compare
  against; reinstall or update to record a baseline.
- ``unrecorded`` — folder present, no lockfile entry; nothing to
  verify against.

Read-only: verify never writes, repairs, or re-records anything.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .core import SkillpackError
from .lockfile import hash_skill_files, read_lock


@dataclass
class VerifyEntry:
    """Verification verdict for one skill."""

    name: str
    status: str  # ok | modified | missing | no-baseline | unrecorded
    source: str | None = None
    changed: list[str] = field(default_factory=list)
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    detail: str = ""

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "status": self.status,
            "source": self.source,
            "changed": self.changed,
            "added": self.added,
            "removed": self.removed,
            "detail": self.detail,
        }


@dataclass
class VerifyReport:
    """Verification verdicts for a whole skills directory."""

    directory: str
    entries: list[VerifyEntry] = field(default_factory=list)

    @property
    def any_modified(self) -> bool:
        return any(e.status == "modified" for e in self.entries)

    @property
    def any_missing(self) -> bool:
        return any(e.status == "missing" for e in self.entries)

    @property
    def summary(self) -> dict:
        counts = {"total": len(self.entries), "ok": 0, "modified": 0,
                  "missing": 0, "no-baseline": 0, "unrecorded": 0}
        for entry in self.entries:
            counts[entry.status] += 1
        return counts

    def to_dict(self) -> dict:
        return {
            "directory": self.directory,
            "entries": [e.to_dict() for e in self.entries],
            "summary": self.summary,
        }


def verify_library(
    target_dir: str | Path,
    names: list[str] | None = None,
) -> VerifyReport:
    """Verify installed skills in *target_dir* against the lockfile.

    With no *names*, every recorded skill is checked, plus every
    unrecorded folder that looks like a skill (contains SKILL.md).
    With *names*, only those skills are checked (duplicates once, in
    the order given); a name that is neither recorded nor installed
    is an error, mirroring ``update``.
    """
    root = Path(target_dir).expanduser()
    lock = read_lock(root)
    installed = {
        child.name for child in root.iterdir()
        if child.is_dir() and not child.is_symlink()
        and (child / "SKILL.md").is_file()
    } if root.is_dir() else set()

    if names:
        wanted: list[str] = []
        for name in names:
            if name not in wanted:
                wanted.append(name)
        unknown = [n for n in wanted if n not in lock and n not in installed]
        if unknown:
            raise SkillpackError(
                "not installed and not in the lockfile: "
                + ", ".join(unknown))
    else:
        wanted = sorted(set(lock) | installed)

    entries: list[VerifyEntry] = []
    for name in wanted:
        entry = lock.get(name)
        folder = root / name
        if entry is None:
            entries.append(VerifyEntry(
                name=name, status="unrecorded",
                detail="no lockfile entry — nothing recorded to "
                       "verify against"))
            continue
        if name not in installed:
            entries.append(VerifyEntry(
                name=name, status="missing", source=entry.source,
                detail="recorded in the lockfile but the folder is "
                       "gone — `skillpack update` restores it, "
                       "`skillpack remove` forgets it"))
            continue
        if not entry.files:
            entries.append(VerifyEntry(
                name=name, status="no-baseline", source=entry.source,
                detail="installed before file hashes were recorded — "
                       "reinstall or `skillpack update --force` to "
                       "record a baseline"))
            continue
        current = hash_skill_files(folder)
        changed = sorted(
            rel for rel, digest in entry.files.items()
            if rel in current and current[rel] != digest)
        removed = sorted(rel for rel in entry.files if rel not in current)
        added = sorted(rel for rel in current if rel not in entry.files)
        status = "modified" if (changed or removed or added) else "ok"
        entries.append(VerifyEntry(
            name=name, status=status, source=entry.source,
            changed=changed, added=added, removed=removed))
    return VerifyReport(directory=str(root), entries=entries)
