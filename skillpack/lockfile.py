"""Install lockfile: remember where each installed skill came from.

Every ``skillpack install`` records an entry in
``<skills-dir>/.skillpack-lock.json`` — skill name, the exact source it was
installed from (a local path, an archive path, or a ``github:owner/repo``
spec), and the skill's declared version at install time, and a SHA-256 for every
installed file. An entry may also carry a pin (``skillpack pin``):
a known-good version ``update`` must skip. That record is what makes ``skillpack update``
possible (re-install from the recorded source instead of the user
having to remember where each skill came from) and what makes
``skillpack verify`` possible (prove the installed files are still
exactly what was installed, or name the ones that drifted).

The lockfile is plain JSON, sorted by skill name, written atomically
(temp file + rename) so a crash mid-write cannot corrupt it. A missing
lockfile simply means "nothing recorded yet"; a corrupt one is an error
the user should see, not silently overwritten.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .core import SkillpackError

LOCK_FILENAME = ".skillpack-lock.json"
LOCK_FORMAT = 1

# Caches and VCS noise are never part of a skill's identity, so they
# are excluded from the recorded hashes (same set pack/bundle use).
_HASH_EXCLUDED_DIRS = {"__pycache__", ".git", ".hg", ".svn", ".pytest_cache"}
_HASH_EXCLUDED_FILES = {".DS_Store"}


def hash_skill_files(folder: str | Path) -> dict[str, str]:
    """SHA-256 of every file in a skill folder, keyed by relative path.

    Caches (``__pycache__``, ``.pyc`` files, ``.DS_Store``, VCS dirs)
    are excluded so running a skill's scripts never makes it look
    modified. Symlinks are not followed: a symlinked file is recorded
    by the hash of its link target path, so repointing the link is
    detected without reading outside the folder.
    """
    root = Path(folder)
    hashes: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if any(part in _HASH_EXCLUDED_DIRS for part in relative.parts):
            continue
        if relative.name in _HASH_EXCLUDED_FILES or \
                relative.suffix in {".pyc", ".pyo"}:
            continue
        if path.is_symlink():
            digest = hashlib.sha256(
                b"symlink:" + os.readlink(path).encode()).hexdigest()
        elif path.is_file():
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        else:
            continue
        hashes[relative.as_posix()] = digest
    return hashes


@dataclass
class LockEntry:
    """One recorded install: where a skill came from and what version."""

    name: str
    source: str
    version: str | None = None
    installed_at: str | None = None
    # relpath -> sha256 at install time; None for entries recorded
    # before hashes existed (verify reports those as no-baseline).
    files: dict[str, str] | None = None
    # True when the user pinned this install (`skillpack pin`):
    # `update` skips it unless --force. Serialized only when True,
    # so unpinned entries (and pre-pin lockfiles) stay byte-identical
    # in shape; a missing key reads back as False.
    pinned: bool = False

    def to_dict(self) -> dict:
        data = {
            "name": self.name,
            "source": self.source,
            "version": self.version,
            "installed_at": self.installed_at,
        }
        if self.files is not None:
            data["files"] = dict(sorted(self.files.items()))
        if self.pinned:
            data["pinned"] = True
        return data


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
        files = item.get("files")
        if files is not None and not (
                isinstance(files, dict)
                and all(isinstance(k, str) and isinstance(v, str)
                        for k, v in files.items())):
            raise SkillpackError(
                f"lockfile {path} contains a malformed files record "
                f"for {item['name']!r} — fix or delete it, then "
                "reinstall to rebuild the record")
        pinned = item.get("pinned", False)
        if not isinstance(pinned, bool):
            raise SkillpackError(
                f"lockfile {path} contains a malformed pinned flag "
                f"for {item['name']!r} — fix or delete it, then "
                "reinstall to rebuild the record")
        entries[item["name"]] = LockEntry(
            name=item["name"],
            source=item["source"],
            version=item.get("version"),
            installed_at=item.get("installed_at"),
            files=files,
            pinned=pinned,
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
    pinned: bool | None = None,
) -> LockEntry:
    """Record (or refresh) the install of *name* from *source*.

    Returns the stored entry. Existing entries for other skills are kept.
    When the installed folder is present its files are hashed into the
    entry, giving ``skillpack verify`` a baseline; recording a skill
    whose folder is absent (a remembered source) stores no hashes.
    The pin state survives a re-record (reinstall, ``update --force``)
    unless *pinned* is passed explicitly — refreshing where a skill
    came from must never silently unpin a known-good version.
    """
    entries = read_lock(target_dir)
    if pinned is None:
        existing = entries.get(name)
        pinned = existing.pinned if existing is not None else False
    folder = Path(target_dir).expanduser() / name
    files = (hash_skill_files(folder)
             if folder.is_dir() and not folder.is_symlink() else None)
    entry = LockEntry(
        name=name,
        source=source,
        version=version,
        installed_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        files=files,
        pinned=pinned,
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
    same source under the new name. File hashes are recomputed when
    the renamed folder is present, because the rename rewrites the
    name inside SKILL.md and the old hashes would report a false
    modification. Returns the moved entry, or None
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
    folder = Path(target_dir).expanduser() / new_name
    files = (hash_skill_files(folder)
             if folder.is_dir() and not folder.is_symlink()
             else entry.files)
    moved = LockEntry(name=new_name, source=entry.source,
                      version=entry.version,
                      installed_at=entry.installed_at, files=files,
                      pinned=entry.pinned)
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
