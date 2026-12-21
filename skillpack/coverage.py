"""Completeness coverage: ``skillpack coverage [DIR]``.

``audit`` asks "is this library healthy?" and ``stats`` asks
"how big is it?"; ``coverage`` asks "what is each skill still
missing before it is a complete, shareable package?" Every
skill is checked against the same eight completeness items,
in a fixed order:

* ``description`` — a non-empty frontmatter description;
* ``version`` — a ``version`` frontmatter field;
* ``author`` — an ``author`` frontmatter field;
* ``tags`` — at least one declared tag;
* ``template`` — a supporting file whose name contains
  ``template`` (a fill-in sheet ships with the skill);
* ``example`` — a supporting file whose name contains
  ``example``, or an ``Example`` heading in the body;
* ``supporting-files`` — at least one file besides
  ``SKILL.md`` (caches excluded);
* ``references`` — a Markdown link in the body (to another
  skill, a template, or a source), so the skill does not
  stand alone.

Each skill gets the items it has, the items it is missing,
and a score: the percentage of the eight items present,
rounded to a whole number. The library summary counts how
many skills have each item, how many are complete (8 of 8),
and the mean score, so the most common gap in a library is
visible at a glance. Skills sort by score ascending (the
most incomplete first, ties by name) — the work list order.
Read-only: nothing is written and nothing is fetched.
Invalid folders still take part (their files are still
theirs, as in ``tags``/``duplicates``); folders without a
``SKILL.md`` and hidden folders are skipped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .core import SkillpackError, list_skills
from .frontmatter import FrontmatterError, parse_frontmatter, text_field
from .validate import SKILL_FILENAME

CHECKS = (
    "description",
    "version",
    "author",
    "tags",
    "template",
    "example",
    "supporting-files",
    "references",
)

_CACHE_DIRS = {"__pycache__", ".git", "node_modules"}
_LINK_RE = re.compile(r"\[[^\]]*\]\([^)]+\)")
_EXAMPLE_HEADING_RE = re.compile(r"^#{1,6}\s+.*\bexamples?\b",
                                 re.IGNORECASE | re.MULTILINE)


@dataclass
class SkillCoverage:
    """Completeness items present/missing for one skill."""

    name: str
    present: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)

    @property
    def score(self) -> int:
        """Percentage of the completeness items present."""
        return round(100 * len(self.present) / len(CHECKS))

    @property
    def complete(self) -> bool:
        return not self.missing

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "score": self.score,
            "present": list(self.present),
            "missing": list(self.missing),
            "complete": self.complete,
        }


@dataclass
class CoverageReport:
    """Per-skill completeness coverage for one directory."""

    directory: Path
    skills: list[SkillCoverage] = field(default_factory=list)

    @property
    def any_incomplete(self) -> bool:
        return any(not skill.complete for skill in self.skills)

    @property
    def summary(self) -> dict:
        total = len(self.skills)
        return {
            "skills": total,
            "complete": sum(1 for s in self.skills if s.complete),
            "incomplete": sum(1 for s in self.skills
                              if not s.complete),
            "mean_score": (round(sum(s.score for s in self.skills)
                                 / total) if total else 0),
            "by_check": {
                check: sum(1 for s in self.skills
                           if check in s.present)
                for check in CHECKS
            },
        }

    def to_dict(self) -> dict:
        return {
            "directory": str(self.directory),
            "checks": list(CHECKS),
            "summary": self.summary,
            "skills": [skill.to_dict() for skill in self.skills],
        }


def _supporting_files(skill_dir: Path) -> list[Path]:
    """Files under *skill_dir* besides SKILL.md, caches excluded."""
    files = []
    for path in sorted(skill_dir.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        relative = path.relative_to(skill_dir)
        if any(part in _CACHE_DIRS or part.startswith(".")
               for part in relative.parts[:-1]):
            continue
        if relative == Path(SKILL_FILENAME):
            continue
        files.append(relative)
    return files


def _coverage_of(skill_dir: Path) -> SkillCoverage | None:
    skill_file = skill_dir / SKILL_FILENAME
    if not skill_file.is_file():
        return None
    text = skill_file.read_text(encoding="utf-8", errors="replace")
    try:
        fields, body = parse_frontmatter(text)
    except FrontmatterError:
        fields, body = {}, text
    supporting = _supporting_files(skill_dir)
    names = [path.name.casefold() for path in supporting]
    tags = fields.get("tags")
    present = {
        "description": bool(text_field(fields, "description").strip()),
        "version": bool(text_field(fields, "version").strip()),
        "author": bool(text_field(fields, "author").strip()),
        "tags": isinstance(tags, list) and any(
            str(tag).strip() for tag in tags),
        "template": any("template" in name for name in names),
        "example": (any("example" in name for name in names)
                    or bool(_EXAMPLE_HEADING_RE.search(body))),
        "supporting-files": bool(supporting),
        "references": bool(_LINK_RE.search(body)),
    }
    return SkillCoverage(
        name=skill_dir.name,
        present=[check for check in CHECKS if present[check]],
        missing=[check for check in CHECKS if not present[check]],
    )


def library_coverage(directory: str | Path) -> CoverageReport:
    """Completeness coverage of the skills in *directory*.

    Checks and scoring are documented in the module docstring.
    Skills sort by score ascending, ties by name. An empty
    library is an empty report, not an error; a missing
    directory raises :class:`~skillpack.core.SkillpackError`.
    """
    root = Path(directory).expanduser()
    # list_skills raises SkillpackError for a missing directory.
    skills = []
    for info in list_skills(root):
        if info.path.name.startswith("."):
            continue
        coverage = _coverage_of(info.path)
        if coverage is not None:
            skills.append(coverage)
    skills.sort(key=lambda skill: (skill.score, skill.name))
    return CoverageReport(directory=root, skills=skills)
