"""Install lockfile: remember where each installed skill came from.

Every ``skillpack install`` records an entry in
``<skills-dir>/.skillpack-lock.json`` — skill name, the exact source it was
installed from (a local path, an archive path, or a ``github:owner/repo``
spec), and the skill's declared version at install time. That record is
what makes ``skillpack update`` possible: re-install from the recorded
source instead of the user having to remember where each skill came from.

The lockfile is plain JSON, sorted by skill name, written atomically
(temp file + rename) so a crash mid-write cannot corrupt it. A missing
lockfile simply means "nothing recorded yet"; a corrupt one is an error
the user should see, not silently overwritten.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .core import SkillpackError

LOCK_FILENAME = ".skillpack-lock.json"
LOCK_FORMAT = 1


@dataclass
class LockEntry:
    """One recorded install: where a skill came from and what version."""

    name: str
    source: str
    version: str | None = None
    installed_at: str | None = None

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "source": self.source,
            "version": self.version,
            "installed_at": self.installed_at,
        }


def lock_path(target_dir: str | Path) -> Path:
    """Path of the lockfile inside a skills directory."""
    return Path(target_dir).expanduser() / LOCK_FILENAME


def read_lock(target_dir: str | Path) -> dict[str, LockEntry]:
    """Read all recorded installs, keyed by skill name.

    Returns an empty dict when no lockfile exists yet. Raises
    :class:`SkillpackError` when the file exists but cannot be parsed —
    guessing would risk losing the only record of where skills came from.
    """
    path = lock_path(target_dir)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SkillpackError(
            f"cannot read lockfile {path}: {exc} — fix or delete it, "
            "then reinstall to rebuild the record"
        ) from exc
    if not isinstance(data, dict) or not isinstance(data.get("skills"), list):
        raise SkillpackError(
            f"lockfile {path} has an unexpected shape — fix or delete it, "
            "then reinstall to rebuild the record"
        )
    entries: dict[str, LockEntry] = {}
    for item in data["skills"]:
        if not isinstance(item, dict) or not item.get("name") or not item.get("source"):
            raise SkillpackError(
                f"lockfile {path} contains an entry without name/source — "
                "fix or delete it, then reinstall to rebuild the record"
            )
        entries[item["name"]] = LockEntry(
            name=item["name"],
            source=item["source"],
            version=item.get("version"),
            installed_at=item.get("installed_at"),
        )
    return entries


def _write_lock(target_dir: str | Path, entries: dict[str, LockEntry]) -> Path:
    path = lock_path(target_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "format": LOCK_FORMAT,
        "skills": [entries[name].to_dict() for name in sorted(entries)],
    }
    tmp = path.with_name(path.name + f".tmp-{os.getpid()}")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def record_install(
    target_dir: str | Path,
    name: str,
    source: str,
    version: str | None = None,
) -> LockEntry:
    """Record (or refresh) the install of *name* from *source*.

    Returns the stored entry. Existing entries for other skills are kept.
    """
    entries = read_lock(target_dir)
    entry = LockEntry(
        name=name,
        source=source,
        version=version,
        installed_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    entries[name] = entry
    _write_lock(target_dir, entries)
    return entry


def rename_install(
    target_dir: str | Path, old_name: str, new_name: str,
) -> LockEntry | None:
    """Move the recorded install of *old_name* to *new_name*.

    Source, version, and install time carry over unchanged — a rename
    is not a reinstall, so ``update`` keeps re-installing from the
    same source under the new name. Returns the moved entry, or None
    when *old_name* was never recorded (nothing to move). Refuses to
    overwrite an existing entry for *new_name*.
    """
    entries = read_lock(target_dir)
    if new_name in entries:
        raise SkillpackError(
            f"{new_name!r} is already in the lockfile (recorded from "
            f"{entries[new_name].source}) — refusing to overwrite it")
    entry = entries.pop(old_name, None)
    if entry is None:
        return None
    moved = LockEntry(name=new_name, source=entry.source,
                      version=entry.version,
                      installed_at=entry.installed_at)
    entries[new_name] = moved
    _write_lock(target_dir, entries)
    return moved


def forget_install(target_dir: str | Path, name: str) -> bool:
    """Drop the recorded install of *name*, if any.

    Returns True when an entry was removed. Used by
    ``skillpack remove`` so the lockfile never points at a skill that
    is no longer installed (which would make ``update`` resurrect it).
    """
    entries = read_lock(target_dir)
    if name not in entries:
        return False
    del entries[name]
    _write_lock(target_dir, entries)
    return True
