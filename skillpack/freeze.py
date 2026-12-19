"""Freeze and restore a library recipe: ``skillpack freeze`` / ``restore``.

``export`` backs up the skill folders themselves; ``freeze`` records
only the recipe — each installed skill's name, recorded source, and
version — as one small JSON file you can commit, share, or carry to a
new machine. ``restore`` re-installs every entry from its recorded
source (local folder, ``.skillpack.zip`` archive, or ``github:``
spec) through the same install path as ``install``/``update``, so
validation, lockfile recording, and file hashes all behave exactly
as a manual install would.

Installed folders with no lockfile entry have no recorded source, so
freeze cannot include them; they are named as ``unrecorded`` rather
than silently dropped (reinstall once to record them, or use
``export`` for a full backup). Restore attempts every entry, skips
skills already installed unless ``--force``, refuses an entry whose
source now declares a different skill name than the freeze recorded
(checked by preview before anything is installed), and reports a
per-skill verdict — one dead source never blocks the rest.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .core import SkillpackError
from .lockfile import read_lock
from .preview import preview_install
from .update import install_from_source

FREEZE_FORMAT = 1


@dataclass(frozen=True)
class FreezeEntry:
    """One frozen skill: identity plus where to get it again."""

    name: str
    source: str
    version: str | None = None

    def to_dict(self) -> dict:
        return {"name": self.name, "source": self.source,
                "version": self.version}


@dataclass
class FreezeReport:
    """The recipe for one skills directory."""

    directory: str
    entries: list[FreezeEntry] = field(default_factory=list)
    unrecorded: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "format": FREEZE_FORMAT,
            "tool": "skillpack",
            "skills": [entry.to_dict() for entry in self.entries],
        }


@dataclass
class RestoreEntry:
    """Verdict for one frozen skill during restore."""

    name: str
    source: str
    # installed | ready (dry run) | skipped-exists | failed
    status: str
    detail: str = ""
    version: str | None = None

    def to_dict(self) -> dict:
        return {"name": self.name, "source": self.source,
                "status": self.status, "detail": self.detail,
                "version": self.version}


@dataclass
class RestoreReport:
    """Per-skill verdicts for one restore run."""

    target: str
    entries: list[RestoreEntry] = field(default_factory=list)
    dry_run: bool = False

    @property
    def failures(self) -> int:
        return sum(1 for entry in self.entries
                   if entry.status == "failed")

    def to_dict(self) -> dict:
        return {
            "target": self.target,
            "dry_run": self.dry_run,
            "count": len(self.entries),
            "installed": sum(1 for e in self.entries
                             if e.status in ("installed", "ready")),
            "skipped": sum(1 for e in self.entries
                           if e.status == "skipped-exists"),
            "failed": self.failures,
            "skills": [entry.to_dict() for entry in self.entries],
        }


def freeze_library(directory: str | Path) -> FreezeReport:
    """Recipe for *directory*: recorded installs plus unrecorded names."""
    root = Path(directory).expanduser()
    lock = read_lock(root)
    entries = [FreezeEntry(name=entry.name, source=entry.source,
                           version=entry.version)
               for entry in sorted(lock.values(), key=lambda e: e.name)]
    unrecorded: list[str] = []
    if root.is_dir():
        for child in sorted(root.iterdir(), key=lambda p: p.name):
            if child.name.startswith(".") or not child.is_dir() \
                    or child.is_symlink():
                continue
            if (child / "SKILL.md").is_file() and child.name not in lock:
                unrecorded.append(child.name)
    return FreezeReport(directory=str(root), entries=entries,
                        unrecorded=unrecorded)


def write_freeze(report: FreezeReport, path: str | Path,
                 force: bool = False) -> Path:
    """Write *report* as JSON to *path*, refusing to clobber by default."""
    destination = Path(path).expanduser()
    if destination.exists() and not force:
        raise SkillpackError(
            f"{destination} already exists — pass --force to overwrite it")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(report.to_dict(), indent=2, sort_keys=False) + "\n",
        encoding="utf-8")
    return destination


def read_freeze(path: str | Path) -> list[FreezeEntry]:
    """Parse and validate a freeze file; malformed input is an error."""
    source_path = Path(path).expanduser()
    try:
        data = json.loads(source_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise SkillpackError(f"cannot read freeze file {source_path}: {exc}") \
            from exc
    except json.JSONDecodeError as exc:
        raise SkillpackError(
            f"freeze file {source_path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or data.get("format") != FREEZE_FORMAT \
            or not isinstance(data.get("skills"), list):
        raise SkillpackError(
            f"freeze file {source_path} has an unexpected shape — "
            "make one with `skillpack freeze --output FILE`")
    entries: list[FreezeEntry] = []
    seen: set[str] = set()
    for item in data["skills"]:
        if not isinstance(item, dict) \
                or not isinstance(item.get("name"), str) \
                or not isinstance(item.get("source"), str) \
                or not item["name"] or not item["source"]:
            raise SkillpackError(
                f"freeze file {source_path} has an entry without a "
                "name and source")
        if item["name"] in seen:
            raise SkillpackError(
                f"freeze file {source_path} lists {item['name']} twice")
        seen.add(item["name"])
        version = item.get("version")
        entries.append(FreezeEntry(
            name=item["name"], source=item["source"],
            version=version if isinstance(version, str) else None))
    return entries


def restore_freeze(path: str | Path, target: str | Path,
                   dry_run: bool = False,
                   force: bool = False) -> RestoreReport:
    """Re-install every skill in the freeze file at *path* into *target*.

    Every entry is attempted. Already-installed skills are skipped
    unless *force*; a source that now declares a different name than
    the freeze recorded fails before installing anything. With
    *dry_run*, sources are previewed and nothing is written.
    """
    entries = read_freeze(path)
    target_path = Path(target).expanduser()
    report = RestoreReport(target=str(target_path), dry_run=dry_run)
    for entry in entries:
        destination = target_path / entry.name
        if destination.exists() and not force:
            report.entries.append(RestoreEntry(
                name=entry.name, source=entry.source,
                status="skipped-exists",
                detail="already installed (pass --force to overwrite)",
                version=entry.version))
            continue
        try:
            preview = preview_install(entry.source, target_path)
            if preview.name != entry.name:
                raise SkillpackError(
                    f"source now declares skill {preview.name!r}, "
                    f"freeze recorded {entry.name!r} — refusing to "
                    "install a different skill under this entry")
            if preview.status == "blocked-invalid":
                raise SkillpackError(
                    "source is invalid: " + "; ".join(preview.errors))
            if preview.status == "blocked-same-folder":
                raise SkillpackError(
                    "source folder is the destination itself")
            if dry_run:
                report.entries.append(RestoreEntry(
                    name=entry.name, source=entry.source, status="ready",
                    detail="would install"
                           + (" (overwriting)" if destination.exists()
                              else ""),
                    version=preview.version or entry.version))
                continue
            dest = install_from_source(entry.source, target_path,
                                       force=force)
            report.entries.append(RestoreEntry(
                name=entry.name, source=entry.source, status="installed",
                detail=f"installed to {dest}",
                version=preview.version or entry.version))
        except SkillpackError as exc:
            report.entries.append(RestoreEntry(
                name=entry.name, source=entry.source, status="failed",
                detail=str(exc), version=entry.version))
    return report
