"""Validation of skill folders.

A valid skill is a folder containing a ``SKILL.md`` file whose frontmatter
has a ``name`` matching the folder name and a non-trivial ``description``,
and whose relative markdown links/images point at files that exist.
Optional metadata (``version``, ``author``, ``tags``) is checked too:
quality problems warn, but a value of the wrong shape — a scalar where
the ``tags`` list belongs, a list where a scalar belongs, an empty tag —
is an error, because downstream tools (registry, search) would otherwise
silently drop it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .frontmatter import FrontmatterError, parse_frontmatter, text_field

SKILL_FILENAME = "SKILL.md"
MIN_DESCRIPTION_LENGTH = 20
MAX_DESCRIPTION_LENGTH = 280

#: Portable skill names: lowercase letters, digits, single hyphens.
NAME_RE = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")

#: Frontmatter fields skillpack understands. ``name``/``description`` are
#: required; ``version``/``author``/``tags`` are optional metadata.
#: Anything else is warned about (not rejected) so a typo like
#: ``descripton:`` is visible instead of silently doing nothing.
KNOWN_FIELDS = frozenset({"name", "description", "version", "author", "tags"})

#: Portable tags: lowercase letters/digits, single hyphens (``video``,
#: ``video-editing``, ``4k``). Search matches tags case-insensitively,
#: but the portable form keeps indexes and URLs predictable.
TAG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

#: More tags than this stops being a finding aid and starts being noise.
MAX_TAGS = 10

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
    # Declared tags, stripped and de-duplicated (first spelling wins);
    # empty when the skill declares none or the value was unusable.
    tags: list[str] = field(default_factory=list)
    fields: dict[str, str | list[str]] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors


def _scalar(fields: dict[str, str | list[str]], key: str,
            result: ValidationResult) -> str:
    """Read a scalar field, erroring when a list was written instead."""
    if isinstance(fields.get(key), list):
        result.errors.append(
            f"frontmatter {key!r} must be a single value, not a list")
        return ""
    return text_field(fields, key).strip()


def _check_tags(fields: dict[str, str | list[str]],
                result: ValidationResult) -> None:
    """Validate the optional ``tags`` list into ``result.tags``.

    Wrong shape is an error (a scalar, or an empty entry — search and
    the registry would silently lose those); quality problems warn,
    matching the rest of validation: an empty list, duplicates
    (compared case-insensitively, de-duplicated keeping the first
    spelling), non-portable tag format, and more than ``MAX_TAGS``.
    """
    if "tags" not in fields:
        return
    raw = fields["tags"]
    if isinstance(raw, str):
        result.errors.append(
            "frontmatter 'tags' must be a list of tags "
            "(e.g. 'tags: [video, budget]' or a '-' block list), "
            f"not a single value {raw.strip()!r}")
        return
    seen: set[str] = set()
    for tag in raw:
        tag = tag.strip()
        if not tag:
            result.errors.append(
                "frontmatter 'tags' contains an empty entry — "
                "remove it or give it a name")
            continue
        if tag.lower() in seen:
            result.warnings.append(
                f"duplicate tag {tag!r} — each tag only needs to "
                "appear once")
            continue
        seen.add(tag.lower())
        result.tags.append(tag)
        if not TAG_RE.match(tag):
            result.warnings.append(
                f"tag {tag!r} is not portable — use lowercase letters, "
                "digits, and single hyphens (e.g. 'video-editing')")
    if not raw:
        result.warnings.append(
            "frontmatter 'tags' list is empty — add tags or remove "
            "the field")
    if len(result.tags) > MAX_TAGS:
        result.warnings.append(
            f"{len(result.tags)} tags declared — over {MAX_TAGS} they "
            "stop helping search; keep the ones people would type")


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

    name = _scalar(fields, "name", result)
    if not name and not isinstance(fields.get("name"), list):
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

    description = _scalar(fields, "description", result)
    if not description and not isinstance(fields.get("description"), list):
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
    version = _scalar(fields, "version", result)
    if version:
        result.version = version
        if not _VERSION_RE.match(version):
            result.warnings.append(
                f"version {version!r} is not MAJOR.MINOR.PATCH "
                "(e.g. 1.2.0) — tools may not be able to compare it"
            )
    author = _scalar(fields, "author", result)
    if author:
        result.author = author
    elif fields.get("author") == "":
        result.warnings.append("frontmatter 'author' field is empty")
    _check_tags(fields, result)

    if not body.strip():
        result.warnings.append("SKILL.md body is empty — add instructions")

    for target in _LINK_RE.findall(body):
        if _is_external(target):
            continue
        target_path = target.split("#", 1)[0]
        if target_path and not (folder / target_path).exists():
            result.errors.append(f"broken relative reference: {target}")

    return result
