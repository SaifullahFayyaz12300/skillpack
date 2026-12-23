"""Check installed skills for newer versions, without updating anything.

``skillpack update`` re-installs from the lockfile source blindly.
``skillpack outdated`` answers the question first — is there anything
newer to update *to*? — and changes nothing on disk, so it is safe to
run in CI or a startup check (exit code 1 when something is outdated).

Where the "available" version comes from, offline only:

- the recorded local source, re-read: a source folder's current
  frontmatter ``version``, or a ``.skillpack.zip`` archive's version
  via :func:`skillpack.pack.inspect_archive`;
- the registry index entry of the same name (``--index FILE``, or the
  default registry when it exists), which is also the only way to
  know about a ``github:`` source — GitHub is never fetched here, so
  a GitHub-installed skill with no registry entry reports ``unknown``
  rather than guessing.

When both know a version, the highest is reported and ``checked_via``
names where it came from (``"source"``, ``"registry"``, or
``"source+registry"`` when both agree on the highest).

Statuses: ``outdated`` / ``up-to-date`` / ``ahead`` when versions
compare; ``missing`` for a lockfile entry whose folder is gone;
``unrecorded`` for a folder with no lockfile entry and no comparison
possible (when the registry does allow a comparison, the comparison
status wins and the detail notes the missing record); ``unknown``
whenever a version is missing, unparseable, or its source is gone or
unreadable. Nothing here raises for a single bad skill — one broken
entry must not hide the rest of the report.

A pinned skill (``skillpack pin``) keeps its freshness status and
gains ``pinned: true``; it is reported, never hidden. But a pinned
skill being outdated is a deliberate hold, not an action item, so it
does not count toward :attr:`OutdatedReport.any_outdated` and does
not make the CLI exit 1 — only unpinned outdated skills do.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import cmp_to_key
from pathlib import Path

from .core import SkillpackError, list_skills
from .github import is_github_spec
from .lockfile import read_lock
from .pack import ARCHIVE_SUFFIX, inspect_archive
from .registry import load_index, registry_path
from .validate import validate_skill

#: Every status an entry can carry, in report-summary order.
STATUSES = ("outdated", "up-to-date", "ahead", "unknown", "missing",
            "unrecorded")

_VERSION_RE = re.compile(r"^[vV]?(\d+(?:\.\d+)*)(?:[-+].*)?$")


def parse_version(version: str | None) -> tuple[int, ...] | None:
    """Parse a dotted numeric version into comparable parts, or None.

    A leading ``v`` is allowed and any prerelease/build suffix after
    ``-`` or ``+`` is ignored for ordering (``1.2.0-rc1`` compares as
    ``1.2.0`` — close enough for "is there something newer", and far
    better than crashing on a version ``validate`` only warns about).
    Anything else (``"latest"``, ``"1.x"``, empty) is unparseable.
    """
    if not version:
        return None
    match = _VERSION_RE.match(version.strip())
    if not match:
        return None
    return tuple(int(part) for part in match.group(1).split("."))


def compare_versions(left: str | None, right: str | None) -> int | None:
    """-1/0/1 comparing two versions, or None if either is unparseable.

    Missing parts count as 0, so ``1.2`` equals ``1.2.0``; parts compare
    numerically, so ``1.10`` is newer than ``1.9``.
    """
    a, b = parse_version(left), parse_version(right)
    if a is None or b is None:
        return None
    width = max(len(a), len(b))
    a += (0,) * (width - len(a))
    b += (0,) * (width - len(b))
    return (a > b) - (a < b)


@dataclass
class OutdatedEntry:
    """One installed skill's freshness verdict."""

    name: str
    installed_version: str | None = None
    available_version: str | None = None
    status: str = "unknown"
    source: str | None = None
    checked_via: str | None = None
    detail: str = ""
    pinned: bool = False
    pinned_version: str | None = None

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "installed_version": self.installed_version,
            "available_version": self.available_version,
            "status": self.status,
            "source": self.source,
            "checked_via": self.checked_via,
            "detail": self.detail,
            "pinned": self.pinned,
            "pinned_version": self.pinned_version,
        }


@dataclass
class OutdatedReport:
    """Outcome of checking one skills directory for newer versions."""

    directory: Path
    entries: list[OutdatedEntry] = field(default_factory=list)

    @property
    def any_outdated(self) -> bool:
        """True when an *unpinned* skill is outdated (actionable).

        A pinned outdated skill is a deliberate hold, so it is
        reported in the entries but does not trip this — and so does
        not make ``skillpack outdated`` exit 1.
        """
        return any(entry.status == "outdated" and not entry.pinned
                   for entry in self.entries)

    @property
    def any_pinned_outdated(self) -> bool:
        """True when a pinned skill has a newer version waiting."""
        return any(entry.status == "outdated" and entry.pinned
                   for entry in self.entries)

    @property
    def summary(self) -> dict:
        counts = {status: 0 for status in STATUSES}
        for entry in self.entries:
            counts[entry.status] = counts.get(entry.status, 0) + 1
        return {"total": len(self.entries), **counts}

    def to_dict(self) -> dict:
        return {
            "directory": str(self.directory),
            "any_outdated": self.any_outdated,
            "any_pinned_outdated": self.any_pinned_outdated,
            "entries": [entry.to_dict() for entry in self.entries],
            "summary": self.summary,
        }


def _source_candidate(source: str) -> tuple[str | None, str | None]:
    """(version, problem) from re-reading a recorded local source."""
    if is_github_spec(source):
        return None, ("installed from GitHub, which outdated does not "
                      "fetch — add it to a registry index to check it")
    path = Path(source).expanduser()
    if path.is_file() and path.name.endswith(ARCHIVE_SUFFIX):
        try:
            version = inspect_archive(path).version
        except SkillpackError as exc:
            return None, f"recorded archive is unreadable: {exc}"
        if not version:
            return None, "recorded archive declares no version"
        return version, None
    if path.is_dir():
        version = validate_skill(path).version
        if not version:
            return None, "recorded source folder declares no version"
        return version, None
    if path.exists():
        return None, f"recorded source is not a skill folder or archive: {path}"
    return None, f"recorded source no longer exists: {path}"


def check_outdated(directory: str | Path,
                   index: str | Path | None = None,
                   env: dict | None = None) -> OutdatedReport:
    """Report which skills in *directory* have a newer version available.

    Installed skills are the folders in *directory* union the lockfile
    entries (so a deleted folder still shows up, as ``missing``). The
    installed version is the folder's frontmatter version when the
    folder exists, else the lockfile's recorded version. *index* names
    a registry index explicitly — it must exist and parse, like
    ``search --index``; when omitted, the default registry is used
    only if it exists. Read-only: nothing is installed or written.
    """
    root = Path(directory).expanduser()
    folders = {skill.path.name: skill for skill in list_skills(root)}
    lock = read_lock(root)
    if index is not None:
        registry = {entry.name: entry for entry in load_index(index)}
    else:
        default = registry_path(env)
        registry = ({entry.name: entry for entry in load_index(default)}
                    if default.is_file() else {})

    entries = []
    for name in sorted(set(folders) | set(lock)):
        folder = folders.get(name)
        recorded = lock.get(name)
        entry = OutdatedEntry(
            name=name,
            installed_version=(folder.result.version if folder
                               else recorded.version if recorded else None),
            source=recorded.source if recorded else None,
            pinned=recorded.pinned if recorded else False,
            pinned_version=(recorded.effective_pinned_version
                            if recorded else None),
        )

        # Available-version candidates: (version, via). Problems are
        # remembered so an "unknown" can say exactly why.
        candidates: list[tuple[str, str]] = []
        problems: list[str] = []
        registry_entry = registry.get(name)
        if registry_entry is not None:
            if registry_entry.version:
                candidates.append((registry_entry.version, "registry"))
            else:
                problems.append("registry entry declares no version")
        if recorded:
            version, problem = _source_candidate(recorded.source)
            if version:
                candidates.append((version, "source"))
            elif problem and not (is_github_spec(recorded.source)
                                  and candidates):
                # A registry version answers for a GitHub source; the
                # "not fetched" note only matters when nothing could
                # be checked.
                problems.append(problem)

        parseable = [(v, via) for v, via in candidates
                     if parse_version(v) is not None]
        unparseable = [(v, via) for v, via in candidates
                       if parse_version(v) is None]
        if parseable:
            best = max(parseable, key=cmp_to_key(
                lambda a, b: compare_versions(a[0], b[0])))
            entry.available_version = best[0]
            entry.checked_via = "+".join(
                via for via in ("source", "registry")
                if any(via == candidate_via
                       and compare_versions(v, best[0]) == 0
                       for v, candidate_via in parseable))
            for version, via in unparseable:
                problems.append(
                    f"{via} version {version!r} cannot be compared")
        elif unparseable:
            entry.available_version, entry.checked_via = unparseable[0]
            problems.append(
                f"available version {unparseable[0][0]!r} "
                f"(from {unparseable[0][1]}) cannot be compared")

        notes: list[str] = []
        if folder is None:
            entry.status = "missing"
            notes.append(
                "recorded in the lockfile but the folder is gone — "
                f"run `skillpack update {name}` to reinstall it or "
                f"`skillpack remove {name}` to forget it")
        elif entry.installed_version is None:
            entry.status = "unrecorded" if recorded is None else "unknown"
            notes.append("installed skill declares no version")
        elif parse_version(entry.installed_version) is None:
            entry.status = "unrecorded" if recorded is None else "unknown"
            notes.append(
                f"installed version {entry.installed_version!r} "
                "cannot be compared")
        elif entry.available_version is None or (unparseable and not parseable):
            entry.status = "unrecorded" if recorded is None else "unknown"
            if recorded is None and registry_entry is None:
                notes.append(
                    "no lockfile entry and no registry entry — "
                    "reinstall it once to record its source")
        else:
            order = compare_versions(entry.available_version,
                                     entry.installed_version)
            entry.status = ("outdated" if order > 0
                            else "ahead" if order < 0 else "up-to-date")
            if recorded is None:
                notes.append(
                    "not in the lockfile — reinstall it once to record "
                    "its source so `skillpack update` can refresh it")
        if entry.pinned:
            held = (f" at v{entry.pinned_version}"
                    if entry.pinned_version else "")
            notes.append(
                f"pinned{held} — update skips it; "
                f"`skillpack unpin {name}` to let it move"
                if entry.status == "outdated" else f"pinned{held}")
        entry.detail = "; ".join(notes + problems)
        entries.append(entry)

    return OutdatedReport(directory=root, entries=entries)
