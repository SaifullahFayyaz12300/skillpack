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

``verify_paths`` extends the same idea to explicit paths, so a
recipient can check what they were sent *before* installing it:

- a ``.skillpack.zip`` archive — every member is read back (CRC),
  unsafe paths (absolute, drive-letter, backslash, ``..``),
  duplicate entries, and symlinks/non-regular files are problems,
  and the archive must hold exactly one skill folder whose
  ``SKILL.md`` parses and whose declared name matches the folder.
  A single-skill archive carries no recorded hashes, so its
  SHA-256 is reported for out-of-band comparison instead.
- a bundle archive (``skillpack export`` output, recognised by its
  ``skillpack-bundle.json`` manifest) — all of the archive checks,
  plus the manifest must match the folders inside exactly, each
  skill's name/version must match the manifest, the bundled
  lockfile must be present exactly when the manifest says so, and
  where the bundled lockfile recorded file hashes, the archived
  files must still match them (changed/added/removed named).
- a skill folder — validated, and compared against the lockfile
  entry in its parent directory when one exists (``unrecorded``
  warning when none does, ``no-baseline`` when it has no hashes).
- a library directory — the ``verify_library`` check above.
- a bare skill name — that skill in the target library, as before.

Each path reports ``ok``, ``warning`` (only warnings: unrecorded,
no-baseline, cache junk inside an archive, …), or ``problem``.
Problems always fail; warnings fail only under ``strict``.
"""

from __future__ import annotations

import hashlib
import json
import re
import stat
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from .bundle import BUNDLE_FORMAT, MANIFEST_FILENAME
from .core import SkillpackError
from .frontmatter import FrontmatterError, parse_frontmatter, text_field
from .lockfile import LOCK_FILENAME, LockEntry, hash_skill_files, read_lock
from .pack import archive_sha256
from .validate import validate_skill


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


# ---------------------------------------------------------------------------
# Path verification: archives, bundles, skill folders, libraries, names.
# ---------------------------------------------------------------------------

_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_JUNK_DIRS = {"__pycache__", ".git", ".hg", ".svn", ".pytest_cache"}
_JUNK_FILES = {".DS_Store"}


def is_bare_name(value: str) -> bool:
    """True when *value* reads as a skill name, not a filesystem path.

    A bare name has no path separator, is not ``.``/``..``, does not
    start with ``~``, and does not end in ``.zip``. The CLI uses this
    to keep the original ``verify [NAME...] [--target DIR]`` form
    working while ``verify PATH...`` checks explicit paths; a path
    that exists on disk always wins over the name reading.
    """
    return bool(value) and "/" not in value and "\\" not in value \
        and value not in {".", ".."} and not value.startswith("~") \
        and not value.lower().endswith(".zip")


@dataclass
class VerifyPathResult:
    """Verification verdict for one path (or bare skill name)."""

    path: str
    # archive | bundle | skill | library | name | missing | file
    kind: str
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    name: str | None = None
    version: str | None = None
    sha256: str | None = None
    file_count: int | None = None
    entries: list[VerifyEntry] = field(default_factory=list)

    @property
    def status(self) -> str:
        if self.problems:
            return "problem"
        if self.warnings:
            return "warning"
        return "ok"

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "kind": self.kind,
            "status": self.status,
            "name": self.name,
            "version": self.version,
            "sha256": self.sha256,
            "file_count": self.file_count,
            "problems": self.problems,
            "warnings": self.warnings,
            "entries": [e.to_dict() for e in self.entries],
        }


@dataclass
class VerifyPathsReport:
    """Verification verdicts for a batch of paths."""

    results: list[VerifyPathResult] = field(default_factory=list)
    strict: bool = False

    @property
    def ok(self) -> bool:
        """True when nothing failed (warnings fail only if strict)."""
        return all(r.status == "ok" or
                   (r.status == "warning" and not self.strict)
                   for r in self.results)

    @property
    def summary(self) -> dict:
        return {
            "total": len(self.results),
            "ok": sum(1 for r in self.results if r.status == "ok"),
            "warning": sum(1 for r in self.results
                           if r.status == "warning"),
            "problem": sum(1 for r in self.results
                           if r.status == "problem"),
            "problems": sum(len(r.problems) for r in self.results),
            "warnings": sum(len(r.warnings) for r in self.results),
        }

    def to_dict(self) -> dict:
        return {
            "strict": self.strict,
            "ok": self.ok,
            "summary": self.summary,
            "results": [r.to_dict() for r in self.results],
        }


def _entry_problems(result: VerifyPathResult) -> None:
    """Fold per-skill entries into problems/warnings on *result*."""
    for entry in result.entries:
        if entry.status == "modified":
            bits = [f"changed: {rel}" for rel in entry.changed]
            bits += [f"removed: {rel}" for rel in entry.removed]
            bits += [f"added: {rel}" for rel in entry.added]
            result.problems.append(
                f"{entry.name} drifted from its recorded hashes "
                f"({'; '.join(bits)})")
        elif entry.status == "missing":
            result.problems.append(
                f"{entry.name} is recorded in the lockfile but its "
                "folder is gone")
        elif entry.status == "no-baseline":
            result.warnings.append(
                f"{entry.name} has no recorded file hashes "
                "(no-baseline) — reinstall or update to record one")
        elif entry.status == "unrecorded":
            result.warnings.append(
                f"{entry.name} has no lockfile entry (unrecorded) — "
                "nothing recorded to verify against")


def _verify_library_path(path: Path) -> VerifyPathResult:
    result = VerifyPathResult(path=str(path), kind="library")
    try:
        report = verify_library(path)
    except SkillpackError as exc:
        result.problems.append(str(exc))
        return result
    result.entries = report.entries
    result.file_count = sum(
        len(hash_skill_files(path / e.name))
        for e in report.entries if (path / e.name).is_dir())
    if not report.entries:
        result.warnings.append("no skills found in this directory")
    _entry_problems(result)
    return result


def _verify_name(name: str, target: Path) -> VerifyPathResult:
    result = VerifyPathResult(path=name, kind="name", name=name)
    try:
        report = verify_library(target, names=[name])
    except SkillpackError as exc:
        result.problems.append(
            f"{exc} (in {target})")
        return result
    result.entries = report.entries
    _entry_problems(result)
    return result


def _verify_skill_folder(path: Path) -> VerifyPathResult:
    result = VerifyPathResult(path=str(path), kind="skill",
                              name=path.name)
    if path.is_symlink():
        result.problems.append(
            "skill folder is a symlink — refusing to verify "
            "through it")
        return result
    validation = validate_skill(path)
    result.version = validation.version
    result.problems.extend(validation.errors)
    result.warnings.extend(validation.warnings)
    current = hash_skill_files(path)
    result.file_count = len(current)
    for rel in sorted(current):
        if (path / rel).is_symlink():
            result.warnings.append(
                f"symlinked file inside skill: {rel}")
    try:
        lock = read_lock(path.parent)
    except SkillpackError as exc:
        result.problems.append(str(exc))
        return result
    entry = lock.get(path.name)
    if entry is None:
        result.entries.append(VerifyEntry(name=path.name,
                                          status="unrecorded"))
    elif not entry.files:
        result.entries.append(VerifyEntry(
            name=path.name, status="no-baseline", source=entry.source))
    else:
        changed = sorted(rel for rel, digest in entry.files.items()
                         if rel in current and current[rel] != digest)
        removed = sorted(rel for rel in entry.files
                         if rel not in current)
        added = sorted(rel for rel in current if rel not in entry.files)
        result.entries.append(VerifyEntry(
            name=path.name,
            status="modified" if (changed or removed or added) else "ok",
            source=entry.source, changed=changed, added=added,
            removed=removed))
    _entry_problems(result)
    return result


def _is_junk(relative: PurePosixPath) -> bool:
    return any(part in _JUNK_DIRS for part in relative.parts) \
        or relative.name in _JUNK_FILES \
        or relative.suffix in {".pyc", ".pyo"}


class _ArchiveScan:
    """What one pass over a zip learned, problems included."""

    def __init__(self) -> None:
        self.problems: list[str] = []
        self.warnings: list[str] = []
        self.hashes: dict[str, str] = {}   # arcname -> sha256 of content
        self.contents: dict[str, bytes] = {}  # small identity files only
        self.file_count = 0
        self.names: set[str] = set()  # regular files seen, read or not


def _scan_archive(path: Path) -> _ArchiveScan | None:
    """Read every member of *path*; None when it is not a zip at all."""
    scan = _ArchiveScan()
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError):
        return None
    with zf:
        members = zf.infolist()
        if not members:
            scan.problems.append("archive is empty")
            return scan
        seen: set[str] = set()
        for member in members:
            name = member.filename
            if name in seen:
                scan.problems.append(f"duplicate entry in archive: {name!r}")
                continue
            seen.add(name)
            if (not name or name.startswith(("/", "\\"))
                    or _DRIVE_RE.match(name) or "\\" in name
                    or ".." in PurePosixPath(name).parts):
                scan.problems.append(f"unsafe path in archive: {name!r}")
                continue
            mode = member.external_attr >> 16
            if stat.S_IFMT(mode) and not member.is_dir() \
                    and not stat.S_ISREG(mode):
                kind = "symlink" if stat.S_ISLNK(mode) \
                    else "non-regular file"
                scan.problems.append(
                    f"refusing {kind} in archive: {name!r}")
                continue
            if member.is_dir():
                continue
            scan.file_count += 1
            scan.names.add(name)
            if _is_junk(PurePosixPath(name)):
                scan.warnings.append(
                    f"cache/junk file in archive (pack excludes "
                    f"these): {name}")
            try:
                data = zf.read(member)
            except (zipfile.BadZipFile, RuntimeError, zlib.error,
                    EOFError, OSError) as exc:
                scan.problems.append(
                    f"cannot read {name!r} — CRC mismatch or "
                    f"corrupt data ({exc})")
                continue
            scan.hashes[name] = hashlib.sha256(data).hexdigest()
            if PurePosixPath(name).name in {
                    "SKILL.md", MANIFEST_FILENAME, LOCK_FILENAME} \
                    and len(PurePosixPath(name).parts) <= 2:
                scan.contents[name] = data
    return scan


def _skill_identity(scan: _ArchiveScan, arcname: str,
                    folder: str) -> tuple[dict | None, list[str]]:
    """Parse an archived SKILL.md; return (fields, problems)."""
    data = scan.contents.get(arcname)
    if data is None:
        return None, []  # missing/unreadable already reported
    try:
        fields, _body = parse_frontmatter(data.decode("utf-8"))
    except (FrontmatterError, UnicodeDecodeError) as exc:
        return None, [f"invalid SKILL.md in archive ({arcname}): {exc}"]
    problems = []
    if fields.get("name") != folder:
        problems.append(
            f"SKILL.md name {fields.get('name')!r} does not match "
            f"archive folder {folder!r}")
    if not text_field(fields, "description").strip():
        problems.append(f"{arcname} declares no description")
    return fields, problems


def _verify_single_archive(path: Path, scan: _ArchiveScan,
                           result: VerifyPathResult) -> None:
    names = set(scan.names)
    top_files = sorted(n for n in names if "/" not in n)
    folders = sorted({PurePosixPath(n).parts[0]
                      for n in names if "/" in n})
    for name in top_files:
        result.problems.append(
            f"unexpected top-level file in archive: {name!r} "
            "(a skill archive holds exactly one skill folder)")
    if len(folders) != 1:
        result.problems.append(
            "archive must contain exactly one top-level skill "
            f"folder, found: {folders or 'none'}")
        return
    folder = folders[0]
    result.name = folder
    skill_md = f"{folder}/SKILL.md"
    if skill_md not in scan.names:
        result.problems.append(f"archive has no {skill_md}")
        return
    fields, problems = _skill_identity(scan, skill_md, folder)
    result.problems.extend(problems)
    if fields is not None:
        result.version = text_field(fields, "version") or None


def _parse_bundled_lock(scan: _ArchiveScan,
                        result: VerifyPathResult) -> dict[str, LockEntry]:
    data_raw = scan.contents.get(LOCK_FILENAME)
    if data_raw is None:
        return {}
    try:
        data = json.loads(data_raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        result.problems.append(
            f"bundled {LOCK_FILENAME} cannot be parsed")
        return {}
    if not isinstance(data, dict) \
            or not isinstance(data.get("skills"), list):
        result.problems.append(
            f"bundled {LOCK_FILENAME} has an unexpected shape")
        return {}
    entries: dict[str, LockEntry] = {}
    for item in data["skills"]:
        if not isinstance(item, dict) or not item.get("name") \
                or not item.get("source"):
            result.problems.append(
                f"bundled {LOCK_FILENAME} contains an entry "
                "without name/source")
            continue
        files = item.get("files")
        if files is not None and not (
                isinstance(files, dict)
                and all(isinstance(k, str) and isinstance(v, str)
                        for k, v in files.items())):
            result.problems.append(
                f"bundled {LOCK_FILENAME} contains a malformed "
                f"files record for {item['name']!r}")
            files = None
        entries[item["name"]] = LockEntry(
            name=item["name"], source=item["source"],
            version=item.get("version"),
            installed_at=item.get("installed_at"), files=files)
    return entries


def _verify_bundle(path: Path, scan: _ArchiveScan,
                   result: VerifyPathResult) -> None:
    names = set(scan.names)
    top_files = {n for n in names if "/" not in n}
    for name in sorted(top_files - {MANIFEST_FILENAME, LOCK_FILENAME}):
        result.problems.append(
            f"unexpected top-level file in bundle: {name!r}")
    manifest: dict = {}
    try:
        parsed = json.loads(
            scan.contents[MANIFEST_FILENAME].decode("utf-8"))
        if isinstance(parsed, dict):
            manifest = parsed
    except (KeyError, UnicodeDecodeError, json.JSONDecodeError):
        result.problems.append(
            f"{MANIFEST_FILENAME} manifest cannot be parsed")
    if manifest:
        if manifest.get("kind") != "skillpack-bundle" \
                or manifest.get("format") != BUNDLE_FORMAT:
            result.problems.append(
                f"{MANIFEST_FILENAME} is not a skillpack bundle "
                "manifest")
        if not isinstance(manifest.get("skills"), list) \
                or not manifest["skills"]:
            result.problems.append(
                f"{MANIFEST_FILENAME} lists no skills")
    skills: list[dict] = []
    seen: set[str] = set()
    for item in manifest.get("skills") or []:
        if not isinstance(item, dict) or not item.get("name"):
            result.problems.append(
                f"{MANIFEST_FILENAME} lists a skill without a name")
            continue
        name = item["name"]
        if PurePosixPath(name).name != name or name in {".", ".."}:
            result.problems.append(
                f"unsafe skill name in manifest: {name!r}")
            continue
        if name in seen:
            result.problems.append(
                f"{MANIFEST_FILENAME} lists {name!r} twice")
            continue
        seen.add(name)
        skills.append(item)
    manifest_names = {s["name"] for s in skills}
    folders = {PurePosixPath(n).parts[0] for n in names if "/" in n}
    for name in sorted(manifest_names - folders):
        result.problems.append(
            f"manifest lists {name!r} but the bundle has no "
            f"{name}/ folder")
    for name in sorted(folders - manifest_names):
        result.problems.append(
            f"bundle folder {name!r} is not listed in the manifest")
    lock_present = LOCK_FILENAME in names
    if manifest and bool(manifest.get("lockfile")) != lock_present:
        result.problems.append(
            "bundle manifest disagrees about the lockfile "
            f"(manifest says lockfile={bool(manifest.get('lockfile'))}, "
            f"archive {'has' if lock_present else 'has no'} "
            f"{LOCK_FILENAME})")
    lock = _parse_bundled_lock(scan, result) if lock_present else {}
    for name in sorted(set(lock) - manifest_names):
        result.problems.append(
            f"bundled lockfile records {name!r}, which is not in "
            "the manifest")
    if not lock_present:
        result.warnings.append(
            "bundle carries no lockfile — recorded file hashes "
            "cannot be checked")
    for item in skills:
        name = item["name"]
        skill_md = f"{name}/SKILL.md"
        if name in folders and skill_md not in names:
            result.problems.append(f"bundle skill {name!r} has no SKILL.md")
            continue
        fields, problems = _skill_identity(scan, skill_md, name)
        result.problems.extend(problems)
        if fields is not None:
            declared = text_field(fields, "version") or None
            recorded = item.get("version") or None
            if declared and recorded and declared != recorded:
                result.problems.append(
                    f"{name} declares version {declared} but the "
                    f"manifest records {recorded}")
            elif recorded and not declared:
                result.warnings.append(
                    f"{name} declares no version but the manifest "
                    f"records {recorded}")
        entry = lock.get(name)
        if not lock_present:
            result.entries.append(VerifyEntry(name=name,
                                              status="unrecorded"))
            continue
        if entry is None:
            result.entries.append(VerifyEntry(name=name,
                                              status="unrecorded"))
            continue
        if item.get("source") and entry.source != item["source"]:
            result.warnings.append(
                f"{name} source differs between manifest "
                f"({item['source']}) and bundled lockfile "
                f"({entry.source})")
        if not entry.files:
            result.entries.append(VerifyEntry(
                name=name, status="no-baseline", source=entry.source))
            continue
        prefix = f"{name}/"
        current = {
            arc[len(prefix):]: digest
            for arc, digest in scan.hashes.items()
            if arc.startswith(prefix)
            and not _is_junk(PurePosixPath(arc[len(prefix):]))}
        changed = sorted(rel for rel, digest in entry.files.items()
                         if rel in current and current[rel] != digest)
        removed = sorted(rel for rel in entry.files
                         if rel not in current)
        added = sorted(rel for rel in current if rel not in entry.files)
        result.entries.append(VerifyEntry(
            name=name,
            status="modified" if (changed or removed or added) else "ok",
            source=entry.source, changed=changed, added=added,
            removed=removed))
    if lock_present:
        _entry_problems(result)


def _verify_archive_path(path: Path) -> VerifyPathResult:
    result = VerifyPathResult(path=str(path), kind="archive")
    try:
        result.sha256 = archive_sha256(path)
    except OSError as exc:
        result.problems.append(f"cannot read archive: {exc}")
        return result
    scan = _scan_archive(path)
    if scan is None:
        result.problems.append(
            "not a readable zip archive (truncated or not a "
            ".skillpack.zip / bundle at all)")
        return result
    result.file_count = scan.file_count
    result.problems.extend(scan.problems)
    result.warnings.extend(scan.warnings)
    if MANIFEST_FILENAME in scan.names:
        result.kind = "bundle"
        _verify_bundle(path, scan, result)
    else:
        _verify_single_archive(path, scan, result)
    return result


def _looks_like_zip(path: Path) -> bool:
    if path.suffix.lower() == ".zip":
        return True
    try:
        with open(path, "rb") as fh:
            return fh.read(4) in {b"PK\x03\x04", b"PK\x05\x06",
                                  b"PK\x07\x08"}
    except OSError:
        return False


def verify_paths(
    paths: list[str | Path],
    target: str | Path | None = None,
    strict: bool = False,
) -> VerifyPathsReport:
    """Verify each of *paths* read-only; see the module docstring.

    Existing paths win over the bare-name reading. A bare name is
    looked up in *target* (default: the configured skills
    directory); a path-like argument that does not exist is a
    ``missing`` problem, never silently skipped. Duplicate
    arguments are checked once, in the order given. One bad path
    never stops the rest of the batch.
    """
    if target is None:
        from .config import default_skills_dir
        target_path = Path(default_skills_dir()).expanduser()
    else:
        target_path = Path(target).expanduser()
    wanted: list[str] = []
    for value in paths:
        text = str(value)
        if text not in wanted:
            wanted.append(text)
    results: list[VerifyPathResult] = []
    for text in wanted:
        path = Path(text).expanduser()
        if path.is_symlink() or path.exists():
            if path.is_symlink() and not path.exists():
                broken = VerifyPathResult(path=text, kind="missing")
                broken.problems.append("broken symlink")
                results.append(broken)
            elif path.is_dir():
                if (path / "SKILL.md").is_file():
                    results.append(_verify_skill_folder(path))
                elif path.is_symlink():
                    linked = VerifyPathResult(path=text, kind="library")
                    linked.problems.append(
                        "library directory is a symlink — refusing "
                        "to verify through it")
                    results.append(linked)
                else:
                    results.append(_verify_library_path(path))
            elif _looks_like_zip(path):
                results.append(_verify_archive_path(path))
            else:
                other = VerifyPathResult(path=text, kind="file")
                other.problems.append(
                    "not a skill folder, library directory, or "
                    ".zip archive — nothing to verify")
                results.append(other)
        elif is_bare_name(text):
            results.append(_verify_name(text, target_path))
        else:
            missing = VerifyPathResult(path=text, kind="missing")
            missing.problems.append("path does not exist")
            results.append(missing)
    return VerifyPathsReport(results=results, strict=strict)
