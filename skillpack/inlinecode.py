"""Inventory Markdown inline code and check code-span health.

``codeblocks`` extracts the fenced blocks, but nothing looks
at the inline code inside the prose — the `` `command` `` and
`` `file.md` `` mentions a reader copies. One stray backtick
quietly turns the rest of a paragraph into monospace, and an
empty span renders as nothing at all. ``inline-code`` is that
close look, over every Markdown file under a skill folder or
a library directory (or one single Markdown file)::

    skills/alpha (skill): 2 file(s), 5 span(s), 4 single, 1 double, 0 longer, 1 empty, 2 issue(s), 0 error(s)
    SKILL.md — 5 span(s), 2 issue(s)
      line 9 ` 'skillpack validate' [single]
      line 11 `` '`tick`' [double]
      line 13 ` '' [single] [empty]
      issue line 13: empty code span '` `' has nothing inside it; give it text or remove the backticks
      issue line 15: unbalanced '`' never closes; add the closing '`' or escape it as '\\`'

Spans follow Markdown's own pairing rule: a run of backticks
opens a span and the next run of exactly the same length
closes it, so `` ``code with a ` tick`` `` is one double
span and a run of a different length inside a span is just
text. Each span is listed with its line range, column,
backtick count, and text, with Markdown's normalisation
applied (line breaks become spaces, and one padding space is
stripped from each end when both ends are padded, so
`` `` `code` `` `` reads as `` `code` ``). Defects are
reported as issues with line numbers: a backtick run that
never pairs up (``unbalanced_backtick`` — `` `code`` with no
close), a span with nothing inside it (``empty_code_span``
— `` ` ` `` or `` `` `` ``), and a span that crosses a blank
line (``code_span_spans_blank_line`` — renderers end the
paragraph there, so the backticks usually pair with
something unintended or not at all).

Frontmatter, fenced code blocks, HTML comments, and
backslash-escaped backticks (``\\`not code\\```) are skipped —
code shown as an example is not code. ``--strict`` turns any
issue into exit 1 for CI.

``PATH`` is one skill folder (it contains ``SKILL.md``), a
library directory whose immediate, non-hidden subfolders
containing ``SKILL.md`` are its skills (as with
``emphasis``/``blockquotes``; every Markdown file under it
is scanned), or a single ``.md``/``.markdown`` file. Inline
code is checked per file: nothing carries across files.
Symlinks are never followed — a symlinked ``PATH``, file, or
folder is refused or skipped — and caches (``__pycache__``,
``.git``, ``.pytest_cache``) are excluded. A file that
cannot be read as UTF-8 is reported as an error on that
file and never stops the rest; a missing path, a
non-Markdown file, or a library with no skill folders is
an error for the whole command. Nothing is written unless
an output file is given, and that write is atomic
(temporary file in the same folder, then rename, keeping
an existing file's permissions), refuses a symlinked
destination, and refuses to overwrite any scanned source
file — a report must never destroy the document it checks.
"""

from __future__ import annotations

import json
import re
import os
import stat
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .core import SkillpackError
from .images import _visible_lines
from .outline import _MARKDOWN_SUFFIXES, _markdown_files
from .validate import SKILL_FILENAME

#: Span kinds, by backtick-run length, as named on each span.
INLINE_CODE_KINDS = ("single", "double", "longer")


def _kind(ticks: int) -> str:
    return {1: "single", 2: "double"}.get(ticks, "longer")


@dataclass
class InlineCodeIssue:
    """One defect in the inline code: what, and where."""

    line: int  # 1-based
    kind: str  # unbalanced_backtick | empty_code_span
    #            | code_span_spans_blank_line
    message: str

    def to_dict(self) -> dict:
        return {"line": self.line, "kind": self.kind,
                "message": self.message}


@dataclass
class InlineCodeSpan:
    """One Markdown inline code span in a file."""

    source: str  # root-relative POSIX path; "" for bare text
    line: int  # 1-based line of the opening backticks
    end_line: int  # 1-based line of the closing backticks
    column: int  # 1-based column of the opening backticks
    ticks: int  # backticks in each delimiter run
    text: str  # normalised inner text, as a renderer shows it

    @property
    def kind(self) -> str:
        return _kind(self.ticks)

    @property
    def empty(self) -> bool:
        return not self.text.strip()

    @property
    def chars(self) -> int:
        return len(self.text)

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "line": self.line,
            "end_line": self.end_line,
            "column": self.column,
            "ticks": self.ticks,
            "kind": self.kind,
            "text": self.text,
            "chars": self.chars,
            "empty": self.empty,
        }


@dataclass
class InlineCodeFile:
    """One Markdown file's inline code spans and issues."""

    path: str  # root-relative POSIX path; the file name for one file
    spans: list[InlineCodeSpan] = field(default_factory=list)
    issues: list[InlineCodeIssue] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "spans": [span.to_dict() for span in self.spans],
            "issues": [issue.to_dict() for issue in self.issues],
            "error": self.error,
        }


@dataclass
class InlineCodeReport:
    """Inline code of one file, one skill, or a whole library."""

    path: str
    kind: str  # "file" | "skill" | "library"
    files: list[InlineCodeFile] = field(default_factory=list)

    @property
    def spans(self) -> list[InlineCodeSpan]:
        return [span for file in self.files for span in file.spans]

    @property
    def issues(self) -> list[InlineCodeIssue]:
        return [issue for file in self.files
                for issue in file.issues]

    @property
    def any_issues(self) -> bool:
        return any(file.issues for file in self.files)

    @property
    def summary(self) -> dict:
        spans = self.spans
        return {
            "files": len(self.files),
            "spans": len(spans),
            "single": sum(1 for span in spans if span.ticks == 1),
            "double": sum(1 for span in spans if span.ticks == 2),
            "longer": sum(1 for span in spans if span.ticks > 2),
            "empty": sum(1 for issue in self.issues
                         if issue.kind == "empty_code_span"),
            "unbalanced": sum(
                1 for issue in self.issues
                if issue.kind == "unbalanced_backtick"),
            "blank_line_spans": sum(
                1 for issue in self.issues
                if issue.kind == "code_span_spans_blank_line"),
            "files_without_code": sum(
                1 for file in self.files
                if not file.spans and not file.error),
            "files_with_issues": sum(
                1 for file in self.files if file.issues),
            "issues": sum(len(file.issues) for file in self.files),
            "errors": sum(1 for file in self.files if file.error),
        }

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "kind": self.kind,
            "summary": self.summary,
            "files": [file.to_dict() for file in self.files],
        }


def _escaped(text: str, index: int) -> bool:
    """True when *text[index]* is backslash-escaped."""
    backslashes = 0
    index -= 1
    while index >= 0 and text[index] == "\\":
        backslashes += 1
        index -= 1
    return backslashes % 2 == 1


def _normalise(raw: str) -> str:
    """Inner span text as a renderer shows it.

    Line breaks become spaces; when the result both begins
    and ends with a space and is not all spaces, one space is
    stripped from each end (the `` `` `code` `` `` idiom).
    """
    text = raw.replace("\r\n", " ").replace("\n", " ") \
              .replace("\r", " ")
    if len(text) >= 2 and text.startswith(" ") \
            and text.endswith(" ") and text.strip():
        text = text[1:-1]
    return text



_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)


def _runs(text: str) -> list[tuple[int, int]]:
    """Every unescaped backtick run in *text*: (start, length)."""
    runs = []
    index = 0
    while index < len(text):
        if text[index] != "`" or _escaped(text, index):
            index += 1
            continue
        end = index
        while end < len(text) and text[end] == "`":
            end += 1
        runs.append((index, end - index))
        index = end
    return runs


def _span_ranges(text: str) -> list[tuple[int, int]]:
    """(start, end) of each paired code span in *text*."""
    runs = _runs(text)
    ranges = []
    position = 0
    while position < len(runs):
        start, ticks = runs[position]
        closer = next(
            (later for later in range(position + 1, len(runs))
             if runs[later][1] == ticks),
            None)
        if closer is None:
            position += 1
            continue
        ranges.append((start, runs[closer][0] + ticks))
        position = closer + 1
    return ranges


def _mask_comments_outside_code(text: str) -> str:
    """Blank HTML comments, keeping ones shown inside code.

    A comment written as inline code (`` `<!-- marker -->` ``)
    is text a reader copies, not a comment; blanking it would
    leave a phantom empty span. Comments elsewhere are
    blanked (newlines kept) so backticks inside them are
    never counted.
    """
    spans = _span_ranges(text)
    chars = list(text)
    for match in _COMMENT_RE.finditer(text):
        if any(start <= match.start() < end
               for start, end in spans):
            continue
        for position in range(match.start(), match.end()):
            if chars[position] != "\n":
                chars[position] = " "
    return "".join(chars)

def check_inline_code(text: str, *,
                      source: str = "") -> InlineCodeFile:
    """The inline code in one Markdown document, spans checked.

    Each span is tagged with *source*. Unbalanced backtick
    runs, empty code spans, and spans crossing a blank line
    are issues. Frontmatter, fenced code, HTML comments, and
    escaped backticks are skipped.
    """
    lines = text.splitlines()
    visible = _visible_lines(lines)
    file = InlineCodeFile(path=source)
    # Paragraph breaks: blank lines and masked-out lines
    # (frontmatter/fences) all end a block.
    breaks = set()
    masked: list[str] = []
    for index, raw_line in enumerate(visible):
        if raw_line is None:
            breaks.add(index + 1)
            masked.append("")
            continue
        if not raw_line.strip():
            breaks.add(index + 1)
        masked.append(raw_line)
    joined = _mask_comments_outside_code("\n".join(masked))
    line_starts = []
    offset = 0
    for line in masked:
        line_starts.append(offset)
        offset += len(line) + 1

    def line_of(position: int) -> int:
        line = 1
        for number, start in enumerate(line_starts, start=1):
            if start > position:
                break
            line = number
        return line

    runs = _runs(joined)

    # Pair each opener with the next run of exactly the same
    # length, as renderers do; runs inside a span are text.
    position = 0
    while position < len(runs):
        start, ticks = runs[position]
        closer = next(
            (later for later in range(position + 1, len(runs))
             if runs[later][1] == ticks),
            None)
        line = line_of(start)
        marker = "`" * ticks
        if closer is None:
            file.issues.append(InlineCodeIssue(
                line=line, kind="unbalanced_backtick",
                message=f"unbalanced {marker!r} never closes; "
                        f"add the closing {marker!r} or escape "
                        "it"))
            position += 1
            continue
        close_start = runs[closer][0]
        end_line = line_of(close_start)
        raw = joined[start + ticks:close_start]
        span = InlineCodeSpan(
            source=source, line=line, end_line=end_line,
            column=start - line_starts[line - 1] + 1,
            ticks=ticks, text=_normalise(raw))
        file.spans.append(span)
        if span.empty:
            shown = marker + raw + marker
            if len(shown) > 24:
                shown = marker + "…" + marker
            file.issues.append(InlineCodeIssue(
                line=line, kind="empty_code_span",
                message=f"empty code span {shown!r} has nothing "
                        "inside it; give it text or remove the "
                        "backticks"))
        if any(line < brk < end_line for brk in breaks):
            file.issues.append(InlineCodeIssue(
                line=line, kind="code_span_spans_blank_line",
                message=f"code span {marker!r} opened on line "
                        f"{line} spans a blank line before "
                        f"closing on line {end_line}; close it "
                        "inside its paragraph or repeat the "
                        "backticks"))
        position = closer + 1
    file.spans.sort(key=lambda span: (span.line, span.column,
                                      span.end_line))
    file.issues.sort(key=lambda issue: (issue.line, issue.kind))
    return file


def _inline_code_file(path: Path, label: str) -> InlineCodeFile:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return InlineCodeFile(path=label,
                              error=f"could not read: {exc}")
    file = check_inline_code(text, source=label)
    file.path = label
    return file


def build_inline_code(path: str | Path) -> InlineCodeReport:
    """Check inline code in the file, skill, or library at *path*.

    Per-file read problems are reported on that file and never
    stop the rest. A missing path, a symlinked path, a file
    that is not Markdown, a directory that is neither a skill
    nor a library with skill folders, or a folder with no
    readable Markdown files (only symlinked ones, say) raises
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
        return InlineCodeReport(
            path=str(path), kind="file",
            files=[_inline_code_file(root, root.name)])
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
    return InlineCodeReport(
        path=str(path), kind=kind,
        files=[_inline_code_file(candidate,
                                 candidate.relative_to(root)
                                 .as_posix())
               for candidate in candidates])


def render_inline_code(report: InlineCodeReport) -> str:
    """The report as text: one section per file, each span with
    its line range, backticks, kind, and a preview of its text."""
    summary = report.summary
    lines = [f"{report.path} ({report.kind}): "
             f"{summary['files']} file(s), "
             f"{summary['spans']} span(s), "
             f"{summary['single']} single, "
             f"{summary['double']} double, "
             f"{summary['longer']} longer, "
             f"{summary['empty']} empty, "
             f"{summary['issues']} issue(s), "
             f"{summary['errors']} error(s)"]
    flags = {"unbalanced_backtick": "[unbalanced]",
             "empty_code_span": "[empty]",
             "code_span_spans_blank_line": "[spans blank line]"}
    for file in report.files:
        if file.error:
            lines.append(f"{file.path} — error: {file.error}")
            continue
        lines.append(f"{file.path} — {len(file.spans)} span(s), "
                     f"{len(file.issues)} issue(s)")
        if not file.spans:
            lines.append("  (no inline code)")
        for span in file.spans:
            preview = span.text
            if len(preview) > 80:
                preview = preview[:77].rstrip() + "..."
            where = (f"line {span.line}" if span.line == span.end_line
                     else f"lines {span.line}-{span.end_line}")
            line = (f"  {where} {'`' * span.ticks} {preview!r} "
                    f"[{span.kind}]")
            if span.empty:
                line += " [empty]"
            lines.append(line)
        for issue in file.issues:
            lines.append(f"  issue line {issue.line} "
                         f"{flags[issue.kind]}: {issue.message}")
    if summary["errors"]:
        lines.append(f"{summary['errors']} file(s) could not be read")
    return "\n".join(lines) + "\n"


def _is_source(report: InlineCodeReport,
               destination: Path) -> bool:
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


def write_inline_code(report: InlineCodeReport,
                      output: str | Path, *,
                      as_json: bool = False) -> Path:
    """Write *report* to *output* atomically; return the file.

    Text by default, the ``--json`` shape with *as_json*.
    Parent folders are created and an existing file is
    overwritten, keeping its permissions; a symlinked
    destination is refused — symlinks are never followed —
    and so is any destination that is one of the scanned
    source files. The write goes to a temporary file in the
    same folder and is renamed over the destination, so a
    failure never leaves a half-written report. Raises
    :class:`SkillpackError` on refusal or write failure.
    """
    destination = Path(output).expanduser()
    if destination.is_symlink():
        raise SkillpackError(
            f"refusing to write through a symlink: {output}")
    if _is_source(report, destination):
        raise SkillpackError(
            f"refusing to overwrite a scanned source file: {output}")
    text = (json.dumps(report.to_dict(), indent=2) + "\n" if as_json
            else render_inline_code(report))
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
