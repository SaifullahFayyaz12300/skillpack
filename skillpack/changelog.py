"""Library changelog between two snapshots: ``skillpack changelog``.

``diff`` compares two versions of one skill folder; ``changelog``
compares two whole libraries and renders what changed as Markdown
that can be pasted into release notes or a pull-request description:
skills added, skills removed, and skills whose version, recorded
source, pin state, or description changed.

Each side of the comparison is a *snapshot*, and either side may be
any of the shapes skillpack already produces:

- a skills directory (installed folders plus its lockfile, so
  unrecorded folders and orphan lockfile entries both count),
- a freeze file from ``skillpack freeze --output FILE``, or
- a lockfile (``.skillpack-lock.json``) copied from a library.

That makes the common flows one command: freeze before an upgrade
round, then ``skillpack changelog before.json ~/.config/skills``;
or keep a freeze file in git and changelog it against the live
library in CI, where ``--check`` exits 1 when anything changed.

Fields a snapshot shape cannot know are never reported as changed:
a freeze file records no pin state or description, and an
unrecorded folder has no source, so those compare as "unknown"
rather than as a removal. Output is deterministic — skills sort by
name, no timestamp and no local path is embedded in the Markdown —
and user content is escaped so a name or source cannot smuggle in
Markdown of its own.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .core import SkillpackError, list_skills
from .lockfile import LOCK_FILENAME, read_lock

DEFAULT_CHANGELOG_TITLE = "Skill library changes"

_SNAPSHOT_FORMAT = 1
_MISSING = "—"


def _inline(value: object) -> str:
    """Escape one piece of user content for inline Markdown."""
    text = " ".join(str(value).split())
    text = text.replace("\\", "\\\\")
    for char in ("`", "*", "[", "]", "|"):
        text = text.replace(char, "\\" + char)
    return text


def _heading(title: str) -> str:
    """The changelog title as one safe heading line."""
    return " ".join(str(title).splitlines()).strip() \
        or DEFAULT_CHANGELOG_TITLE


def _version_key(version: str) -> tuple[int, ...] | None:
    """Numeric tuple for a dotted version, or None when unparsable."""
    parts = version.strip().lstrip("vV").split(".")
    if not parts or not all(part.isdigit() for part in parts):
        return None
    return tuple(int(part) for part in parts)


def _version_direction(old: str | None, new: str | None) -> str:
    """``upgrade`` / ``downgrade`` / ``changed`` for a version move."""
    if old is None:
        return "version added"
    if new is None:
        return "version removed"
    old_key, new_key = _version_key(old), _version_key(new)
    if old_key is None or new_key is None:
        return "changed"
    width = max(len(old_key), len(new_key))
    old_key += (0,) * (width - len(old_key))
    new_key += (0,) * (width - len(new_key))
    if new_key > old_key:
        return "upgrade"
    if new_key < old_key:
        return "downgrade"
    return "changed"


@dataclass(frozen=True)
class SnapshotEntry:
    """One skill as a snapshot records it; None means "not known"."""

    name: str
    version: str | None = None
    source: str | None = None
    pinned: bool | None = None
    description: str | None = None

    def to_dict(self) -> dict:
        return {"name": self.name, "version": self.version,
                "source": self.source, "pinned": self.pinned,
                "description": self.description}

    def describe(self) -> str:
        """One Markdown bullet body: name, version, source, pin."""
        text = f"**{_inline(self.name)}**"
        if self.version:
            text += f" v{_inline(self.version)}"
        if self.source:
            text += f" — from {_inline(self.source)}"
        if self.pinned:
            text += " (pinned)"
        return text


@dataclass
class LibrarySnapshot:
    """One side of a changelog comparison."""

    path: Path
    kind: str  # directory | freeze | lockfile | snapshot
    entries: dict[str, SnapshotEntry] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"path": str(self.path), "kind": self.kind,
                "skills": len(self.entries)}


@dataclass(frozen=True)
class FieldChange:
    """One field of one skill that differs between snapshots."""

    field: str  # version | source | pinned | description
    old: object = None
    new: object = None
    detail: str = ""

    def to_dict(self) -> dict:
        return {"field": self.field, "old": self.old, "new": self.new,
                "detail": self.detail}

    def describe(self) -> str:
        if self.field == "version":
            old = f"v{_inline(self.old)}" if self.old else _MISSING
            new = f"v{_inline(self.new)}" if self.new else _MISSING
            return f"version {old} -> {new} ({self.detail})"
        if self.field == "source":
            return (f"source {_inline(self.old)} -> "
                    f"{_inline(self.new)}")
        if self.field == "pinned":
            return "pinned" if self.new else "unpinned"
        return "description changed"


@dataclass
class ChangedSkill:
    """A skill present on both sides with at least one field change."""

    name: str
    changes: list[FieldChange] = field(default_factory=list)
    old: SnapshotEntry | None = None
    new: SnapshotEntry | None = None

    def to_dict(self) -> dict:
        return {"name": self.name,
                "changes": [change.to_dict() for change in self.changes],
                "old": self.old.to_dict() if self.old else None,
                "new": self.new.to_dict() if self.new else None}


@dataclass
class ChangelogReport:
    """Added / removed / changed / unchanged between two snapshots."""

    old: LibrarySnapshot
    new: LibrarySnapshot
    title: str = DEFAULT_CHANGELOG_TITLE
    added: list[SnapshotEntry] = field(default_factory=list)
    removed: list[SnapshotEntry] = field(default_factory=list)
    changed: list[ChangedSkill] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)

    @property
    def any_changes(self) -> bool:
        return bool(self.added or self.removed or self.changed)

    @property
    def summary(self) -> dict:
        return {"added": len(self.added), "removed": len(self.removed),
                "changed": len(self.changed),
                "unchanged": len(self.unchanged)}

    def to_dict(self) -> dict:
        return {
            "title": self.title,
            "old": self.old.to_dict(),
            "new": self.new.to_dict(),
            "summary": self.summary,
            "any_changes": self.any_changes,
            "added": [entry.to_dict() for entry in self.added],
            "removed": [entry.to_dict() for entry in self.removed],
            "changed": [skill.to_dict() for skill in self.changed],
            "unchanged": list(self.unchanged),
        }

    def to_markdown(self) -> str:
        """Render the changelog as a Markdown document."""
        summary = self.summary
        lines = [
            f"# {_heading(self.title)}",
            "",
            f"{summary['added']} added, {summary['removed']} removed, "
            f"{summary['changed']} changed, "
            f"{summary['unchanged']} unchanged.",
            "",
        ]
        if not self.any_changes:
            lines += ["_No changes._", ""]
            return "\n".join(lines)
        for heading, entries in (("Added", self.added),
                                 ("Removed", self.removed)):
            if entries:
                lines += [f"## {heading}", ""]
                lines += [f"- {entry.describe()}" for entry in entries]
                lines.append("")
        if self.changed:
            lines += ["## Changed", ""]
            for skill in self.changed:
                details = "; ".join(change.describe()
                                     for change in skill.changes)
                lines.append(f"- **{_inline(skill.name)}**: {details}")
            lines.append("")
        return "\n".join(lines)


def _snapshot_from_directory(root: Path) -> LibrarySnapshot:
    lock = read_lock(root)
    entries: dict[str, SnapshotEntry] = {}
    for info in list_skills(root):
        if info.path.name.startswith("."):
            continue
        recorded = lock.get(info.name) or lock.get(info.path.name)
        if info.name in entries:
            raise SkillpackError(
                f"{root} has two folders claiming skill name "
                f"{info.name!r} — fix the duplicate before comparing")
        entries[info.name] = SnapshotEntry(
            name=info.name,
            version=info.result.version
            or (recorded.version if recorded else None),
            source=recorded.source if recorded else None,
            pinned=recorded.pinned if recorded else None,
            description=info.description or None,
        )
    # Orphan lockfile entries are still part of the recorded library:
    # `update` would resurrect them, so the changelog names them too.
    for name, recorded in lock.items():
        entries.setdefault(name, SnapshotEntry(
            name=name, version=recorded.version,
            source=recorded.source, pinned=recorded.pinned))
    return LibrarySnapshot(path=root, kind="directory", entries=entries)


def _snapshot_from_file(path: Path) -> LibrarySnapshot:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise SkillpackError(f"cannot read snapshot {path}: {exc}") \
            from exc
    except json.JSONDecodeError as exc:
        raise SkillpackError(
            f"snapshot {path} is not valid JSON: {exc} — pass a "
            "skills directory, a freeze file, or a lockfile") from exc
    if not isinstance(data, dict) \
            or data.get("format", _SNAPSHOT_FORMAT) != _SNAPSHOT_FORMAT \
            or not isinstance(data.get("skills"), list):
        raise SkillpackError(
            f"snapshot {path} has an unexpected shape — make one "
            "with `skillpack freeze --output FILE`, or pass a skills "
            "directory or its lockfile")
    entries: dict[str, SnapshotEntry] = {}
    saw_lock_fields = path.name == LOCK_FILENAME or any(
        isinstance(item, dict)
        and any(key in item for key in ("installed_at", "files", "pinned",
                                        "pinned_version", "pinned_at"))
        for item in data["skills"])
    for item in data["skills"]:
        if not isinstance(item, dict) \
                or not isinstance(item.get("name"), str) \
                or not item["name"]:
            raise SkillpackError(
                f"snapshot {path} has an entry without a name")
        name = item["name"]
        if name in entries:
            raise SkillpackError(
                f"snapshot {path} lists {name} twice")
        for key in ("source", "version", "description"):
            if item.get(key) is not None \
                    and not isinstance(item[key], str):
                raise SkillpackError(
                    f"snapshot {path} entry {name!r} has a "
                    f"non-text {key}")
        pinned = item.get("pinned")
        if pinned is not None and not isinstance(pinned, bool):
            raise SkillpackError(
                f"snapshot {path} entry {name!r} has a "
                "non-boolean pinned flag")
        if pinned is None and saw_lock_fields:
            # A lockfile omits the flag when unpinned; missing reads
            # back as False there, unlike a freeze file, which does
            # not record pin state at all.
            pinned = False
        entries[name] = SnapshotEntry(
            name=name, version=item.get("version") or None,
            source=item.get("source") or None, pinned=pinned,
            description=item.get("description") or None)
    if saw_lock_fields:
        kind = "lockfile"
    elif data.get("tool") == "skillpack":
        kind = "freeze"
    else:
        kind = "snapshot"
    return LibrarySnapshot(path=path, kind=kind, entries=entries)


def load_snapshot(path: str | Path) -> LibrarySnapshot:
    """Load one changelog side: directory, freeze file, or lockfile."""
    snapshot_path = Path(path).expanduser()
    if snapshot_path.is_dir():
        return _snapshot_from_directory(snapshot_path)
    if snapshot_path.is_file():
        return _snapshot_from_file(snapshot_path)
    raise SkillpackError(
        f"snapshot {snapshot_path} does not exist — pass a skills "
        "directory, a freeze file, or a lockfile")


def _field_changes(old: SnapshotEntry,
                   new: SnapshotEntry) -> list[FieldChange]:
    """Differences between two records of the same skill.

    A field either side does not know (None) is skipped for source,
    pinned, and description: unknown is not a change. Version is
    the exception — gaining or losing a declared version is itself
    the news a changelog exists to report.
    """
    changes: list[FieldChange] = []
    if old.version != new.version:
        changes.append(FieldChange(
            "version", old.version, new.version,
            _version_direction(old.version, new.version)))
    if old.source is not None and new.source is not None \
            and old.source != new.source:
        changes.append(FieldChange("source", old.source, new.source))
    if old.pinned is not None and new.pinned is not None \
            and old.pinned != new.pinned:
        changes.append(FieldChange("pinned", old.pinned, new.pinned))
    if old.description is not None and new.description is not None \
            and old.description != new.description:
        changes.append(FieldChange(
            "description", old.description, new.description))
    return changes


def _sort_key(name: str) -> tuple[str, str]:
    return (name.casefold(), name)


def build_changelog(old: str | Path, new: str | Path,
                    title: str | None = None) -> ChangelogReport:
    """Compare the *old* snapshot against the *new* one.

    Each side is a skills directory, a freeze file, or a lockfile
    (see :func:`load_snapshot`); the two sides may be different
    shapes. Skills sort by name, so the report — and the Markdown
    rendered from it — is deterministic.
    """
    old_snapshot = load_snapshot(old)
    new_snapshot = load_snapshot(new)
    report = ChangelogReport(
        old=old_snapshot, new=new_snapshot,
        title=title if title is not None else DEFAULT_CHANGELOG_TITLE)
    for name in sorted(new_snapshot.entries, key=_sort_key):
        if name not in old_snapshot.entries:
            report.added.append(new_snapshot.entries[name])
    for name in sorted(old_snapshot.entries, key=_sort_key):
        if name not in new_snapshot.entries:
            report.removed.append(old_snapshot.entries[name])
    for name in sorted(old_snapshot.entries.keys()
                       & new_snapshot.entries.keys(), key=_sort_key):
        changes = _field_changes(old_snapshot.entries[name],
                                 new_snapshot.entries[name])
        if changes:
            report.changed.append(ChangedSkill(
                name=name, changes=changes,
                old=old_snapshot.entries[name],
                new=new_snapshot.entries[name]))
        else:
            report.unchanged.append(name)
    return report


def render_changelog(old: str | Path, new: str | Path,
                     title: str | None = None) -> str:
    """The Markdown changelog from *old* to *new* as a string."""
    return build_changelog(old, new, title=title).to_markdown()


def write_changelog(old: str | Path, new: str | Path,
                    output: str | Path,
                    title: str | None = None) -> Path:
    """Write the Markdown changelog to *output* (parents created)."""
    destination = Path(output).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(render_changelog(old, new, title=title),
                           encoding="utf-8")
    return destination
