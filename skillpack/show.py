"""Show one installed skill in detail.

``list`` names every skill in a directory, ``stats`` measures the
whole library, and ``inspect`` shows what an archive contains;
``show`` is the close look at a single installed skill — its
description, version, author, and tags, where it was installed from (the
lockfile record), whether it currently validates, how big it is,
which supporting files it carries, and optionally the instruction
body itself. Read-only: nothing is written and nothing is fetched.

An invalid skill is still shown, with its validation errors and
warnings attached — inspecting a broken install is exactly when the
detail is needed. What is refused, mirroring ``remove``/``rename``,
is anything that is not plainly an installed skill: a path instead
of a plain folder name, a symlink, a missing folder, or a folder
without a ``SKILL.md``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .core import DEFAULT_SKILLS_DIR, SkillpackError
from .frontmatter import FrontmatterError, parse_frontmatter, text_field
from .lockfile import LockEntry, read_lock
from .stats import _IGNORED_DIRS, _IGNORED_FILES
from .validate import SKILL_FILENAME, validate_skill


@dataclass
class SkillFile:
    """One file inside a skill folder, path relative to the folder."""

    path: str
    bytes: int

    def to_dict(self) -> dict:
        return {"path": self.path, "bytes": self.bytes}


def _list_files(folder: Path) -> list[SkillFile]:
    """Every file under *folder*, sorted by relative path.

    Caches and VCS state are excluded with the same rules as
    ``stats``/``pack`` (imported from :mod:`skillpack.stats`), so the
    listing, the file count, and the total size always agree.
    Symlinked directories are not followed, so a link loop cannot
    hang the walk; a symlinked file counts at its own link size.
    """
    found: list[SkillFile] = []
    for dirpath, dirnames, filenames in os.walk(folder, followlinks=False):
        dirnames[:] = [d for d in dirnames if d not in _IGNORED_DIRS]
        for name in filenames:
            if name in _IGNORED_FILES or name.endswith(".pyc"):
                continue
            full = Path(dirpath) / name
            try:
                size = full.lstat().st_size
            except OSError:
                size = 0  # vanished mid-walk; list the file, not its size
            found.append(SkillFile(
                path=full.relative_to(folder).as_posix(), bytes=size))
    found.sort(key=lambda f: f.path)
    return found


@dataclass
class SkillDetail:
    """Everything :func:`show_skill` found about one installed skill."""

    name: str
    path: Path
    description: str | None
    version: str | None
    author: str | None
    tags: list[str]
    # The frontmatter `name:` as declared, which validation requires
    # to match the folder name; kept separate so a mismatch is visible
    # instead of silently relabelling the skill.
    frontmatter_name: str | None
    fields: dict[str, str | list[str]]
    ok: bool
    errors: list[str]
    warnings: list[str]
    # The lockfile record, or None when the skill was never recorded
    # (installed by hand, or before the lockfile existed).
    lock_entry: LockEntry | None
    files: list[SkillFile]
    skill_md_lines: int
    skill_md_words: int
    # SKILL.md after the frontmatter block. When the frontmatter does
    # not parse there is no body to split out, so this is the whole
    # file text — the broken content is what needs inspecting.
    body: str = ""

    @property
    def recorded(self) -> bool:
        return self.lock_entry is not None

    @property
    def source(self) -> str | None:
        return self.lock_entry.source if self.lock_entry else None

    @property
    def installed_version(self) -> str | None:
        """Version declared at install time (may differ from current)."""
        return self.lock_entry.version if self.lock_entry else None

    @property
    def installed_at(self) -> str | None:
        return self.lock_entry.installed_at if self.lock_entry else None

    @property
    def pinned(self) -> bool:
        """True when pinned against updates (`skillpack pin`)."""
        return bool(self.lock_entry and self.lock_entry.pinned)

    @property
    def pinned_version(self) -> str | None:
        """Version the pin holds (legacy pins: recorded version)."""
        return (self.lock_entry.effective_pinned_version
                if self.lock_entry else None)

    @property
    def pinned_at(self) -> str | None:
        return self.lock_entry.pinned_at if self.lock_entry else None

    @property
    def pin_drifted(self) -> bool:
        """Pinned, but the recorded version moved off the pin."""
        return bool(self.lock_entry and self.lock_entry.pin_drifted)

    @property
    def file_count(self) -> int:
        return len(self.files)

    @property
    def supporting_files(self) -> int:
        """Files besides SKILL.md (templates, examples, scripts...)."""
        return max(0, len(self.files) - 1)

    @property
    def bytes(self) -> int:
        return sum(f.bytes for f in self.files)

    def to_dict(self, include_files: bool = False,
                include_body: bool = False) -> dict:
        """JSON-ready report; file list and body only when asked for."""
        report = {
            "name": self.name,
            "path": str(self.path),
            "description": self.description,
            "version": self.version,
            "author": self.author,
            "tags": list(self.tags),
            "frontmatter_name": self.frontmatter_name,
            "fields": dict(self.fields),
            "recorded": self.recorded,
            "source": self.source,
            "installed_version": self.installed_version,
            "installed_at": self.installed_at,
            "pinned": self.pinned,
            "pinned_version": self.pinned_version,
            "pinned_at": self.pinned_at,
            "pin_drifted": self.pin_drifted,
            "ok": self.ok,
            "errors": list(self.errors),
            "warnings": list(self.warnings),
            "file_count": self.file_count,
            "supporting_files": self.supporting_files,
            "bytes": self.bytes,
            "skill_md_lines": self.skill_md_lines,
            "skill_md_words": self.skill_md_words,
        }
        if include_files:
            report["files"] = [f.to_dict() for f in self.files]
        if include_body:
            report["body"] = self.body
        return report


def show_skill(
    name: str,
    target_dir: str | Path = DEFAULT_SKILLS_DIR,
) -> SkillDetail:
    """Inspect the installed skill *name* inside *target_dir*.

    *name* must be a plain folder name directly inside *target_dir*
    (no paths or traversal), the folder must exist, must not be a
    symlink, and must contain a ``SKILL.md``; anything else raises
    :class:`SkillpackError`, mirroring ``remove_skill`` and
    ``rename_skill``. A skill whose frontmatter is broken or invalid
    is not refused — it is returned with ``ok`` false and its
    validation errors/warnings attached.
    """
    if not name or name in {".", ".."} or Path(name).name != name:
        raise SkillpackError(
            f"{name!r} is not a skill name — pass the folder name of an "
            "installed skill, not a path")
    root = Path(target_dir).expanduser()
    folder = root / name
    if folder.is_symlink():
        raise SkillpackError(
            f"{folder} is a symlink — refusing to show through a link; "
            "inspect the target it points at directly")
    if not folder.is_dir():
        raise SkillpackError(f"no installed skill {name!r} in {root}")
    skill_file = folder / SKILL_FILENAME
    if not skill_file.is_file():
        raise SkillpackError(
            f"{folder} has no {SKILL_FILENAME} — refusing to show a "
            "folder that is not a skill")

    result = validate_skill(folder)
    try:
        text = skill_file.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise SkillpackError(f"cannot read {skill_file}: {exc}") from exc
    try:
        _fields, body = parse_frontmatter(text)
    except FrontmatterError:
        body = text

    # validate_skill only surfaces a description that passes its
    # length check; show the declared one even when it is too short,
    # since the error next to it explains the problem.
    description = result.description or \
        text_field(result.fields, "description").strip() or None
    return SkillDetail(
        name=name,
        path=folder,
        description=description,
        version=result.version,
        author=result.author,
        tags=list(result.tags),
        frontmatter_name=result.name,
        fields=dict(result.fields),
        ok=result.ok,
        errors=list(result.errors),
        warnings=list(result.warnings),
        lock_entry=read_lock(root).get(name),
        files=_list_files(folder),
        skill_md_lines=len(text.splitlines()),
        skill_md_words=len(text.split()),
        body=body,
    )
