"""Compare two skills file by file: what changed between versions?

``pack``/``inspect`` tell you what one archive contains; ``diff`` answers
the question you ask before installing an update or accepting a shared
skill: *what is different from the copy I already have?*  Each side may
be a skill folder or a ``.skillpack.zip`` archive made by ``pack`` (the
archive's single top-level folder is stripped, so a folder and its own
archive compare identical).  Files are reported as added, removed, or
changed; text files get a bounded unified diff, binary files are
reported by size and SHA-256, and changes to the ``SKILL.md``
frontmatter ``name``/``version``/``description`` are called out
separately so a version bump or a rewritten routing description is
visible at a glance.  Caches and VCS folders are ignored, exactly as
``pack`` ignores them, so they never show up as phantom changes.
"""

from __future__ import annotations

import difflib
import hashlib
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .core import SkillpackError
from .frontmatter import FrontmatterError, parse_frontmatter
from .validate import SKILL_FILENAME

#: Default cap on unified-diff lines shown per file.  A diff is for
#: reviewing a change, not for dumping a whole rewritten file into a
#: terminal (or a JSON report); anything past the cap is counted in a
#: truncation marker instead.
MAX_DIFF_LINES = 200

#: Frontmatter fields called out separately, in report order.  These
#: are the skill's identity: its name, its release, and the description
#: tools match against.
_FRONTMATTER_FIELDS = ("name", "version", "description")

# Same exclusions as pack.py/bundle.py: caches and VCS metadata are not
# part of a skill and must not register as differences.
_EXCLUDED_DIRS = {"__pycache__", ".git", ".hg", ".svn", ".pytest_cache"}
_EXCLUDED_FILES = {".DS_Store"}


def _is_diffable(relative: PurePosixPath) -> bool:
    if any(part in _EXCLUDED_DIRS for part in relative.parts):
        return False
    if relative.name in _EXCLUDED_FILES:
        return False
    return PurePosixPath(relative.name).suffix not in {".pyc", ".pyo"}


@dataclass(frozen=True)
class FileDiff:
    """One added, removed, or changed file.

    ``status`` is ``"added"`` (only in the right skill), ``"removed"``
    (only in the left), or ``"changed"`` (in both, bytes differ).
    Sizes and SHA-256 digests are ``None`` on the side where the file
    does not exist.  ``diff`` holds a bounded unified diff for text
    files and is ``None`` for binary files (``binary`` is true), whose
    change is described by size and hash alone.  ``diff_truncated`` is
    true when the diff hit the line cap.
    """

    path: str
    status: str
    left_size: int | None
    right_size: int | None
    left_sha256: str | None
    right_sha256: str | None
    binary: bool
    diff: str | None = None
    diff_truncated: bool = False

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "status": self.status,
            "left_size": self.left_size,
            "right_size": self.right_size,
            "left_sha256": self.left_sha256,
            "right_sha256": self.right_sha256,
            "binary": self.binary,
            "diff": self.diff,
            "diff_truncated": self.diff_truncated,
        }


@dataclass(frozen=True)
class FrontmatterChange:
    """One ``SKILL.md`` frontmatter field whose value differs.

    A value is ``None`` when the field (or a parseable ``SKILL.md``) is
    absent on that side.
    """

    field: str
    left: str | None
    right: str | None

    def to_dict(self) -> dict:
        return {"field": self.field, "left": self.left, "right": self.right}


@dataclass(frozen=True)
class DiffResult:
    """The outcome of comparing two skills with :func:`diff_skills`."""

    left: Path
    right: Path
    files: tuple[FileDiff, ...]
    unchanged: tuple[str, ...]
    frontmatter_changes: tuple[FrontmatterChange, ...]
    left_frontmatter_error: str | None = None
    right_frontmatter_error: str | None = None

    @property
    def identical(self) -> bool:
        return not self.files

    @property
    def added(self) -> tuple[FileDiff, ...]:
        return tuple(f for f in self.files if f.status == "added")

    @property
    def removed(self) -> tuple[FileDiff, ...]:
        return tuple(f for f in self.files if f.status == "removed")

    @property
    def changed(self) -> tuple[FileDiff, ...]:
        return tuple(f for f in self.files if f.status == "changed")

    def to_dict(self) -> dict:
        return {
            "left": str(self.left),
            "right": str(self.right),
            "identical": self.identical,
            "summary": {
                "added": len(self.added),
                "removed": len(self.removed),
                "changed": len(self.changed),
                "unchanged": len(self.unchanged),
            },
            "frontmatter_changes": [
                change.to_dict() for change in self.frontmatter_changes
            ],
            "left_frontmatter_error": self.left_frontmatter_error,
            "right_frontmatter_error": self.right_frontmatter_error,
            "files": [file.to_dict() for file in self.files],
            "unchanged": list(self.unchanged),
        }


def _read_folder(folder: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for path in sorted(folder.rglob("*")):
        relative = PurePosixPath(path.relative_to(folder).as_posix())
        if not _is_diffable(relative):
            continue
        if path.is_symlink():
            raise SkillpackError(
                f"refusing to diff symlinked path in {folder}: {relative} "
                "— replace the link with a real file first")
        if path.is_file():
            files[relative.as_posix()] = path.read_bytes()
    return files


def _read_archive(archive: Path) -> dict[str, bytes]:
    try:
        zf = zipfile.ZipFile(archive)
    except zipfile.BadZipFile as exc:
        raise SkillpackError(f"not a zip archive: {archive}") from exc
    with zf:
        members = [m for m in zf.infolist() if not m.is_dir()]
        names: list[str] = []
        for member in members:
            name = member.filename
            parts = PurePosixPath(name).parts
            if (PurePosixPath(name).is_absolute() or ".." in parts
                    or "\\" in name):
                raise SkillpackError(
                    f"unsafe path in archive {archive}: {name!r}")
            # Unix symlink entries carry the link target as content;
            # diffing that as if it were a file would misreport it.
            if (member.external_attr >> 16) & 0o170000 == 0o120000:
                raise SkillpackError(
                    f"symlink in archive {archive}: {name!r} "
                    "— refusing to diff it")
            names.append(name)
        if len(set(names)) != len(names):
            raise SkillpackError(
                f"duplicate entries in archive: {archive}")
        # Archives made by `pack` wrap the skill in one top-level
        # folder; strip it so folder-vs-archive compares like with
        # like.  A zip with files at the root is taken as-is, but
        # several top-level folders is not one skill.
        top_levels = {PurePosixPath(n).parts[0] for n in names
                      if len(PurePosixPath(n).parts) > 1}
        has_root_files = any(len(PurePosixPath(n).parts) == 1 for n in names)
        strip = ""
        if top_levels and not has_root_files:
            if len(top_levels) != 1:
                raise SkillpackError(
                    "archive must contain exactly one top-level skill "
                    f"folder, found: {sorted(top_levels)} in {archive}")
            strip = top_levels.pop() + "/"
        files: dict[str, bytes] = {}
        for member in members:
            relative = PurePosixPath(member.filename[len(strip):])
            if _is_diffable(relative):
                files[relative.as_posix()] = zf.read(member.filename)
        return files


def _read_skill(source: str | Path) -> tuple[Path, dict[str, bytes]]:
    path = Path(source).expanduser()
    if path.is_dir():
        return path, _read_folder(path)
    if path.is_file():
        if path.suffix != ".zip":
            raise SkillpackError(
                f"{path} is a file but not a .zip archive — diff takes "
                "skill folders or .skillpack.zip archives")
        return path, _read_archive(path)
    raise SkillpackError(f"no such skill folder or archive: {path}")


def _decode(data: bytes | None) -> str | None:
    """Return *data* as text, or ``None`` if it looks binary."""
    if data is None:
        return None
    if b"\x00" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _unified_diff(path: str, status: str, left: str | None,
                  right: str | None, max_lines: int) -> tuple[str, bool]:
    fromfile = "/dev/null" if status == "added" else f"a/{path}"
    tofile = "/dev/null" if status == "removed" else f"b/{path}"
    lines = list(difflib.unified_diff(
        (left or "").splitlines(), (right or "").splitlines(),
        fromfile=fromfile, tofile=tofile, lineterm=""))
    truncated = len(lines) > max_lines
    if truncated:
        hidden = len(lines) - max_lines
        lines = lines[:max_lines] + [
            f"... diff truncated ({hidden} more line(s) not shown)"]
    return "\n".join(lines), truncated


def _frontmatter(files: dict[str, bytes]) -> tuple[dict[str, str | None],
                                                    str | None]:
    """Identity fields from ``SKILL.md``, plus a parse error if any."""
    data = files.get(SKILL_FILENAME)
    if data is None:
        return {field: None for field in _FRONTMATTER_FIELDS}, None
    text = _decode(data)
    if text is None:
        return ({field: None for field in _FRONTMATTER_FIELDS},
                f"{SKILL_FILENAME} is not UTF-8 text")
    try:
        fields, _body = parse_frontmatter(text)
    except FrontmatterError as exc:
        return {field: None for field in _FRONTMATTER_FIELDS}, str(exc)
    def _value(field: str) -> str | None:
        value = fields.get(field)
        if isinstance(value, list):
            # A list where a scalar belongs still diffs readably
            # instead of crashing the report; validate flags the shape.
            return ", ".join(value) or None
        return value or None

    return ({field: _value(field) for field in _FRONTMATTER_FIELDS}, None)


def diff_skills(left: str | Path, right: str | Path,
                max_diff_lines: int = MAX_DIFF_LINES) -> DiffResult:
    """Compare two skills file by file and return a :class:`DiffResult`.

    Each side is a skill folder or a ``.skillpack.zip`` archive (a
    plain ``.zip`` with the same shape works too).  Neither side has to
    be a *valid* skill — a missing or broken ``SKILL.md`` is itself a
    difference worth reporting — but both must exist, archives must be
    safe single-skill zips, and symlinks are refused rather than
    followed.  Text files (UTF-8, no NUL bytes) carry a unified diff
    capped at *max_diff_lines* lines; binary files are reported by
    size and SHA-256 only.
    """
    if max_diff_lines < 1:
        raise SkillpackError("max_diff_lines must be at least 1")
    left_path, left_files = _read_skill(left)
    right_path, right_files = _read_skill(right)

    files: list[FileDiff] = []
    unchanged: list[str] = []
    for path in sorted(set(left_files) | set(right_files)):
        left_data = left_files.get(path)
        right_data = right_files.get(path)
        if left_data == right_data:
            unchanged.append(path)
            continue
        if left_data is None:
            status = "added"
        elif right_data is None:
            status = "removed"
        else:
            status = "changed"
        left_text = _decode(left_data)
        right_text = _decode(right_data)
        # A file is binary if either present side is not text, so a
        # text file replaced by binary data is never diffed as text.
        binary = ((left_data is not None and left_text is None)
                  or (right_data is not None and right_text is None))
        diff = None
        truncated = False
        if not binary:
            diff, truncated = _unified_diff(
                path, status, left_text, right_text, max_diff_lines)
        files.append(FileDiff(
            path=path,
            status=status,
            left_size=len(left_data) if left_data is not None else None,
            right_size=len(right_data) if right_data is not None else None,
            left_sha256=(hashlib.sha256(left_data).hexdigest()
                         if left_data is not None else None),
            right_sha256=(hashlib.sha256(right_data).hexdigest()
                          if right_data is not None else None),
            binary=binary,
            diff=diff,
            diff_truncated=truncated,
        ))

    left_fields, left_error = _frontmatter(left_files)
    right_fields, right_error = _frontmatter(right_files)
    frontmatter_changes = tuple(
        FrontmatterChange(field, left_fields[field], right_fields[field])
        for field in _FRONTMATTER_FIELDS
        if left_fields[field] != right_fields[field]
    )
    return DiffResult(
        left=left_path,
        right=right_path,
        files=tuple(files),
        unchanged=tuple(unchanged),
        frontmatter_changes=frontmatter_changes,
        left_frontmatter_error=left_error,
        right_frontmatter_error=right_error,
    )
