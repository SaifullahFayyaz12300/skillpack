"""Outline the heading structure of a skill, library, or Markdown file.

``toc`` lists the headings of ``SKILL.md`` as anchor links; ``outline``
shows the shape of the writing itself — every Markdown file under a
skill folder or a library directory (or one single Markdown file),
each file's headings nested as a tree, with the word count of every
section::

    skills/alpha (skill): 2 file(s), 3 section(s), 120 word(s)
    SKILL.md — 100 word(s), 2 section(s)
      # Alpha (#alpha) — 10 own / 100 total word(s), line 5
        ## Workflow (#workflow) — 90 own / 90 total word(s), line 9
    guide.md — 20 word(s), 1 section(s)
      # Guide (#guide) — 20 own / 20 total word(s), line 1

Each section reports two counts: *own* words, written directly under
the heading before the next heading of any level, and *total* words,
own plus every subsection beneath it — so a bloated section, or a
heading with almost nothing under it, is visible at a glance. Words
before the first heading are the file's preamble. Heading lines,
frontmatter, fenced code blocks (their contents are examples, and a
``#`` inside one is not a heading), HTML comments/tags, and
reference-link definitions do not count; a word is a
whitespace-separated token containing a letter or digit, with links
and images reduced to their label text.

Headings are ATX (``#`` … ``######``) plus single-line Setext
(``===``/``---`` underlines). Anchors follow GitHub's slug rules,
exactly as in ``toc`` — duplicate headings are suffixed ``-1``,
``-2``, … counting every heading in the file, including ones deeper
than ``--max-depth``. That option (1–6, default 6) only limits which
headings are *listed*: words under a hidden deeper heading still
roll into its ancestors' totals.

``PATH`` is one skill folder (it contains ``SKILL.md``), a library
directory whose immediate, non-hidden subfolders containing
``SKILL.md`` are its skills (as with ``links``/``tree``; every
Markdown file under it is outlined), or a single ``.md``/``.markdown``
file. Symlinks are never followed — a symlinked ``PATH``, file, or
folder is refused or skipped, never read through — and caches
(``__pycache__``, ``.git``, ``.pytest_cache``) are excluded. A file
that cannot be read as UTF-8 is reported as an error on that file
and never stops the rest; a missing path, a non-Markdown file, a
library with no skill folders, or a ``--max-depth`` outside 1–6 is
an error for the whole command. Nothing is written.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .core import SkillpackError
from .stats import _IGNORED_DIRS
from .toc import _FENCE_RE, _HEADING_RE, _body_start, _plain_text, github_anchor
from .validate import SKILL_FILENAME

DEFAULT_OUTLINE_MAX_DEPTH = 6

_MARKDOWN_SUFFIXES = (".md", ".markdown")
_SETEXT_RE = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
_REF_DEF_RE = re.compile(r"^ {0,3}\[[^\]]+\]:\s*\S+")
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_REF_LINK_RE = re.compile(r"\[([^\]]*)\]\[[^\]]*\]")
# A line that cannot be the text of a Setext heading: blank, or
# starting a list, quote, table, or heading of its own.
_NOT_SETEXT_TEXT_RE = re.compile(r"^\s*$|^ {0,3}([#>*+|]|-{1,2}\s|\d+[.)]\s)")


def _check_max_depth(max_depth: int) -> int:
    if not isinstance(max_depth, int) or isinstance(max_depth, bool) \
            or not 1 <= max_depth <= 6:
        raise SkillpackError(
            f"max depth must be between 1 and 6, got {max_depth!r}")
    return max_depth


def _count_words(line: str) -> int:
    """Prose words on one body line (see module docstring)."""
    if _REF_DEF_RE.match(line):
        return 0
    text = _HTML_COMMENT_RE.sub(" ", line)
    text = _IMAGE_RE.sub(r"\1", text)
    text = _LINK_RE.sub(r"\1", text)
    text = _REF_LINK_RE.sub(r"\1", text)
    text = _HTML_TAG_RE.sub(" ", text)
    return sum(1 for token in text.split()
               if any(char.isalnum() for char in token))


@dataclass
class OutlineSection:
    """One heading and the section beneath it."""

    level: int
    text: str
    anchor: str
    line: int  # 1-based line of the heading
    end_line: int = 0  # last line of the section, subsections included
    words: int = 0  # own words, before the next heading of any level
    total_words: int = 0  # own words plus every subsection's
    children: list[OutlineSection] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "level": self.level,
            "text": self.text,
            "anchor": self.anchor,
            "line": self.line,
            "end_line": self.end_line,
            "words": self.words,
            "total_words": self.total_words,
            "children": [child.to_dict() for child in self.children],
        }


@dataclass
class OutlineFile:
    """One Markdown file's outline (or why it could not be read)."""

    path: str  # root-relative POSIX path; the file name for one file
    preamble_words: int = 0
    total_words: int = 0  # preamble plus every section
    heading_count: int = 0  # all headings, listed or beyond max depth
    sections: list[OutlineSection] = field(default_factory=list)
    error: str | None = None

    @property
    def listed_sections(self) -> int:
        def count(sections: list[OutlineSection]) -> int:
            return sum(1 + count(s.children) for s in sections)
        return count(self.sections)

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "preamble_words": self.preamble_words,
            "total_words": self.total_words,
            "heading_count": self.heading_count,
            "sections": [s.to_dict() for s in self.sections],
            "error": self.error,
        }


@dataclass
class OutlineReport:
    """Outline of one file, one skill, or a whole library."""

    path: str
    kind: str  # "file" | "skill" | "library"
    max_depth: int = DEFAULT_OUTLINE_MAX_DEPTH
    files: list[OutlineFile] = field(default_factory=list)

    @property
    def summary(self) -> dict:
        return {
            "files": len(self.files),
            "sections": sum(f.listed_sections for f in self.files),
            "headings": sum(f.heading_count for f in self.files),
            "words": sum(f.total_words for f in self.files),
            "errors": sum(1 for f in self.files if f.error),
        }

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "kind": self.kind,
            "max_depth": self.max_depth,
            "summary": self.summary,
            "files": [f.to_dict() for f in self.files],
        }


def _outline_text(label: str, text: str, max_depth: int) -> OutlineFile:
    lines = text.splitlines()
    flat: list[OutlineSection] = []
    preamble_words = 0
    used: set[str] = set()
    counts: dict[str, int] = {}

    def add_heading(level: int, raw: str, line: int) -> bool:
        heading = _plain_text(raw)
        if not heading:
            return False
        base = github_anchor(heading)
        anchor = base
        suffix = counts.get(base, 0)
        while anchor in used:
            suffix += 1
            anchor = f"{base}-{suffix}"
        counts[base] = suffix
        used.add(anchor)
        flat.append(OutlineSection(level=level, text=heading,
                                   anchor=anchor, line=line))
        return True

    def add_words(line: str) -> None:
        nonlocal preamble_words
        words = _count_words(line)
        if flat:
            flat[-1].words += words
        else:
            preamble_words += words

    fence_char = ""
    fence_len = 0
    index = _body_start(lines)
    while index < len(lines):
        line = lines[index]
        if fence_char:
            match = _FENCE_RE.match(line)
            if match and match.group(1)[0] == fence_char \
                    and len(match.group(1)) >= fence_len \
                    and not match.group(2).strip():
                fence_char = ""
            index += 1
            continue
        match = _FENCE_RE.match(line)
        # A backtick fence's info string may not contain backticks;
        # such a line is a paragraph with code spans, not a fence.
        if match and not (match.group(1)[0] == "`"
                          and "`" in match.group(2)):
            fence_char = match.group(1)[0]
            fence_len = len(match.group(1))
            index += 1
            continue
        match = _HEADING_RE.match(line)
        if match and match.group(2) and match.group(2).strip() \
                and add_heading(len(match.group(1)), match.group(2),
                                index + 1):
            index += 1
            continue
        # Single-line Setext: a plain text line underlined by ===/---.
        if index + 1 < len(lines) and not _NOT_SETEXT_TEXT_RE.match(line):
            underline = _SETEXT_RE.match(lines[index + 1])
            if underline and add_heading(
                    1 if underline.group(1).startswith("=") else 2,
                    line, index + 1):
                index += 2
                continue
        add_words(line)
        index += 1

    # Section ends and the heading tree, over every heading found.
    roots: list[OutlineSection] = []
    stack: list[OutlineSection] = []
    for position, section in enumerate(flat):
        section.end_line = len(lines)
        for later in flat[position + 1:]:
            if later.level <= section.level:
                section.end_line = later.line - 1
                break
        while stack and stack[-1].level >= section.level:
            stack.pop()
        if stack:
            stack[-1].children.append(section)
        else:
            roots.append(section)
        stack.append(section)
    for section in reversed(flat):  # children before their parents
        section.total_words = section.words + sum(
            child.total_words for child in section.children)

    # Listing stops at max_depth; totals above already include the
    # words of anything hidden below it.
    def prune(sections: list[OutlineSection]) -> list[OutlineSection]:
        kept = []
        for section in sections:
            if section.level > max_depth:
                continue
            section.children = prune(section.children)
            kept.append(section)
        return kept

    return OutlineFile(
        path=label,
        preamble_words=preamble_words,
        total_words=preamble_words + sum(s.words for s in flat),
        heading_count=len(flat),
        sections=prune(roots),
    )


def parse_outline(text: str, *,
                  max_depth: int = DEFAULT_OUTLINE_MAX_DEPTH
                  ) -> OutlineFile:
    """Outline one Markdown document's *text* (path left empty)."""
    _check_max_depth(max_depth)
    return _outline_text("", text, max_depth)


def _markdown_files(root: Path) -> list[Path]:
    """Every Markdown file under *root*, caches and symlinks excluded.

    Deterministic order: by folder, ``SKILL.md`` first in its folder,
    then case-insensitive name with the exact name as tie-breaker.
    """
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in _IGNORED_DIRS
            and not (Path(dirpath) / d).is_symlink())
        for name in filenames:
            if Path(name).suffix.lower() not in _MARKDOWN_SUFFIXES:
                continue
            candidate = Path(dirpath) / name
            if not candidate.is_symlink():
                found.append(candidate)

    def sort_key(candidate: Path) -> tuple:
        relative = candidate.relative_to(root)
        return (tuple(part.casefold() for part in relative.parts[:-1]),
                0 if candidate.name == SKILL_FILENAME else 1,
                candidate.name.casefold(), candidate.name)

    return sorted(found, key=sort_key)


def _outline_file(path: Path, label: str, max_depth: int) -> OutlineFile:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return OutlineFile(path=label, error=f"could not read: {exc}")
    return _outline_text(label, text, max_depth)


def build_outline(path: str | Path, *,
                  max_depth: int = DEFAULT_OUTLINE_MAX_DEPTH
                  ) -> OutlineReport:
    """Outline the file, skill folder, or library at *path*.

    Per-file read problems are reported on that file and never stop
    the rest. A missing path, a symlinked path, a file that is not
    Markdown, a directory that is neither a skill nor a library with
    skill folders, a folder with no readable Markdown files (only
    symlinked ones, say), or a ``max_depth`` outside 1–6 raises
    :class:`SkillpackError`.
    """
    _check_max_depth(max_depth)
    root = Path(path).expanduser()
    if root.is_symlink():
        raise SkillpackError(
            f"refusing to follow a symlink: {path}")
    if root.is_file():
        if root.suffix.lower() not in _MARKDOWN_SUFFIXES:
            raise SkillpackError(
                f"not a Markdown file: {path} — pass a .md file, a "
                "skill folder, or a library directory")
        return OutlineReport(
            path=str(path), kind="file", max_depth=max_depth,
            files=[_outline_file(root, root.name, max_depth)])
    if not root.is_dir():
        raise SkillpackError(f"no such file or directory: {path}")
    if (root / SKILL_FILENAME).is_file():
        kind = "skill"
    elif any(not child.name.startswith(".") and not child.is_symlink()
             and child.is_dir()
             and (child / SKILL_FILENAME).is_file()
             for child in root.iterdir()):
        kind = "library"
    else:
        raise SkillpackError(
            f"no {SKILL_FILENAME} in {path} and no skill folders "
            "inside it — pass a Markdown file, a skill folder, or a "
            "library directory")
    files = [_outline_file(candidate,
                           candidate.relative_to(root).as_posix(),
                           max_depth)
             for candidate in _markdown_files(root)]
    if not files:
        raise SkillpackError(
            f"no Markdown files to outline in {path} "
            "(symlinks are not followed, caches are excluded)")
    return OutlineReport(path=str(path), kind=kind,
                         max_depth=max_depth, files=files)


def render_outline(report: OutlineReport) -> str:
    """The outline as text: one block per file, sections nested."""
    summary = report.summary
    lines = [f"{report.path} ({report.kind}): "
             f"{summary['files']} file(s), "
             f"{summary['sections']} section(s), "
             f"{summary['words']} word(s)"]

    def draw(sections: list[OutlineSection], depth: int) -> None:
        for section in sections:
            lines.append(
                f"{'  ' * (depth + 1)}{'#' * section.level} "
                f"{section.text} (#{section.anchor}) — "
                f"{section.words} own / {section.total_words} total "
                f"word(s), line {section.line}")
            draw(section.children, depth + 1)

    for file in report.files:
        if file.error:
            lines.append(f"{file.path} — error: {file.error}")
            continue
        lines.append(f"{file.path} — {file.total_words} word(s), "
                     f"{file.listed_sections} section(s)")
        if file.preamble_words:
            lines.append(f"  (preamble: {file.preamble_words} word(s) "
                         "before the first heading)")
        if file.sections:
            draw(file.sections, 0)
        elif file.heading_count:
            lines.append("  (all headings are deeper than "
                         f"--max-depth {report.max_depth})")
        else:
            lines.append("  (no headings)")
    if summary["errors"]:
        lines.append(f"{summary['errors']} file(s) could not be read")
    return "\n".join(lines) + "\n"
