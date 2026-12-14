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
MAX_DESCRIPTION_LENGTH = 280

#: Portable skill names: lowercase letters, digits, single hyphens.
NAME_RE = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")

#: Frontmatter fields skillpack understands. ``name``/``description`` are
#: required; ``version``/``author`` are optional metadata. Anything else is
#: warned about (not rejected) so a typo like ``descripton:`` is visible
#: instead of silently doing nothing.
KNOWN_FIELDS = frozenset({"name", "description", "version", "author"})

_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")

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
    version: str | None = None
    author: str | None = None
    fields: dict[str, str] = field(default_factory=dict)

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
        if not NAME_RE.match(name):
            result.warnings.append(
                f"name {name!r} is not portable — use lowercase letters, "
                "digits, and single hyphens, starting with a letter "
                "(e.g. 'video-captions')"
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
        if "TODO" in description:
            result.warnings.append(
                "description still contains TODO — replace the scaffold "
                "placeholder with what the skill does and when to use it")
        if len(description) > MAX_DESCRIPTION_LENGTH:
            result.warnings.append(
                f"description is {len(description)} chars — over "
                f"{MAX_DESCRIPTION_LENGTH} it stops working as a matching "
                "signal; move detail into the body")
        if description == description.upper() and any(c.isalpha() for c in description):
            result.warnings.append(
                "description is ALL CAPS — write it as a plain sentence")

    result.fields = dict(fields)
    for key in sorted(fields):
        if key not in KNOWN_FIELDS:
            result.warnings.append(
                f"unknown frontmatter field {key!r} — known fields are "
                + ", ".join(sorted(KNOWN_FIELDS))
            )
    version = fields.get("version", "").strip()
    if version:
        result.version = version
        if not _VERSION_RE.match(version):
            result.warnings.append(
                f"version {version!r} is not MAJOR.MINOR.PATCH "
                "(e.g. 1.2.0) — tools may not be able to compare it"
            )
    author = fields.get("author", "").strip()
    if author:
        result.author = author
    elif "author" in fields:
        result.warnings.append("frontmatter 'author' field is empty")

    if not body.strip():
        result.warnings.append("SKILL.md body is empty — add instructions")

    for target in _LINK_RE.findall(body):
        if _is_external(target):
            continue
        target_path = target.split("#", 1)[0]
        if target_path and not (folder / target_path).exists():
            result.errors.append(f"broken relative reference: {target}")

    return result
