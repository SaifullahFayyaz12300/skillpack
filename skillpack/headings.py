"""Inventory Markdown headings and check heading hierarchy health.

``toc`` lists headings for a table of contents, ``outline``
measures the sections under them, and ``anchors`` checks links
against them, but none of them asks whether the hierarchy itself
is sound. ``headings`` is that close look, over every Markdown
file under a skill folder or a library directory (or one single
Markdown file)::

    skills/alpha (skill): 2 file(s), 6 heading(s), 2 h1(s), 1 skipped level(s), 1 multiple h1(s), 0 empty, 2 issue(s), 0 error(s)
    SKILL.md — 4 heading(s), 2 issue(s)
      H1 'Alpha' (line 5, atx)
        H3 'Deep dive' (line 9, atx) [skipped level]
      H1 'Again' (line 15, setext) [multiple h1]
      issue line 9: heading level jumps from h1 to h3, skipping h2; deepen one level at a time or raise this heading
      issue line 15: second h1 heading in one file (first at line 5); a document should have one h1 title

Headings are ATX (``#`` … ``######``, up to three spaces of
indent, closing hashes stripped) plus single-line Setext (a plain
text line underlined by ``===`` for h1 or ``---`` for h2), with
inline formatting reduced to plain text as in ``toc``. Empty
headings — ``##`` with no text, closing hashes only, or text that
reduces to nothing, such as an image with no alt text — are
inventoried too, where ``anchors``/``toc`` pass over them.

Defects are reported as issues with line numbers: a heading that
deepens by more than one level from the heading before it
(``skipped_level``, h1 straight to h3 say), a second or later h1
in one file (``multiple_h1``), and an empty heading
(``empty_heading``). Jumping back up any number of levels is
fine — h4 straight back to h2 simply closes sections — and so is
deepening by exactly one; only the skipped step is flagged. The
first heading in a file sets the starting level and is never a
skip by itself, so a fragment file that begins at h2 is not
faulted for it, but every later deepening is measured against
the heading before it. Frontmatter, fenced code blocks, and HTML
comments are skipped — a heading shown as an example is not a
heading. ``--strict`` turns any issue into exit 1 for CI.

``PATH`` is one skill folder (it contains ``SKILL.md``), a library
directory whose immediate, non-hidden subfolders containing
``SKILL.md`` are its skills (as with ``anchors``/``footnotes``;
every Markdown file under it is scanned), or a single
``.md``/``.markdown`` file. Hierarchy is checked per file:
headings never nest across files. Symlinks are never followed — a
symlinked ``PATH``, file, or folder is refused or skipped — and
caches (``__pycache__``, ``.git``, ``.pytest_cache``) are
excluded. A file that cannot be read as UTF-8 is reported as an
error on that file and never stops the rest; a missing path, a
non-Markdown file, or a library with no skill folders is an error
for the whole command. Nothing is written unless an output file
is given, and that write is atomic (temporary file in the same
folder, then rename, keeping an existing file's permissions),
refuses a symlinked destination, and refuses to overwrite any
scanned source file — a report must never destroy the document it
checks.
"""

from __future__ import annotations

import json
import os
import re
import stat
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .core import SkillpackError
from .images import _mask_comments, _visible_lines
from .outline import (_MARKDOWN_SUFFIXES, _NOT_SETEXT_TEXT_RE,
                      _SETEXT_RE, _markdown_files)
from .toc import _HEADING_RE, _plain_text
from .validate import SKILL_FILENAME

_CLOSING_ONLY_RE = re.compile(r"#+[ \t]*$")


@dataclass
class HeadingIssue:
    """One defect in a heading hierarchy: what, and where."""

    line: int  # 1-based
    kind: str  # skipped_level | multiple_h1 | empty_heading
    message: str

    def to_dict(self) -> dict:
        return {"line": self.line, "kind": self.kind,
                "message": self.message}


@dataclass
class Heading:
    """One Markdown heading in a file."""

    source: str  # root-relative POSIX path; "" for bare text
    line: int  # 1-based (the text line, for Setext)
    level: int  # 1-6
    text: str  # plain text, inline formatting reduced; "" if empty
    style: str  # "atx" | "setext"

    @property
    def empty(self) -> bool:
        return not self.text

    @property
    def words(self) -> int:
        return len(self.text.split())

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "line": self.line,
            "level": self.level,
            "text": self.text,
            "style": self.style,
            "words": self.words,
            "empty": self.empty,
        }


@dataclass
class HeadingsFile:
    """One Markdown file's headings and hierarchy issues."""

    path: str  # root-relative POSIX path; the file name for one file
    headings: list[Heading] = field(default_factory=list)
    issues: list[HeadingIssue] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "headings": [heading.to_dict()
                         for heading in self.headings],
            "issues": [issue.to_dict() for issue in self.issues],
            "error": self.error,
        }


@dataclass
class HeadingsReport:
    """Headings of one file, one skill, or a whole library."""

    path: str
    kind: str  # "file" | "skill" | "library"
    files: list[HeadingsFile] = field(default_factory=list)

    @property
    def headings(self) -> list[Heading]:
        return [heading for file in self.files
                for heading in file.headings]

    @property
    def issues(self) -> list[HeadingIssue]:
        return [issue for file in self.files for issue in file.issues]

    @property
    def any_issues(self) -> bool:
        return any(file.issues for file in self.files)

    @property
    def summary(self) -> dict:
        headings = self.headings
        summary = {
            "files": len(self.files),
            "headings": len(headings),
            "empty_headings": sum(1 for heading in headings
                                  if heading.empty),
            "skipped_levels": sum(
                1 for issue in self.issues
                if issue.kind == "skipped_level"),
            "multiple_h1": sum(
                1 for issue in self.issues
                if issue.kind == "multiple_h1"),
            "files_without_headings": sum(
                1 for file in self.files
                if not file.headings and not file.error),
            "files_with_issues": sum(
                1 for file in self.files if file.issues),
            "issues": sum(len(file.issues) for file in self.files),
            "errors": sum(1 for file in self.files if file.error),
        }
        for level in range(1, 7):
            summary[f"h{level}"] = sum(
                1 for heading in headings if heading.level == level)
        for style in ("atx", "setext"):
            summary[style] = sum(
                1 for heading in headings if heading.style == style)
        return summary

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "kind": self.kind,
            "summary": self.summary,
            "files": [file.to_dict() for file in self.files],
        }


def _heading_text(raw: str | None) -> str:
    """Plain text of a heading's raw inline content ("" if empty)."""
    if raw is None or _CLOSING_ONLY_RE.match(raw.strip()):
        return ""
    return _plain_text(raw)


def check_headings(text: str, *, source: str = "") -> HeadingsFile:
    """The headings in one Markdown document, hierarchy checked.

    Each heading is tagged with *source*. (Named ``check_`` rather
    than ``extract_`` because ``toc`` already exports an
    ``extract_headings`` for table-of-contents entries.) Empty
    headings are kept, deepening by more than one level from the
    previous heading is a ``skipped_level`` issue, a second h1 is
    a ``multiple_h1`` issue, and jumping back up any number of
    levels is fine. Frontmatter, fenced code blocks, and HTML
    comments are skipped.
    """
    lines = text.splitlines()
    visible = _mask_comments(_visible_lines(lines))
    file = HeadingsFile(path=source)

    def add(level: int, raw: str | None, lineno: int,
            style: str) -> None:
        file.headings.append(Heading(
            source=source, line=lineno, level=level,
            text=_heading_text(raw), style=style))

    index = 0
    while index < len(visible):
        line = visible[index]
        if line is None:
            index += 1
            continue
        match = _HEADING_RE.match(line)
        if match:
            add(len(match.group(1)), match.group(2), index + 1,
                "atx")
            index += 1
            continue
        # Single-line Setext: a plain text line underlined by ===/---.
        if index + 1 < len(visible) and visible[index + 1] is not None \
                and not _NOT_SETEXT_TEXT_RE.match(line):
            underline = _SETEXT_RE.match(visible[index + 1])
            if underline:
                add(1 if underline.group(1).startswith("=") else 2,
                    line, index + 1, "setext")
                index += 2
                continue
        index += 1

    first_h1: Heading | None = None
    h1_count = 0
    previous: Heading | None = None
    for heading in file.headings:
        if heading.empty:
            file.issues.append(HeadingIssue(
                line=heading.line, kind="empty_heading",
                message=f"h{heading.level} heading has no text; "
                        "give it a title or remove it"))
        if heading.level == 1:
            h1_count += 1
            if first_h1 is None:
                first_h1 = heading
            else:
                ordinal = {2: "second", 3: "third"}.get(
                    h1_count, f"{h1_count}th")
                file.issues.append(HeadingIssue(
                    line=heading.line, kind="multiple_h1",
                    message=f"{ordinal} h1 heading in one file "
                            f"(first at line {first_h1.line}); a "
                            "document should have one h1 title"))
        if previous is not None \
                and heading.level > previous.level + 1:
            skipped = ", ".join(
                f"h{level}" for level in range(
                    previous.level + 1, heading.level))
            file.issues.append(HeadingIssue(
                line=heading.line, kind="skipped_level",
                message=f"heading level jumps from "
                        f"h{previous.level} to h{heading.level}, "
                        f"skipping {skipped}; deepen one level "
                        "at a time or raise this heading"))
        previous = heading

    file.issues.sort(key=lambda issue: (issue.line, issue.kind))
    return file


def _headings_file(path: Path, label: str) -> HeadingsFile:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return HeadingsFile(path=label,
                            error=f"could not read: {exc}")
    file = check_headings(text, source=label)
    file.path = label
    return file


def build_headings(path: str | Path) -> HeadingsReport:
    """Check headings in the file, skill, or library at *path*.

    Per-file read problems are reported on that file and never
    stop the rest. A missing path, a symlinked path, a file that
    is not Markdown, a directory that is neither a skill nor a
    library with skill folders, or a folder with no readable
    Markdown files (only symlinked ones, say) raises
    :class:`SkillpackError`. Nothing is written.
    """
    root = Path(path).expanduser()
    if root.is_symlink():
        raise SkillpackError(
            f"refusing to follow a symlink: {path}")
    if root.is_file():
        if root.suffix.lower() not in _MARKDOWN_SUFFIXES:
            raise SkillpackError(
                f"not a Markdown file: {path} — pass a .md file, a "
                "skill folder, or a library directory")
        return HeadingsReport(
            path=str(path), kind="file",
            files=[_headings_file(root, root.name)])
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
    candidates = _markdown_files(root)
    if not candidates:
        raise SkillpackError(
            f"no Markdown files to scan in {path} "
            "(symlinks are not followed, caches are excluded)")
    return HeadingsReport(
        path=str(path), kind=kind,
        files=[_headings_file(candidate,
                              candidate.relative_to(root).as_posix())
               for candidate in candidates])


def render_headings(report: HeadingsReport) -> str:
    """The report as text: one section per file, headings indented
    by level so the hierarchy (and its breaks) is visible."""
    summary = report.summary
    lines = [f"{report.path} ({report.kind}): "
             f"{summary['files']} file(s), "
             f"{summary['headings']} heading(s), "
             f"{summary['h1']} h1(s), "
             f"{summary['skipped_levels']} skipped level(s), "
             f"{summary['multiple_h1']} multiple h1(s), "
             f"{summary['empty_headings']} empty, "
             f"{summary['issues']} issue(s), "
             f"{summary['errors']} error(s)"]
    for file in report.files:
        if file.error:
            lines.append(f"{file.path} — error: {file.error}")
            continue
        lines.append(f"{file.path} — {len(file.headings)} "
                     f"heading(s), {len(file.issues)} issue(s)")
        if not file.headings:
            lines.append("  (no headings)")
        h1_seen = 0
        previous: Heading | None = None
        for heading in file.headings:
            indent = "  " + "  " * (heading.level - 1)
            preview = heading.text
            if len(preview) > 80:
                preview = preview[:77].rstrip() + "..."
            line = (f"{indent}H{heading.level} {preview!r} "
                    f"(line {heading.line}, {heading.style})")
            if heading.empty:
                line += " [empty]"
            if heading.level == 1:
                h1_seen += 1
                if h1_seen > 1:
                    line += " [multiple h1]"
            if previous is not None \
                    and heading.level > previous.level + 1:
                line += " [skipped level]"
            lines.append(line)
            previous = heading
        for issue in file.issues:
            lines.append(f"  issue line {issue.line}: "
                         f"{issue.message}")
    if summary["errors"]:
        lines.append(f"{summary['errors']} file(s) could not be read")
    return "\n".join(lines) + "\n"


def _is_source(report: HeadingsReport, destination: Path) -> bool:
    """True when *destination* is a file the report was built from."""
    root = Path(report.path).expanduser()
    try:
        resolved = destination.resolve()
    except OSError:
        return False
    candidates = [root]
    if report.kind == "file":
        candidates.extend(
            root.parent / file.path for file in report.files)
    else:
        candidates.extend(root / file.path for file in report.files)
    for candidate in candidates:
        try:
            if resolved == candidate.resolve():
                return True
        except OSError:
            continue
        # Same inode under a different name (hard link) is still
        # the source file.
        try:
            if destination.exists() and candidate.exists() \
                    and os.path.samefile(destination, candidate):
                return True
        except OSError:
            continue
    return False


def write_headings(report: HeadingsReport, output: str | Path, *,
                   as_json: bool = False) -> Path:
    """Write *report* to *output* atomically; return the file.

    Text by default, the ``--json`` shape with *as_json*. Parent
    folders are created and an existing file is overwritten,
    keeping its permissions; a symlinked destination is refused —
    symlinks are never followed — and so is any destination that
    is one of the scanned source files. The write goes to a
    temporary file in the same folder and is renamed over the
    destination, so a failure never leaves a half-written report.
    Raises :class:`SkillpackError` on refusal or write failure.
    """
    destination = Path(output).expanduser()
    if destination.is_symlink():
        raise SkillpackError(
            f"refusing to write through a symlink: {output}")
    if _is_source(report, destination):
        raise SkillpackError(
            f"refusing to overwrite a scanned source file: {output}")
    text = (json.dumps(report.to_dict(), indent=2) + "\n" if as_json
            else render_headings(report))
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        mode = (stat.S_IMODE(destination.stat().st_mode)
                if destination.exists() else None)
        handle, tmp_name = tempfile.mkstemp(
            dir=destination.parent,
            prefix=f".{destination.name}.", suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8",
                           newline="") as tmp:
                tmp.write(text)
            if mode is not None:
                os.chmod(tmp_name, mode)
            os.replace(tmp_name, destination)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
    except OSError as exc:
        raise SkillpackError(
            f"could not write {output}: {exc}") from exc
    return destination
