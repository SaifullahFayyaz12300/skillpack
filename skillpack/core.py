"""Core operations: scaffold, list, and install skills."""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from .validate import SKILL_FILENAME, ValidationResult, validate_skill

DEFAULT_SKILLS_DIR = Path.home() / ".config" / "skills"

_TEMPLATE = """\
---
name: {name}
description: TODO: one or two sentences saying what this skill does and when an AI assistant should use it.
---

# {title}

TODO: Write the instructions an AI assistant should follow when this skill
is active. Be concrete: inputs, steps, output format, and edge cases.

## Instructions

1. TODO: first step.
2. TODO: second step.

## Examples

TODO: Show at least one input and the expected output.

## Notes

TODO: Anything the assistant must avoid, or limits of this skill.
"""


class SkillpackError(Exception):
    """Raised for user-facing errors (refusals, missing paths, ...)."""


_IGNORE_ON_COPY = shutil.ignore_patterns(
    "__pycache__", "*.pyc", ".DS_Store", ".git", ".pytest_cache")


def _rename_frontmatter(text: str, new_name: str) -> str:
    """Rewrite name (and reset version) inside the frontmatter block only."""
    lines = text.splitlines(keepends=True)
    in_frontmatter = False
    for i, line in enumerate(lines):
        if line.strip() == "---":
            if in_frontmatter:
                break
            in_frontmatter = True
            continue
        if not in_frontmatter:
            continue
        if re.match(r"name\s*:", line):
            lines[i] = f"name: {new_name}\n"
        elif re.match(r"version\s*:", line):
            lines[i] = "version: 0.1.0\n"
    return "".join(lines)


def init_skill(path: str | Path, name: str | None = None,
               from_skill: str | Path | None = None) -> Path:
    """Scaffold a new skill folder at *path*.

    The skill name defaults to the folder name. Refuses to overwrite an
    existing folder. With *from_skill*, scaffold by copying that existing
    (valid) skill instead of the blank template: supporting files come
    along, caches do not, the frontmatter name is rewritten to the new
    folder name, and a declared version resets to 0.1.0 — the copy is a
    new skill, not a new release of the old one. Returns the folder path.
    """
    folder = Path(path)
    if folder.exists():
        raise SkillpackError(f"refusing to overwrite existing path: {folder}")
    skill_name = name or folder.name
    if skill_name != folder.name:
        raise SkillpackError(
            f"skill name {skill_name!r} must match folder name {folder.name!r}"
        )
    if from_skill is not None:
        source = Path(from_skill).expanduser()
        result = validate_skill(source)
        if not result.ok:
            problems = "; ".join(result.errors)
            raise SkillpackError(
                f"refusing to scaffold from invalid skill {source}: {problems}")
        if source.resolve() == folder.resolve():
            raise SkillpackError("source and destination are the same folder")
        folder.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, folder, ignore=_IGNORE_ON_COPY)
        skill_file = folder / SKILL_FILENAME
        skill_file.write_text(
            _rename_frontmatter(skill_file.read_text(encoding="utf-8"),
                                skill_name),
            encoding="utf-8")
        return folder
    folder.mkdir(parents=True)
    title = skill_name.replace("-", " ").replace("_", " ").title()
    (folder / SKILL_FILENAME).write_text(
        _TEMPLATE.format(name=skill_name, title=title), encoding="utf-8"
    )
    return folder


@dataclass
class SkillInfo:
    """One entry returned by :func:`list_skills`."""

    path: Path
    result: ValidationResult

    @property
    def name(self) -> str:
        return self.result.name or self.path.name

    @property
    def description(self) -> str:
        return self.result.description or ""


def list_skills(directory: str | Path) -> list[SkillInfo]:
    """List skills directly inside *directory*, sorted by folder name.

    Every subfolder is inspected; invalid ones are included with their
    validation errors so callers can report them instead of silently
    skipping. Plain files in the directory are ignored.
    """
    root = Path(directory)
    if not root.is_dir():
        raise SkillpackError(f"not a directory: {root}")
    return [
        SkillInfo(path=child, result=validate_skill(child))
        for child in sorted(root.iterdir(), key=lambda p: p.name)
        if child.is_dir()
    ]


def install_skill(
    source: str | Path,
    target_dir: str | Path = DEFAULT_SKILLS_DIR,
    force: bool = False,
) -> Path:
    """Copy the skill folder *source* into *target_dir*.

    The skill is validated first and installation is refused if it is
    invalid. Refuses to overwrite an existing skill unless *force* is true.
    Returns the installed folder path.
    """
    src = Path(source)
    result = validate_skill(src)
    if not result.ok:
        problems = "; ".join(result.errors)
        raise SkillpackError(f"refusing to install invalid skill {src}: {problems}")

    dest_root = Path(target_dir).expanduser()
    dest = dest_root / src.name
    if dest.exists():
        if not force:
            raise SkillpackError(
                f"{dest} already exists — pass --force to overwrite"
            )
        shutil.rmtree(dest)
    dest_root.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dest)
    return dest
