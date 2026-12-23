"""Generate a README for a skill, or for every skill in a library.

``index`` renders a whole library as one Markdown table and
``catalog`` as one HTML page; ``readme`` renders the per-skill
document a visitor to a skill folder expects to find: title and
description from the ``SKILL.md`` frontmatter, version/author/tags
when declared, a generic install/usage hint, and a listing of the
skill's files with sizes. ``PATH`` is either one skill folder
(it contains ``SKILL.md``) or a library directory whose immediate
subfolders containing ``SKILL.md`` are the skills; hidden folders
and folders without ``SKILL.md`` are not skills and are skipped.

Output is deterministic: skills and files sort by name, no
timestamp and no local directory path is embedded, and the
generated ``README.md`` never lists itself, so regenerating an
unchanged skill produces the identical file. Every piece of user
content (name, description, author, tags, validation messages,
file paths) is escaped or sanitised for Markdown, so frontmatter
cannot smuggle in headings, links, or HTML of its own. Caches and
VCS state are excluded from the file listing with the same rules
as ``show``/``stats``/``pack``.

An invalid skill still gets a README — a broken skill is exactly
the one whose folder needs explaining — with a prominent
Validation section listing its errors; the CLI then exits 1 (see
:func:`skillpack.cli._cmd_readme`). Writing never overwrites an
existing ``README.md`` unless forced, and never writes through a
symlinked ``README.md`` or into a symlinked library subfolder.
"""

from __future__ import annotations

import os
import shlex
from dataclasses import dataclass, field
from pathlib import Path

from .core import SkillpackError
from .frontmatter import text_field
from .show import SkillFile, _list_files
from .validate import SKILL_FILENAME, validate_skill

README_FILENAME = "README.md"

# Extra junk the show/stats listing does not know about but prune
# does: tool caches and OS/bytecode litter are not skill content.
_EXTRA_JUNK_DIRS = {".mypy_cache", ".ruff_cache"}
_EXTRA_JUNK_FILES = {"Thumbs.db"}


def _inline(value: object) -> str:
    """Escape one piece of user content for inline Markdown.

    Newlines collapse to spaces (a value can never start a heading
    or list of its own) and the characters that open emphasis,
    code, links, or raw HTML are backslash-escaped.
    """
    text = " ".join(str(value).splitlines()).strip()
    text = text.replace("\\", "\\\\")
    for char in ("`", "*", "_", "[", "]", "<", ">"):
        text = text.replace(char, "\\" + char)
    return text


def _code_span(value: object) -> str:
    """One user value as a Markdown code span.

    Code-span content is literal except for backticks, which would
    end the span, so they (and newlines) are removed rather than
    escaped — a backslash inside a code span renders as itself.
    """
    text = " ".join(str(value).splitlines()).replace("`", "").strip()
    return f"`{text}`"


def _bytes(size: int) -> str:
    return f"{size:,} byte" + ("" if size == 1 else "s")


def _skill_files(folder: Path) -> list[SkillFile]:
    """The skill's files for the listing, caches excluded.

    Reuses ``show``'s walk (same exclusions as ``stats``/``pack``),
    then drops the generated ``README.md`` itself — listing it
    would make regeneration diff against its own previous size —
    plus the extra cache junk ``prune`` knows about.
    """
    files = []
    for entry in _list_files(folder):
        parts = entry.path.split("/")
        if entry.path == README_FILENAME:
            continue
        if any(part in _EXTRA_JUNK_DIRS for part in parts[:-1]):
            continue
        if parts[-1] in _EXTRA_JUNK_FILES or entry.path.endswith(".pyo"):
            continue
        files.append(entry)
    return files


@dataclass
class SkillReadme:
    """One skill's generated README and what happened to it."""

    name: str
    path: Path
    description: str | None = None
    version: str | None = None
    author: str | None = None
    tags: list[str] = field(default_factory=list)
    ok: bool = True
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    files: list[SkillFile] = field(default_factory=list)
    markdown: str = ""
    # "generated" until a write is attempted, then "written" or
    # "skipped" (with the reason: existing README, symlink, ...).
    status: str = "generated"
    reason: str | None = None
    # True for a symlinked library subfolder: read for the preview,
    # never written into (the link may point outside the library).
    symlinked: bool = False

    @property
    def readme_path(self) -> Path:
        return self.path / README_FILENAME

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "path": str(self.path),
            "readme": str(self.readme_path),
            "status": self.status,
            "reason": self.reason,
            "ok": self.ok,
            "errors": list(self.errors),
            "warnings": list(self.warnings),
            "description": self.description,
            "version": self.version,
            "author": self.author,
            "tags": list(self.tags),
            "file_count": len(self.files),
            "files": [entry.to_dict() for entry in self.files],
        }

    def to_markdown(self) -> str:
        """The generated README text (also ``self.markdown``)."""
        return self.markdown


@dataclass
class ReadmeReport:
    """READMEs generated for one skill or a whole library."""

    path: Path
    kind: str  # "skill" or "library"
    skills: list[SkillReadme] = field(default_factory=list)

    @property
    def summary(self) -> dict:
        return {
            "skills": len(self.skills),
            "valid": sum(1 for s in self.skills if s.ok),
            "invalid": sum(1 for s in self.skills if not s.ok),
            "written": sum(1 for s in self.skills
                           if s.status == "written"),
            "skipped": sum(1 for s in self.skills
                           if s.status == "skipped"),
        }

    def to_dict(self) -> dict:
        return {
            "path": str(self.path),
            "kind": self.kind,
            "summary": self.summary,
            "skills": [skill.to_dict() for skill in self.skills],
        }


def _render(skill: SkillReadme) -> str:
    """Render one skill's README from its collected facts."""
    lines = [f"# {_inline(skill.name)}", ""]
    if skill.description:
        lines += [_inline(skill.description), ""]
    else:
        lines += ["_No description declared in `SKILL.md`._", ""]

    details = []
    if skill.version:
        details.append(f"- **Version:** {_inline(skill.version)}")
    if skill.author:
        details.append(f"- **Author:** {_inline(skill.author)}")
    if skill.tags:
        details.append("- **Tags:** "
                       + ", ".join(_code_span(tag) for tag in skill.tags))
    if details:
        lines += ["## Details", "", *details, ""]

    if not skill.ok:
        lines += [
            "## Validation",
            "",
            "**Warning:** this skill does not currently pass "
            "`skillpack validate`:",
            "",
        ]
        lines += [f"- {_inline(error)}" for error in skill.errors]
        lines.append("")

    folder = shlex.quote(f"./{skill.path.name}")
    lines += [
        "## Usage",
        "",
        "Install the skill folder with skillpack (or copy it into "
        "your assistant's skills directory), then ask your AI "
        f"assistant to use the {_code_span(skill.name)} skill:",
        "",
        "```bash",
        f"skillpack install {folder}",
        f"skillpack validate {folder}",
        "```",
        "",
        "## Files",
        "",
    ]
    for entry in skill.files:
        note = " (skill instructions)" \
            if entry.path == SKILL_FILENAME else ""
        lines.append(f"- {_code_span(entry.path)} — "
                     f"{_bytes(entry.bytes)}{note}")
    lines += [
        "",
        "---",
        "",
        "_Generated by `skillpack readme` from `SKILL.md` "
        "frontmatter — regenerate with "
        "`skillpack readme <skill-folder> --write --force`._",
        "",
    ]
    return "\n".join(lines)


def _build_one(folder: Path, symlinked: bool = False) -> SkillReadme:
    result = validate_skill(folder)
    # Like show: surface the declared description even when it is
    # too short to pass validation; the Validation section next to
    # it explains the problem. Unparseable frontmatter declares
    # nothing, so the folder name and a placeholder stand in.
    description = result.description or \
        text_field(result.fields, "description").strip() or None
    skill = SkillReadme(
        name=result.name or folder.name,
        path=folder,
        description=description,
        version=result.version,
        author=result.author,
        tags=list(result.tags),
        ok=result.ok,
        errors=list(result.errors),
        warnings=list(result.warnings),
        files=_skill_files(folder),
        symlinked=symlinked,
    )
    skill.markdown = _render(skill)
    return skill


def build_readme(path: str | Path) -> ReadmeReport:
    """Generate READMEs for the skill or library at *path*.

    A folder containing ``SKILL.md`` is one skill; anything else
    is treated as a library whose immediate, non-hidden subfolders
    containing ``SKILL.md`` are its skills, sorted by name.
    Nothing is written. Invalid skills are included with their
    validation errors (rendered as a Validation section), never
    dropped or fatal. A missing path, a path that is not a
    directory, or a library with no skill folders raises
    :class:`~skillpack.core.SkillpackError`.
    """
    root = Path(path).expanduser()
    if not root.is_dir():
        raise SkillpackError(f"not a directory: {root}")
    if (root / SKILL_FILENAME).is_file():
        return ReadmeReport(path=root, kind="skill",
                            skills=[_build_one(root)])
    skills = [
        _build_one(child, symlinked=child.is_symlink())
        for child in sorted(root.iterdir(), key=lambda p: p.name)
        if not child.name.startswith(".")
        and child.is_dir()
        and (child / SKILL_FILENAME).is_file()
    ]
    if not skills:
        raise SkillpackError(
            f"no {SKILL_FILENAME} in {root} and no skill folders "
            "inside it — pass a skill folder or a library directory")
    skills.sort(key=lambda s: (s.name.casefold(), s.name, s.path.name))
    return ReadmeReport(path=root, kind="library", skills=skills)


def render_skill_readme(folder: str | Path) -> str:
    """The generated README Markdown for the one skill at *folder*."""
    root = Path(folder).expanduser()
    if not root.is_dir():
        raise SkillpackError(f"not a directory: {root}")
    if not (root / SKILL_FILENAME).is_file():
        raise SkillpackError(
            f"{root} has no {SKILL_FILENAME} — not a skill folder")
    return _build_one(root).markdown


def write_readme(path: str | Path, force: bool = False) -> ReadmeReport:
    """Generate READMEs for *path* and write each ``README.md``.

    An existing ``README.md`` is left untouched and reported
    ``skipped`` unless *force* is true; a symlinked ``README.md``,
    a directory named ``README.md``, and a symlinked library
    subfolder are always skipped rather than written through.
    One skill's skip or write failure never stops the rest.
    Returns the report with each skill's status and reason.
    """
    report = build_readme(path)
    for skill in report.skills:
        destination = skill.readme_path
        if skill.symlinked:
            skill.status = "skipped"
            skill.reason = ("skill folder is a symlink — refusing "
                            "to write through a link")
        elif destination.is_symlink():
            skill.status = "skipped"
            skill.reason = (f"{README_FILENAME} is a symlink — "
                            "refusing to write through a link")
        elif destination.is_dir():
            skill.status = "skipped"
            skill.reason = f"{README_FILENAME} is a directory"
        elif os.path.lexists(destination) and not force:
            skill.status = "skipped"
            skill.reason = (f"{README_FILENAME} already exists — "
                            "pass --force to overwrite")
        else:
            try:
                destination.write_text(skill.markdown,
                                       encoding="utf-8")
            except OSError as exc:
                skill.status = "skipped"
                skill.reason = f"could not write: {exc}"
            else:
                skill.status = "written"
    return report
