"""Validation of skill folders.

A valid skill is a folder containing a ``SKILL.md`` file whose frontmatter
has a ``name`` matching the folder name and a non-trivial ``description``,
and whose relative markdown links/images point at files that exist.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .frontmatter import FrontmatterError, parse_frontmatter

SKILL_FILENAME = "SKILL.md"
MIN_DESCRIPTION_LENGTH = 20

# Markdown inline links/images: [text](target) and ![alt](target).
_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")


@dataclass
class ValidationResult:
    """Outcome of validating one skill folder."""

    path: Path
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    name: str | None = None
    description: str | None = None

    @property
    def ok(self) -> bool:
        return not self.errors


def _is_external(target: str) -> bool:
    return target.startswith(("http://", "https://", "mailto:", "#", "/"))


def validate_skill(path: str | Path) -> ValidationResult:
    """Validate the skill folder at *path* and return a result object."""
    folder = Path(path)
    result = ValidationResult(path=folder)

    if not folder.is_dir():
        result.errors.append(f"not a directory: {folder}")
        return result

    skill_file = folder / SKILL_FILENAME
    if not skill_file.is_file():
        result.errors.append(f"missing {SKILL_FILENAME} in {folder}")
        return result

    text = skill_file.read_text(encoding="utf-8", errors="replace")
    try:
        fields, body = parse_frontmatter(text)
    except FrontmatterError as exc:
        result.errors.append(f"frontmatter: {exc}")
        return result

    name = fields.get("name", "").strip()
    if not name:
        result.errors.append("frontmatter is missing a 'name' field")
    else:
        result.name = name
        if name != folder.name:
            result.errors.append(
                f"name {name!r} does not match folder name {folder.name!r}"
            )

    description = fields.get("description", "").strip()
    if not description:
        result.errors.append("frontmatter is missing a 'description' field")
    elif len(description) < MIN_DESCRIPTION_LENGTH:
        result.errors.append(
            f"description is too short ({len(description)} chars, "
            f"minimum {MIN_DESCRIPTION_LENGTH}) — say when the skill should be used"
        )
    else:
        result.description = description

    if not body.strip():
        result.warnings.append("SKILL.md body is empty — add instructions")

    for target in _LINK_RE.findall(body):
        if _is_external(target):
            continue
        target_path = target.split("#", 1)[0]
        if target_path and not (folder / target_path).exists():
            result.errors.append(f"broken relative reference: {target}")

    return result
