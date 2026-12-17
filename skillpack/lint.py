"""Lint skill content beyond structural validation.

``validate`` answers "is this a skill at all" (frontmatter, name,
description, links from SKILL.md) and ``doctor`` health-checks a
whole directory. ``lint`` is the content-quality pass an author
runs before publishing — the problems that make a skill confusing
for the model that loads it rather than invalid:

- broken relative links in supporting markdown files (templates,
  examples, catalogues — ``validate`` only follows SKILL.md);
- placeholder text left behind (TODO/TBD/FIXME/lorem ipsum);
- a description that never says *when* to use the skill, which is
  the signal routers match on;
- heading structure problems in any markdown file: skipped levels
  (``#`` straight to ``###``), duplicate headings, and empty
  sections (a heading with nothing under it);
- SKILL.md with no top-level ``#`` title, or more than one;
- supporting markdown files nothing references — an orphan
  template the model will never be pointed at.

Validation errors and warnings are included as lint issues, so
one command gives the full picture. Read-only; nothing is
written. Warnings fail only under ``--strict``.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

from .stats import _IGNORED_DIRS, _IGNORED_FILES
from .validate import SKILL_FILENAME, validate_skill

_PLACEHOLDER_RE = re.compile(
    r"\b(TODO|TBD|FIXME|XXX|lorem ipsum)\b", re.IGNORECASE)
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_INLINE_LINK_RE = re.compile(
    r"!?\[[^\]]*\]\(\s*(?:<([^<>]+)>|([^\s()]+))"
    r"(?:\s+(?:\"[^\"]*\"|'[^']*'|\([^)]*\)))?\s*\)")
_REFERENCE_LINK_RE = re.compile(
    r"^\s{0,3}\[[^\]]+\]:\s*(?:<([^<>]+)>|(\S+))")
_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
_INLINE_CODE_RE = re.compile(r"`[^`]*`")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_TRIGGER_RE = re.compile(r"\bwhen(ever)?\b", re.IGNORECASE)


@dataclass
class LintIssue:
    """One lint finding; ``where`` is skill-relative, line 1-based."""

    severity: str  # "error" | "warning"
    where: str
    message: str
    line: int | None = None

    def to_dict(self) -> dict:
        return {"severity": self.severity, "where": self.where,
                "line": self.line, "message": self.message}


@dataclass
class LintResult:
    path: Path
    name: str | None
    issues: list[LintIssue] = field(default_factory=list)

    @property
    def errors(self) -> list[LintIssue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> list[LintIssue]:
        return [i for i in self.issues if i.severity == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def healthy(self, strict: bool = False) -> bool:
        return self.ok and not (strict and self.warnings)

    def to_dict(self) -> dict:
        return {
            "path": str(self.path), "name": self.name, "ok": self.ok,
            "errors": len(self.errors), "warnings": len(self.warnings),
            "issues": [i.to_dict() for i in self.issues],
        }


def _markdown_files(folder: Path) -> list[Path]:
    """Every .md file in the skill, caches/VCS excluded, sorted."""
    found = []
    for dirpath, dirnames, filenames in os.walk(folder, followlinks=False):
        dirnames[:] = [d for d in dirnames if d not in _IGNORED_DIRS]
        for name in filenames:
            if name in _IGNORED_FILES or not name.endswith(".md"):
                continue
            found.append(Path(dirpath) / name)
    return sorted(found)


def _visible_lines(text: str):
    """Yield (lineno, line) outside fenced code blocks."""
    in_fence = False
    for lineno, line in enumerate(text.splitlines(), 1):
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if not in_fence:
            yield lineno, line


def _link_targets(text: str):
    for lineno, line in _visible_lines(text):
        line = _INLINE_CODE_RE.sub("", line)
        for match in _INLINE_LINK_RE.finditer(line):
            yield lineno, match.group(1) or match.group(2)
        match = _REFERENCE_LINK_RE.match(line)
        if match:
            yield lineno, match.group(1) or match.group(2)


def _is_external(target: str) -> bool:
    return (target.startswith(("#", "//"))
            or bool(_SCHEME_RE.match(target)))


def _check_file(folder: Path, md_file: Path, text: str,
                issues: list[LintIssue]) -> None:
    rel = md_file.relative_to(folder).as_posix()
    is_skill_md = rel == SKILL_FILENAME

    # Broken links in supporting files; validate covers SKILL.md.
    if not is_skill_md:
        for lineno, target in _link_targets(text):
            if _is_external(target):
                continue
            path_part = unquote(target.split("#", 1)[0].split("?", 1)[0])
            if path_part and not (md_file.parent / path_part).exists():
                issues.append(LintIssue(
                    "error", rel, f"broken relative link {target!r}",
                    lineno))

    headings = []  # (lineno, level, title)
    for lineno, line in _visible_lines(text):
        if _PLACEHOLDER_RE.search(_INLINE_CODE_RE.sub("", line)):
            issues.append(LintIssue(
                "warning", rel,
                "placeholder text left behind (TODO/TBD/FIXME/"
                "lorem ipsum)", lineno))
        match = _HEADING_RE.match(line)
        if match:
            headings.append((lineno, len(match.group(1)),
                             match.group(2).strip()))

    seen_titles: dict[str, int] = {}
    for index, (lineno, level, title) in enumerate(headings):
        if index and level > headings[index - 1][1] + 1:
            issues.append(LintIssue(
                "warning", rel,
                f"heading level jumps from "
                f"{'#' * headings[index - 1][1]} to {'#' * level} "
                f"({title!r})", lineno))
        key = title.lower()
        if key in seen_titles:
            issues.append(LintIssue(
                "warning", rel,
                f"duplicate heading {title!r} "
                f"(first at line {seen_titles[key]})", lineno))
        else:
            seen_titles[key] = lineno

    # Empty sections: heading whose next heading is same-or-higher
    # level (or EOF) with no content lines between.
    lines = text.splitlines()
    for index, (lineno, level, title) in enumerate(headings):
        end = (headings[index + 1][0] - 1 if index + 1 < len(headings)
               else len(lines))
        next_level = (headings[index + 1][1]
                      if index + 1 < len(headings) else None)
        if next_level is not None and next_level > level:
            continue  # subsections are the content
        if not any(line.strip() for line in lines[lineno:end]):
            issues.append(LintIssue(
                "warning", rel, f"empty section {title!r}", lineno))

    if is_skill_md:
        h1s = [h for h in headings if h[1] == 1]
        if not h1s:
            issues.append(LintIssue(
                "warning", rel,
                "SKILL.md has no top-level '# ' title"))
        elif len(h1s) > 1:
            issues.append(LintIssue(
                "warning", rel,
                f"SKILL.md has {len(h1s)} top-level '# ' titles; "
                "keep one and demote the rest", h1s[1][0]))


def lint_skill(path: str | Path) -> LintResult:
    """Lint one skill folder; validation findings are included."""
    folder = Path(path)
    validation = validate_skill(folder)
    result = LintResult(path=folder, name=validation.name)
    for error in validation.errors:
        result.issues.append(LintIssue("error", SKILL_FILENAME, error))
    for warning in validation.warnings:
        result.issues.append(LintIssue("warning", SKILL_FILENAME, warning))
    if validation.description and not _TRIGGER_RE.search(
            validation.description):
        result.issues.append(LintIssue(
            "warning", SKILL_FILENAME,
            "description does not say when to use the skill; add a "
            "trigger such as 'Use when ...'"))
    if not folder.is_dir():
        return result

    md_files = _markdown_files(folder)
    texts = {}
    for md_file in md_files:
        try:
            texts[md_file] = md_file.read_text(
                encoding="utf-8", errors="replace")
        except OSError:
            continue
        _check_file(folder, md_file, texts[md_file], result.issues)

    # Orphan supporting markdown: referenced by no other file.
    for md_file in md_files:
        rel = md_file.relative_to(folder).as_posix()
        if rel == SKILL_FILENAME:
            continue
        referenced = any(
            other != md_file and (rel in text or md_file.name in text)
            for other, text in texts.items())
        if not referenced:
            result.issues.append(LintIssue(
                "warning", rel,
                "supporting file is not referenced by SKILL.md or "
                "any other file in the skill"))
    return result


def lint_skills(paths) -> list[LintResult]:
    return [lint_skill(path) for path in paths]
