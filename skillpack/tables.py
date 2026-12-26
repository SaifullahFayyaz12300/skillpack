"""Extract Markdown tables from a skill, library, or Markdown file.

``outline`` shows headings and ``codeblocks`` extracts fenced code;
``tables`` does the same for GitHub-flavoured Markdown tables, which
skills use for decision matrices, option lists, and checklists that
are hard to reuse while they are only prose::

    skills/alpha (skill): 2 file(s), 1 table(s), 3 row(s), 0 issue(s)
    SKILL.md — 1 table(s)
      lines 9-13, 2 column(s), 3 row(s), alignments: left, right
      | Option | Cost |
      | Fast | 10 |
      ...

A table is a header line containing a pipe, a delimiter line whose
cells are dashes with optional alignment colons (``---``, ``:---``,
``---:``, ``:---:``), then body rows: consecutive non-blank lines
containing a pipe. Leading/trailing pipes are optional and up to
three leading spaces are allowed. An escaped pipe (``\\|``) is cell
text, not a delimiter, and a pipe inside a matched backtick code
span does not split a cell either; cell text is otherwise kept as
written (inline Markdown included), stripped of surrounding space.

Extraction is rectangular and honest about defects instead of
dropping them: a body row with too few cells is padded with empty
cells, one with too many is truncated to the header width, and
either is recorded as a ``ragged_row`` issue with its line number.
A delimiter row whose cell count differs from the header is
normalised the same way and recorded as ``delimiter_mismatch``;
empty header cells beyond the first (corner) column and duplicate
headers (compared
case-insensitively) are ``empty_header`` / ``duplicate_header``
issues. ``--strict`` turns any issue into exit 1 for CI, so a table
that would render crooked on GitHub fails the check.

``PATH`` is one skill folder (it contains ``SKILL.md``), a library
directory whose immediate, non-hidden subfolders containing
``SKILL.md`` are its skills (as with ``codeblocks``/``outline``;
every Markdown file under it is scanned), or a single
``.md``/``.markdown`` file. Frontmatter and fenced code blocks are
skipped — a table shown as an example inside a fence is not data.
Symlinks are never followed — a symlinked ``PATH``, file, or folder
is refused or skipped, never read through — and caches
(``__pycache__``, ``.git``, ``.pytest_cache``) are excluded. A file
that cannot be read as UTF-8 is reported as an error on that file
and never stops the rest; a missing path, a non-Markdown file, or a
library with no skill folders is an error for the whole command.
Nothing is written unless an output file is given, and that write
is atomic (temporary file in the same folder, then rename, keeping
an existing file's permissions) and refuses a symlinked
destination.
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
from .outline import _MARKDOWN_SUFFIXES, _markdown_files
from .toc import _FENCE_RE, _body_start
from .validate import SKILL_FILENAME

_DELIMITER_CELL_RE = re.compile(r"^:?-+:?$")
_HEADING_RE = re.compile(r"^ {0,3}#{1,6}(?:\s|$)")


@dataclass
class TableIssue:
    """One defect in a table: what, and on which line."""

    line: int  # 1-based
    kind: str  # ragged_row | delimiter_mismatch | empty_header |
    #            duplicate_header
    message: str

    def to_dict(self) -> dict:
        return {"line": self.line, "kind": self.kind,
                "message": self.message}


@dataclass
class MarkdownTable:
    """One extracted table, rectangular: every row header-width."""

    source: str  # root-relative POSIX path; "" for bare text
    start_line: int  # 1-based line of the header row
    end_line: int  # 1-based line of the last body row (or delimiter)
    headers: list[str] = field(default_factory=list)
    alignments: list[str] = field(default_factory=list)
    # "left" | "center" | "right" | "none", one per column
    rows: list[list[str]] = field(default_factory=list)
    issues: list[TableIssue] = field(default_factory=list)

    @property
    def columns(self) -> int:
        return len(self.headers)

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "headers": list(self.headers),
            "alignments": list(self.alignments),
            "rows": [list(row) for row in self.rows],
            "issues": [issue.to_dict() for issue in self.issues],
        }


@dataclass
class TablesFile:
    """One Markdown file's tables (or why it could not be read)."""

    path: str  # root-relative POSIX path; the file name for one file
    tables: list[MarkdownTable] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "tables": [table.to_dict() for table in self.tables],
            "error": self.error,
        }


@dataclass
class TablesReport:
    """Tables of one file, one skill, or a whole library."""

    path: str
    kind: str  # "file" | "skill" | "library"
    files: list[TablesFile] = field(default_factory=list)

    @property
    def tables(self) -> list[MarkdownTable]:
        return [table for file in self.files for table in file.tables]

    @property
    def any_issues(self) -> bool:
        return any(table.issues for table in self.tables)

    @property
    def summary(self) -> dict:
        tables = self.tables
        return {
            "files": len(self.files),
            "tables": len(tables),
            "rows": sum(len(table.rows) for table in tables),
            "columns": sum(table.columns for table in tables),
            "cells": sum(len(table.rows) * table.columns
                         for table in tables),
            "issues": sum(len(table.issues) for table in tables),
            "errors": sum(1 for file in self.files if file.error),
        }

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "kind": self.kind,
            "summary": self.summary,
            "files": [file.to_dict() for file in self.files],
        }


def _split_row(line: str) -> list[str] | None:
    """Split one table row line into stripped cell texts.

    Returns ``None`` when the line has no unescaped pipe outside a
    code span (so it cannot be a header or body row). Escaped pipes
    become literal ``|`` in the cell; other backslashes are kept.
    """
    text = line.strip()
    cells: list[str] = []
    current: list[str] = []
    code_ticks = 0  # length of the open code span's backtick run
    saw_pipe = False
    index = 0
    while index < len(text):
        char = text[index]
        if char == "\\" and index + 1 < len(text) \
                and text[index + 1] == "|":
            current.append("|")
            index += 2
            continue
        if char == "`":
            run = 1
            while index + run < len(text) \
                    and text[index + run] == "`":
                run += 1
            if code_ticks == 0:
                code_ticks = run
            elif run == code_ticks:
                code_ticks = 0
            current.append("`" * run)
            index += run
            continue
        if char == "|" and code_ticks == 0:
            saw_pipe = True
            cells.append("".join(current))
            current = []
            index += 1
            continue
        current.append(char)
        index += 1
    if not saw_pipe:
        return None
    cells.append("".join(current))
    # Optional leading/trailing pipes produce empty edge cells.
    if cells and not cells[0].strip() and text.startswith("|"):
        cells.pop(0)
    if cells and not cells[-1].strip() and text.endswith("|") \
            and not text.endswith("\\|"):
        cells.pop()
    return [cell.strip() for cell in cells]


def _alignments(line: str) -> list[str] | None:
    """Alignments from a delimiter line, or ``None`` if not one.

    A delimiter line is cells of dashes with optional colons; a
    single column needs no pipe (``---`` under ``a | b`` is a
    one-cell delimiter, reported as a mismatch, not a Setext
    heading, because the header above it contains a pipe).
    """
    text = line.strip()
    if not text or len(line) - len(line.lstrip(" ")) > 3:
        return None
    cells = _split_row(line)
    if cells is None:
        cells = [text]
    alignments = []
    for cell in cells:
        if not _DELIMITER_CELL_RE.match(cell):
            return None
        left = cell.startswith(":")
        right = cell.endswith(":")
        alignments.append(
            "center" if left and right else
            "left" if left else "right" if right else "none")
    return alignments or None


def _fit(cells: list[str], width: int) -> list[str]:
    """*cells* padded with empties / truncated to *width*."""
    return (cells + [""] * width)[:width]


def extract_tables(text: str, *, source: str = "") -> list[MarkdownTable]:
    """The Markdown tables in one document's *text*, in order.

    Each table is tagged with *source*. Frontmatter and fenced code
    blocks are skipped. Rows are normalised to the header width;
    every normalisation and every empty/duplicate header is an
    issue on the table (see the module docstring).
    """
    lines = text.splitlines()
    tables: list[MarkdownTable] = []
    fence_char = ""
    fence_len = 0
    index = _body_start(lines)
    while index < len(lines):
        line = lines[index]
        match = _FENCE_RE.match(line)
        if fence_char:
            if match and match.group(1)[0] == fence_char \
                    and len(match.group(1)) >= fence_len \
                    and not match.group(2).strip():
                fence_char = ""
            index += 1
            continue
        if match and not (match.group(1)[0] == "`"
                          and "`" in match.group(2)):
            fence_char = match.group(1)[0]
            fence_len = len(match.group(1))
            index += 1
            continue
        headers = (_split_row(line)
                   if len(line) - len(line.lstrip(" ")) <= 3
                   and not _HEADING_RE.match(line) else None)
        alignments = (_alignments(lines[index + 1])
                      if headers and index + 1 < len(lines) else None)
        if not headers or alignments is None:
            index += 1
            continue
        width = len(headers)
        issues: list[TableIssue] = []
        if len(alignments) != width:
            issues.append(TableIssue(
                line=index + 2, kind="delimiter_mismatch",
                message=f"delimiter row has {len(alignments)} "
                        f"cell(s), header has {width}"))
            alignments = _fit(alignments, width) \
                if len(alignments) < width else alignments[:width]
            alignments = [a or "none" for a in alignments]
        seen: dict[str, int] = {}
        for position, header in enumerate(headers, start=1):
            if not header and position > 1:
                # An empty first header is the usual corner cell
                # of a matrix table, not a defect.
                issues.append(TableIssue(
                    line=index + 1, kind="empty_header",
                    message=f"column {position} has an empty header"))
            elif header.casefold() in seen:
                issues.append(TableIssue(
                    line=index + 1, kind="duplicate_header",
                    message=f"header {header!r} repeats column "
                            f"{seen[header.casefold()]}"))
            else:
                seen[header.casefold()] = position
        rows: list[list[str]] = []
        end = index + 2  # 0-based index past the delimiter line
        while end < len(lines):
            row_line = lines[end]
            if not row_line.strip() or _FENCE_RE.match(row_line) \
                    or _HEADING_RE.match(row_line) \
                    or len(row_line) - len(row_line.lstrip(" ")) > 3:
                break
            cells = _split_row(row_line)
            if cells is None:
                break
            if len(cells) != width:
                issues.append(TableIssue(
                    line=end + 1, kind="ragged_row",
                    message=f"row has {len(cells)} cell(s), "
                            f"header has {width}"))
            rows.append(_fit(cells, width))
            end += 1
        tables.append(MarkdownTable(
            source=source, start_line=index + 1, end_line=end,
            headers=headers, alignments=alignments, rows=rows,
            issues=issues))
        index = end
    return tables


def _tables_file(path: Path, label: str) -> TablesFile:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return TablesFile(path=label, error=f"could not read: {exc}")
    return TablesFile(path=label,
                      tables=extract_tables(text, source=label))


def build_tables(path: str | Path) -> TablesReport:
    """Extract tables from the file, skill, or library at *path*.

    Per-file read problems are reported on that file and never stop
    the rest. A missing path, a symlinked path, a file that is not
    Markdown, a directory that is neither a skill nor a library with
    skill folders, or a folder with no readable Markdown files
    (only symlinked ones, say) raises :class:`SkillpackError`.
    Nothing is written.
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
        return TablesReport(
            path=str(path), kind="file",
            files=[_tables_file(root, root.name)])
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
    files = [_tables_file(candidate,
                          candidate.relative_to(root).as_posix())
             for candidate in _markdown_files(root)]
    if not files:
        raise SkillpackError(
            f"no Markdown files to scan in {path} "
            "(symlinks are not followed, caches are excluded)")
    return TablesReport(path=str(path), kind=kind, files=files)


def _render_row(cells: list[str]) -> str:
    escaped = [cell.replace("|", "\\|") for cell in cells]
    return "      | " + " | ".join(escaped) + " |"


def render_tables(report: TablesReport) -> str:
    """The report as text: one section per file, tables re-drawn.

    Header and body rows are shown as Markdown rows (pipes in cell
    text re-escaped, padded cells empty), each table under a header
    with its line range, shape, and alignments; issues follow the
    table they belong to.
    """
    summary = report.summary
    lines = [f"{report.path} ({report.kind}): "
             f"{summary['files']} file(s), "
             f"{summary['tables']} table(s), "
             f"{summary['rows']} row(s), "
             f"{summary['issues']} issue(s)"]
    for file in report.files:
        if file.error:
            lines.append(f"{file.path} — error: {file.error}")
            continue
        lines.append(f"{file.path} — {len(file.tables)} table(s)")
        if not file.tables:
            lines.append("  (no tables)")
        for table in file.tables:
            lines.append(
                f"  lines {table.start_line}-{table.end_line}, "
                f"{table.columns} column(s), "
                f"{len(table.rows)} row(s), alignments: "
                f"{', '.join(table.alignments)}")
            lines.append(_render_row(table.headers))
            lines.extend(_render_row(row) for row in table.rows)
            lines.extend(
                f"  issue line {issue.line}: {issue.message}"
                for issue in table.issues)
    if summary["errors"]:
        lines.append(f"{summary['errors']} file(s) could not be read")
    return "\n".join(lines) + "\n"


def write_tables(report: TablesReport, output: str | Path, *,
                 as_json: bool = False) -> Path:
    """Write *report* to *output* atomically; return the file.

    Text by default, the ``--json`` shape with *as_json*. Parent
    folders are created and an existing file is overwritten,
    keeping its permissions; a symlinked destination is refused —
    symlinks are never followed. The write goes to a temporary
    file in the same folder and is renamed over the destination,
    so a failure never leaves a half-written report. Raises
    :class:`SkillpackError` on refusal or write failure.
    """
    destination = Path(output).expanduser()
    if destination.is_symlink():
        raise SkillpackError(
            f"refusing to write through a symlink: {output}")
    text = (json.dumps(report.to_dict(), indent=2) + "\n" if as_json
            else render_tables(report))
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
