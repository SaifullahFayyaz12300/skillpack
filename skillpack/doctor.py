"""Health-check a whole skills directory: ``skillpack doctor``.

``validate`` checks one skill; ``doctor`` checks the directory an assistant
actually loads from. It catches the problems that make skills silently not
work in practice: a skill folder that fails validation, two skills claiming
the same name or near-identical descriptions (so a router cannot tell them
apart), scaffold TODOs that were never filled in, stray files and broken
symlinks sitting where skills are expected, and an empty or missing
directory.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .validate import SKILL_FILENAME, ValidationResult, validate_skill

# Files that legitimately live next to skill folders and are not stray.
_IGNORED_FILES = {".DS_Store", "README.md", ".gitignore", ".gitkeep",
                  ".skillpack-lock.json"}

_TODO_RE = re.compile(r"\bTODO\b", re.IGNORECASE)


@dataclass
class DoctorIssue:
    """One problem found by :func:`doctor`."""

    severity: str  # "error" or "warning"
    where: str  # skill folder name, file name, or the directory itself
    message: str

    def to_dict(self) -> dict:
        return {"severity": self.severity, "where": self.where,
                "message": self.message}


@dataclass
class DoctorReport:
    """Outcome of health-checking one skills directory."""

    directory: Path
    skills: list[ValidationResult] = field(default_factory=list)
    issues: list[DoctorIssue] = field(default_factory=list)

    @property
    def errors(self) -> list[DoctorIssue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> list[DoctorIssue]:
        return [i for i in self.issues if i.severity == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def healthy(self, strict: bool = False) -> bool:
        """True when the directory is usable; *strict* fails on warnings too."""
        return not self.errors and not (strict and self.warnings)

    def to_dict(self) -> dict:
        return {
            "directory": str(self.directory),
            "ok": self.ok,
            "skills": [
                {
                    "name": result.name or result.path.name,
                    "path": str(result.path),
                    "ok": result.ok,
                    "description": result.description,
                    "version": result.version,
                    "author": result.author,
                    "errors": result.errors,
                    "warnings": result.warnings,
                }
                for result in self.skills
            ],
            "issues": [issue.to_dict() for issue in self.issues],
            "summary": {
                "skills": len(self.skills),
                "valid": sum(1 for r in self.skills if r.ok),
                "errors": len(self.errors),
                "warnings": len(self.warnings),
            },
        }


def _normalise(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def doctor(directory: str | Path) -> DoctorReport:
    """Health-check the skills directory at *directory*.

    Never raises for a bad directory — a missing or empty directory is
    reported as an issue, so callers (and CI) get one uniform report.
    """
    root = Path(directory).expanduser()
    report = DoctorReport(directory=root)

    if not root.exists():
        report.issues.append(DoctorIssue(
            "error", str(root),
            "skills directory does not exist — install a skill first, "
            "or point doctor at the right directory"))
        return report
    if not root.is_dir():
        report.issues.append(DoctorIssue(
            "error", str(root), "not a directory"))
        return report

    children = sorted(root.iterdir(), key=lambda p: p.name)
    skill_dirs = []
    for child in children:
        if child.is_symlink() and not child.exists():
            report.issues.append(DoctorIssue(
                "error", child.name, "broken symlink — remove or repoint it"))
        elif child.is_dir():
            if child.name.startswith("."):
                continue  # caches/VCS internals are not skills
            skill_dirs.append(child)
        elif child.name not in _IGNORED_FILES:
            report.issues.append(DoctorIssue(
                "warning", child.name,
                "stray file in skills directory — skills are folders; "
                "move it or delete it"))

    if not skill_dirs:
        report.issues.append(DoctorIssue(
            "error", str(root),
            "no skill folders found — the directory is empty or skills "
            "are nested one level too deep"))
        return report

    seen_names: dict[str, str] = {}
    seen_descriptions: dict[str, str] = {}
    for folder in skill_dirs:
        result = validate_skill(folder)
        report.skills.append(result)
        for error in result.errors:
            report.issues.append(DoctorIssue("error", folder.name, error))
        for warning in result.warnings:
            report.issues.append(DoctorIssue("warning", folder.name, warning))

        if result.name:
            if result.name in seen_names:
                report.issues.append(DoctorIssue(
                    "error", folder.name,
                    f"duplicate skill name {result.name!r} "
                    f"(also in {seen_names[result.name]!r}) — "
                    "only one of them will ever load"))
            else:
                seen_names[result.name] = folder.name
        if result.description:
            key = _normalise(result.description)
            if key in seen_descriptions:
                report.issues.append(DoctorIssue(
                    "warning", folder.name,
                    "description is identical to "
                    f"{seen_descriptions[key]!r} — routers match on "
                    "description, so make each one distinct"))
            else:
                seen_descriptions[key] = folder.name

        skill_file = folder / SKILL_FILENAME
        if skill_file.is_file():
            text = skill_file.read_text(encoding="utf-8", errors="replace")
            if _TODO_RE.search(text):
                report.issues.append(DoctorIssue(
                    "warning", folder.name,
                    "SKILL.md still contains TODO placeholders — "
                    "the scaffold was never finished"))

    return report
