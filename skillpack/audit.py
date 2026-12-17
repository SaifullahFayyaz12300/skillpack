"""Whole-library audit: validate + doctor + lint in one gate.

``validate`` checks one skill, ``doctor`` health-checks a directory,
and ``lint`` checks content quality. ``audit`` runs all three over a
skills directory and reports one verdict per skill plus a library
grade, so a maintainer (or CI) has a single command to gate a release
on: exit 0 only when the library is healthy, ``--strict`` also fails
on warnings.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .core import SkillpackError
from .doctor import DoctorReport, doctor
from .lint import LintResult, lint_skill


@dataclass
class SkillAudit:
    """Audit outcome for one skill folder."""

    name: str
    path: Path
    valid: bool
    lint: LintResult

    @property
    def errors(self) -> int:
        return (0 if self.valid else 1) + len(self.lint.errors)

    @property
    def warnings(self) -> int:
        return len(self.lint.warnings)

    @property
    def ok(self) -> bool:
        return self.valid and self.lint.ok

    def healthy(self, strict: bool = False) -> bool:
        return self.ok and not (strict and self.warnings)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "path": str(self.path),
            "valid": self.valid,
            "ok": self.ok,
            "errors": self.errors,
            "warnings": self.warnings,
            "lint_issues": [i.to_dict() for i in self.lint.issues],
        }


@dataclass
class AuditReport:
    """Outcome of auditing one skills directory."""

    directory: Path
    doctor: DoctorReport
    skills: list[SkillAudit] = field(default_factory=list)

    @property
    def errors(self) -> int:
        return len(self.doctor.errors) + sum(
            len(s.lint.errors) for s in self.skills)

    @property
    def warnings(self) -> int:
        return len(self.doctor.warnings) + sum(
            s.warnings for s in self.skills)

    @property
    def ok(self) -> bool:
        return self.doctor.ok and all(s.ok for s in self.skills)

    def healthy(self, strict: bool = False) -> bool:
        return self.ok and not (strict and self.warnings)

    @property
    def grade(self) -> str:
        """A: clean. B: warnings only. C: some errors. D: mostly broken."""
        if not self.skills and not self.doctor.issues:
            return "A"
        if self.errors == 0:
            return "A" if self.warnings == 0 else "B"
        broken = sum(1 for s in self.skills if not s.ok)
        if self.skills and broken > len(self.skills) / 2:
            return "D"
        return "C"

    def to_dict(self) -> dict:
        return {
            "directory": str(self.directory),
            "ok": self.ok,
            "grade": self.grade,
            "skills": [s.to_dict() for s in self.skills],
            "doctor_issues": [i.to_dict() for i in self.doctor.issues],
            "summary": {
                "skills": len(self.skills),
                "valid": sum(1 for s in self.skills if s.valid),
                "lint_clean": sum(1 for s in self.skills if s.lint.ok),
                "errors": self.errors,
                "warnings": self.warnings,
            },
        }


def audit(directory: str | Path) -> AuditReport:
    """Audit every skill in *directory* (validate + doctor + lint)."""
    root = Path(directory).expanduser()
    if not root.is_dir():
        raise SkillpackError(f"not a directory: {root}")
    report = doctor(root)
    skills = []
    for result in report.skills:
        skills.append(SkillAudit(
            name=result.name or result.path.name,
            path=result.path,
            valid=result.ok,
            lint=lint_skill(result.path),
        ))
    skills.sort(key=lambda s: s.name)
    return AuditReport(directory=root, doctor=report, skills=skills)
